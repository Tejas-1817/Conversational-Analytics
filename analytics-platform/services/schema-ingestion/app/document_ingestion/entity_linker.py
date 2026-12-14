"""
Entity Linker for Document RAG (Phase 2)
Links document entities to records in the customer's external DB
via read-only connector engines. SAFE: SELECT-only, feature-flag gated.
"""
import uuid
import structlog
import re
from sqlalchemy import text 
from sqlalchemy.orm import Session
from rapidfuzz import fuzz, process

from app.models import DataSource, TableMeta, ColumnMeta
from app.connectors.factory import build_engine

log = structlog.get_logger(__name__)

# entity_type -> keywords to find candidate (table_name_pattern, column_name_pattern)
TARGET_HINTS = {
    "customer":      [("customer", "name"), ("account", "name"), ("contact", "name")],
    "product":       [("product", "name"), ("item", "name"), ("sku", "name")],
    "organization":  [("account", "name"), ("customer", "name"), ("company", "name")],
}

class EntityLinker:
    def __init__(self, db: Session, tenant_id: uuid.UUID, source_id: uuid.UUID):
        self.db = db
        self.tenant_id = tenant_id
        self.source = db.query(DataSource).filter(
            DataSource.id == source_id,
            DataSource.tenant_id == tenant_id,
        ).first()
        self.engine = build_engine(self.source) if self.source else None
        self._cache: dict[str, list[tuple[str, str, str]]] = {}  # kind -> [(table, pk_col, name_col)]

    def _targets(self, kind: str) -> list[tuple[str, str, str]]:
        """Find candidate (table, pk_col, name_col) from ingested metadata."""
        if kind in self._cache:
            return self._cache[kind]
        hints = TARGET_HINTS.get(kind, [])
        found = []
        for tbl_pat, col_pat in hints:
            tables = self.db.query(TableMeta).filter(
                TableMeta.source_id == self.source.id,
                TableMeta.table_name.ilike(f"%{tbl_pat}%"),
            ).all()
            for t in tables:
                cols = self.db.query(ColumnMeta).filter(
                    ColumnMeta.table_id == t.id,
                    ColumnMeta.column_name.ilike(f"%{col_pat}%"),
                ).all()
                pk = next((c for c in self.db.query(ColumnMeta).filter(
                    ColumnMeta.table_id == t.id, ColumnMeta.is_primary_key == True
                ).all()), None)
                for c in cols:
                    # Views have no PK — fall back to the name column itself as identifier
                    pk_col = pk.column_name if pk else c.column_name
                    found.append((t.table_name, pk_col, c.column_name))
        self._cache[kind] = found
        return found

    def _match(self, kind: str, doc_entity: str) -> str | None:
        if not self.engine or not doc_entity:
            return None

        for table, pk_col, name_col in self._targets(kind):
            try:
                # Validate identifiers to prevent SQL injection
                # Table names must be alphanumeric with underscores only
                if not re.match(r'^[a-zA-Z_][a-zA-Z0-9_]*$', table):
                    log.warning("invalid_table_name", table=table)
                    continue
                if not re.match(r'^[a-zA-Z_][a-zA-Z0-9_]*$', pk_col):
                    log.warning("invalid_pk_column", pk_col=pk_col)
                    continue
                if not re.match(r'^[a-zA-Z_][a-zA-Z0-9_]*$', name_col):
                    log.warning("invalid_name_column", name_col=name_col)
                    continue

                with self.engine.connect() as conn:
                # Use parameterized query with proper identifier quoting
                    query = text(f'SELECT "{pk_col}" AS pk, "{name_col}" AS nm FROM "{table}" LIMIT 5000')
                    rows = conn.execute(query).fetchall()
        
                # Build name->pk mapping to avoid index issues
                name_to_pk = {}
                names = []
                for row in rows:
                    if row.nm:  # Skip NULL names
                        name_to_pk[row.nm.lower()] = row.pk
                        names.append(row.nm)
        
                best = process.extractOne(doc_entity, names, scorer=fuzz.token_sort_ratio)
                if best and best[1] >= 85:  # Increased threshold
                    # Look up by normalized name
                    matched_name = best[0].lower()
                    if matched_name in name_to_pk:
                        return f"{table}:{name_to_pk[matched_name]}"
            except Exception as exc:
                log.warning("entity_link_query_failed", table=table, error=str(exc))
        return None

    def link_customer(self, doc_entity: str, confidence: float) -> str | None:
        return self._match("customer", doc_entity) if confidence >= 0.7 else None

    def link_product(self, doc_entity: str, confidence: float) -> str | None:
        return self._match("product", doc_entity) if confidence >= 0.7 else None

    def link_account(self, doc_entity: str, confidence: float) -> str | None:
        return self._match("organization", doc_entity) if confidence >= 0.7 else None