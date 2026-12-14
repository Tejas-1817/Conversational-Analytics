"""
Schema Reasoner Agent for Agentic RAG (Phase 3)
Loads the domain's real schema into state for SQL generation.
SAFE: Only called when feature flag is enabled.
"""
from sqlalchemy.orm import Session
from sqlalchemy import or_
import structlog

from app.agents.state import AnalyticsState
from app.models import DomainTable, TableMeta, ColumnMeta

log = structlog.get_logger(__name__)

class SchemaReasonerAgent:
    """Load real table/column schema for the domain into state."""

    def __init__(self, db: Session):
        self.db = db

    def reason(self, state: AnalyticsState) -> AnalyticsState:
        if not state["requires_database"]:
            state["sql_query"] = None
            log.info("schema_reasoning_skipped", reason="database_not_required")
            return state

        try:
            state["schema_context"] = self._load_schema_context(state["domain_id"])
            log.info("schema_context_loaded",
                     domain_id=state["domain_id"],
                     chars=len(state["schema_context"] or ""))
            return state
        except Exception as exc:
            log.error("schema_reasoning_failed", error=str(exc))
            state["error"] = f"Schema reasoning failed: {str(exc)}"
            return state

    def _load_schema_context(self, domain_id: str) -> str:
        """Build a compact schema description from domain tables."""
        import uuid
        dts = self.db.query(DomainTable).filter(
            DomainTable.domain_id == uuid.UUID(domain_id)
        ).all()
        table_ids = [d.table_id for d in dts]
        if not table_ids:
            return ""

        tables = self.db.query(TableMeta).filter(
            TableMeta.id.in_(table_ids), TableMeta.is_active == True
        ).all()

        lines = []
        for t in tables:
            cols = self.db.query(ColumnMeta).filter(
                ColumnMeta.table_id == t.id, ColumnMeta.is_active == True
            ).all()
            col_desc = ", ".join(
                f"{c.column_name}:{c.data_type}" +
                (" [PK]" if c.is_primary_key else "") +
                (f" ({c.business_name})" if c.business_name else "")
                for c in cols
            )
            name = t.business_name or t.table_name
            lines.append(f"TABLE {t.table_name}" +
                         (f" ({name})" if name != t.table_name else "") +
                         f": {col_desc}")

        return "\n".join(lines)