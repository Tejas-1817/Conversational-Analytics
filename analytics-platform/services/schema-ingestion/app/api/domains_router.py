"""Domain Knowledge Base API Router.

Supports domain management, database connection & table scoping, document processing (PDF/DOCX/CSV/XLSX),
local file storage, LLM term extraction, and plain-English RAG query grounding.
"""
from __future__ import annotations
from app.models import DocumentEntity, DocumentEntityLink

import os
import hashlib
import uuid
import json
import structlog
from typing import List, Optional
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form, Request, status, BackgroundTasks
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, aliased

from app.db import get_session
from app.models import User, Domain, DomainTable, DomainDocument, DomainTerm, DataSource, TableMeta, ColumnMeta, Relationship, UserTableAccess
from app.schemas import ColumnGraphMeta, DomainGraphNode, DomainGraphEdge, DomainGraphResponse
from app.api.deps import (
    get_current_user,
    Permission,
    require_permission,
    verify_user_has_source_access,
    verify_user_has_table_access,
    verify_user_has_domain_access,
)
from app.audit import AuditEvent, audit
# from app.security.auth import require_permission, Permission, AuditEvent, audit
from app.services.domain_parser import parse_document, chunk_text
from app.services.domain_extractor import extract_domain_terms
from app.embeddings.chroma_store import ChromaStore, EmbeddedObject
from app.embeddings.registry import get_embedding_provider
from app.chat_sql.llm_provider import LLMProvider
from app.config import get_settings

log = structlog.get_logger(__name__)
router = APIRouter(prefix="/domains", tags=["domains"])

STORAGE_BASE = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "storage", "domains"))

# ---------------------------------------------------------------------------
# Pydantic Schemas
# ---------------------------------------------------------------------------

class DomainCreatePayload(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: Optional[str] = None
    source_id: Optional[uuid.UUID] = None
    table_ids: List[uuid.UUID] = Field(default_factory=list)


class TableSummary(BaseModel):
    id: uuid.UUID
    table_name: str
    row_count: Optional[int] = None
    relationships: List[str] = Field(default_factory=list)
    metrics: List[str] = Field(default_factory=list)
    dimensions: List[str] = Field(default_factory=list)


class DocumentSummary(BaseModel):
    id: uuid.UUID
    file_name: str
    file_type: str
    file_size: int
    chunk_count: int = 0
    processing_status: str = "pending"
    created_at: datetime


class TermSummary(BaseModel):
    id: uuid.UUID
    term: str
    definition: str
    synonyms: List[str]
    category: Optional[str] = None
    created_by_name: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class DomainOut(BaseModel):
    id: uuid.UUID
    name: str
    description: Optional[str] = None
    status: str
    source_id: Optional[uuid.UUID] = None
    source_name: Optional[str] = None
    source_type: Optional[str] = None
    created_by: Optional[str] = None
    table_count: int = 0
    document_count: int = 0
    created_at: datetime
    updated_at: datetime


class DomainDetailOut(DomainOut):
    tables: List[TableSummary] = Field(default_factory=list)
    documents: List[DocumentSummary] = Field(default_factory=list)
    terms: List[TermSummary] = Field(default_factory=list)


def _build_table_summary(session: Session, tm: TableMeta) -> TableSummary:
    columns = session.query(ColumnMeta).filter(ColumnMeta.table_id == tm.id).order_by(ColumnMeta.ordinal_position).all()
    
    # Extract explicitly tagged measures and dimensions
    metrics = [c.column_name for c in columns if c.role and str(c.role).lower() in ("measure", "metric")]
    dimensions = [c.column_name for c in columns if c.role and str(c.role).lower() in ("dimension", "attribute")]
    
    # Fallback to column types if no semantic roles are tagged yet
    if not metrics and not dimensions:
        num_types = ("int", "integer", "bigint", "smallint", "numeric", "decimal", "float", "double", "real", "number")
        for c in columns:
            dt = (c.data_type or "").lower()
            if any(nt in dt for nt in num_types) and not c.is_primary_key and not c.column_name.endswith("_id"):
                metrics.append(c.column_name)
            else:
                dimensions.append(c.column_name)

    # Relationships
    relationships = []
    try:
        from_col = aliased(ColumnMeta)
        to_col = aliased(ColumnMeta)
        to_table = aliased(TableMeta)
        
        rels = session.query(from_col.column_name, to_table.table_name, to_col.column_name)\
            .select_from(Relationship)\
            .join(from_col, Relationship.from_column_id == from_col.id)\
            .join(to_col, Relationship.to_column_id == to_col.id)\
            .join(to_table, to_col.table_id == to_table.id)\
            .filter(from_col.table_id == tm.id)\
            .all()
        relationships = [f"{r[0]} -> {r[1]}({r[2]})" for r in rels]
    except Exception as e:
        log.warn("Failed to fetch relationships", error=str(e), table_id=str(tm.id))

    return TableSummary(
        id=tm.id,
        table_name=tm.table_name,
        row_count=tm.row_count,
        relationships=relationships,
        metrics=metrics,
        dimensions=dimensions,
    )


class DomainQueryPayload(BaseModel):
    question: str = Field(min_length=1)
    top_k: int = Field(default=5, ge=1, le=20)


class DomainQueryHit(BaseModel):
    text: str
    distance: float
    metadata: dict


class DomainQueryResponse(BaseModel):
    answer: str
    sources: List[DomainQueryHit]


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.get("", response_model=List[DomainOut])
def list_domains(
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
) -> List[DomainOut]:
    """List all domains for current tenant with document & table counts, filtered by data source access."""
    try:
        query = (
            session.query(Domain)
            .filter(Domain.tenant_id == current_user.tenant_id)
        )
        if current_user.role != "ADMIN":
            query = query.filter(Domain.user_id == current_user.id)
            from app.models import UserDataSourceAccess
            user_grants = (
                session.query(UserDataSourceAccess.source_id)
                .filter(
                    UserDataSourceAccess.tenant_id == current_user.tenant_id,
                    UserDataSourceAccess.user_id == current_user.id,
                )
                .all()
            )
            if not user_grants:
                return []
            allowed_source_ids = [g[0] for g in user_grants]
            query = query.filter(
                (Domain.source_id.in_(allowed_source_ids)) | (Domain.source_id.is_(None))
            )

        domains = query.order_by(Domain.created_at.desc()).all()

        if current_user.role != "ADMIN":
            filtered = []
            for d in domains:
                try:
                    verify_user_has_domain_access(session, current_user, d)
                    filtered.append(d)
                except HTTPException:
                    continue
            domains = filtered
        result = []
        for d in domains:
            table_cnt = session.query(DomainTable).filter(DomainTable.domain_id == d.id).count()
            doc_cnt = session.query(DomainDocument).filter(DomainDocument.domain_id == d.id).count()
            source_name = None
            source_type = None
            if d.source_id:
                ds = session.query(DataSource).filter(DataSource.id == d.source_id).first()
                if ds:
                    source_name = ds.name
                    source_type = ds.type

            result.append(DomainOut(
                id=d.id,
                name=d.name,
                description=d.description,
                status=d.status,
                source_id=d.source_id,
                source_name=source_name,
                source_type=source_type,
                created_by=d.created_by,
                table_count=table_cnt,
                document_count=doc_cnt,
                created_at=d.created_at,
                updated_at=d.updated_at,
            ))
        return result
    except Exception as e:
        import traceback
        err_msg = traceback.format_exc()
        raise HTTPException(status_code=500, detail=f"Backend Error: {str(e)}\n\n{err_msg}")


@router.post("", response_model=DomainDetailOut, status_code=201)
def create_domain(
    payload: DomainCreatePayload,
    request: Request,
    session: Session = Depends(get_session),
    current_user: User = Depends(require_permission(Permission.MANAGE_SEMANTIC)),
) -> DomainDetailOut:
    """Create a new domain linking connected database source and selected tables."""
    if payload.source_id:
        verify_user_has_source_access(session, current_user, payload.source_id)

    if current_user.role != "ADMIN" and payload.table_ids:
        if not payload.source_id:
            raise HTTPException(status_code=400, detail="A data source is required when attaching tables.")
        for t_id in payload.table_ids:
            verify_user_has_table_access(session, current_user, payload.source_id, t_id)

    domain = Domain(
        tenant_id=current_user.tenant_id,
        user_id=current_user.id,
        source_id=payload.source_id,
        name=payload.name,
        description=payload.description,
        created_by=current_user.email,
        updated_by=current_user.email,
    )
    session.add(domain)
    session.flush()

    tables_summary = []
    for t_id in payload.table_ids:
        dt = DomainTable(domain_id=domain.id, table_id=t_id)
        session.add(dt)
        tm = session.query(TableMeta).filter(TableMeta.id == t_id).first()
        if tm:
            tables_summary.append(_build_table_summary(session, tm))

    session.commit()

    source_name = None
    if domain.source_id:
        ds = session.query(DataSource).filter(DataSource.id == domain.source_id).first()
        if ds:
            source_name = ds.name

    audit(
        session,
        tenant_id=current_user.tenant_id,
        entity_type="domains",
        entity_id=domain.id,
        action="DOMAIN CREATED",
        actor=current_user.email,
        after={"name": domain.name, "source_id": str(domain.source_id)},
        request=request,
    )

    try:
        audit(
            session,
            tenant_id=current_user.tenant_id,
            entity_type="domains",
            entity_id=domain.id,
            action=AuditEvent.DOMAIN_CREATED,
            actor=current_user.email,
            after={"name": domain.name, "source_id": str(domain.source_id)},
            request=request,
        )
    except Exception as audit_err:
        log.warning("domain_audit_log_failed", error=str(audit_err))


    return DomainDetailOut(
        id=domain.id,
        name=domain.name,
        description=domain.description,
        status=domain.status,
        source_id=domain.source_id,
        source_name=source_name,
        table_count=len(tables_summary),
        document_count=0,
        created_at=domain.created_at,
        updated_at=domain.updated_at,
        tables=tables_summary,
        documents=[],
        terms=[],
    )


@router.get("/{domain_id}", response_model=DomainDetailOut)
def get_domain_detail(
    domain_id: uuid.UUID,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
) -> DomainDetailOut:
    """Fetch complete domain details, database connection, selected tables, documents & terms."""
    domain = session.query(Domain).filter(Domain.id == domain_id, Domain.tenant_id == current_user.tenant_id).first()
    if not domain:
        raise HTTPException(status_code=404, detail="Domain not found")
    verify_user_has_domain_access(session, current_user, domain)

    source_name = None
    if domain.source_id:
        ds = session.query(DataSource).filter(DataSource.id == domain.source_id).first()
        if ds:
            source_name = ds.name

    # Tables
    domain_tables = session.query(DomainTable).filter(DomainTable.domain_id == domain.id).all()
    tables_summary = []
    for dt in domain_tables:
        tm = session.query(TableMeta).filter(TableMeta.id == dt.table_id).first()
        if tm:
            tables_summary.append(_build_table_summary(session, tm))

    # Documents
    docs = session.query(DomainDocument).filter(DomainDocument.domain_id == domain.id).all()
    docs_summary = [
        DocumentSummary(
            id=doc.id,
            file_name=doc.file_name,
            file_type=doc.file_type,
            file_size=doc.file_size,
            chunk_count=doc.chunk_count or 0,
            processing_status=doc.processing_status or "complete",
            created_at=doc.created_at
        ) for doc in docs
    ]

    # Terms
    terms = session.query(DomainTerm).filter(DomainTerm.domain_id == domain.id).all()
    user_display_name = _format_user_name(current_user.email)
    terms_summary = [
        TermSummary(
            id=t.id,
            term=t.term,
            definition=t.definition,
            synonyms=t.synonyms or [],
            category=t.category,
            created_by_name=user_display_name,
            created_at=t.created_at,
        ) for t in terms
    ]

    return DomainDetailOut(
        id=domain.id,
        name=domain.name,
        description=domain.description,
        status=domain.status,
        source_id=domain.source_id,
        source_name=source_name,
        table_count=len(tables_summary),
        document_count=len(docs_summary),
        created_at=domain.created_at,
        updated_at=domain.updated_at,
        tables=tables_summary,
        documents=docs_summary,
        terms=terms_summary,
    )


@router.get("/{domain_id}/graph", response_model=DomainGraphResponse)
def get_domain_graph(
    domain_id: uuid.UUID,
    source_id: Optional[uuid.UUID] = None,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
) -> DomainGraphResponse:
    """Fetch domain-scoped, RBAC-filtered interactive relationship graph nodes and edges."""
    domain = session.query(Domain).filter(Domain.id == domain_id, Domain.tenant_id == current_user.tenant_id).first()
    if not domain:
        raise HTTPException(status_code=404, detail="Domain not found")
    verify_user_has_domain_access(session, current_user, domain)

    domain_tables = session.query(DomainTable).filter(DomainTable.domain_id == domain.id).all()
    domain_table_ids = [dt.table_id for dt in domain_tables]

    # Resolve target source if domain_tables is empty
    target_source_id = source_id or domain.source_id
    if not domain_table_ids and not target_source_id:
        ds = session.query(DataSource).filter(
            DataSource.tenant_id == current_user.tenant_id,
            DataSource.name.ilike(domain.name)
        ).first()
        if not ds:
            ds = session.query(DataSource).filter(DataSource.tenant_id == current_user.tenant_id).first()
        if ds:
            target_source_id = ds.id

    if not domain_table_ids and target_source_id:
        src_tables = session.query(TableMeta.id).filter(TableMeta.source_id == target_source_id).all()
        domain_table_ids = [t[0] for t in src_tables]

    if not domain_table_ids:
        return DomainGraphResponse(
            domain_id=domain.id,
            domain_name=domain.name,
            nodes=[],
            edges=[],
            total_nodes=0,
            total_edges=0,
        )

    # RBAC table permission filter
    if current_user.role == "ADMIN":
        visible_table_ids = set(domain_table_ids)
    else:
        grants = session.query(UserTableAccess.table_id).filter(
            UserTableAccess.tenant_id == current_user.tenant_id,
            UserTableAccess.user_id == current_user.id,
            UserTableAccess.table_id.in_(domain_table_ids),
        ).all()
        visible_table_ids = {g[0] for g in grants}

    if not visible_table_ids:
        return DomainGraphResponse(
            domain_id=domain.id,
            domain_name=domain.name,
            nodes=[],
            edges=[],
            total_nodes=0,
            total_edges=0,
        )

    # Load tables
    tables = session.query(TableMeta).filter(TableMeta.id.in_(visible_table_ids)).all()
    table_map = {t.id: t for t in tables}

    # Load data sources for source name/type
    source_ids = {t.source_id for t in tables}
    sources = session.query(DataSource).filter(DataSource.id.in_(source_ids)).all() if source_ids else []
    source_map = {s.id: s for s in sources}

    # Load columns for visible tables
    columns = (
        session.query(ColumnMeta)
        .filter(ColumnMeta.table_id.in_(visible_table_ids))
        .order_by(ColumnMeta.ordinal_position)
        .all()
    )
    cols_by_table: dict[uuid.UUID, list[ColumnMeta]] = {}
    col_map: dict[uuid.UUID, ColumnMeta] = {}
    for c in columns:
        col_map[c.id] = c
        cols_by_table.setdefault(c.table_id, []).append(c)

    # Relationships between visible columns
    all_col_ids = set(col_map.keys())
    relationships = []
    if all_col_ids:
        relationships = (
            session.query(Relationship)
            .filter(
                Relationship.from_column_id.in_(all_col_ids),
                Relationship.to_column_id.in_(all_col_ids),
            )
            .all()
        )

    fk_col_ids = {r.from_column_id for r in relationships}

    # Construct nodes
    nodes: list[DomainGraphNode] = []
    for t_id, table in table_map.items():
        src = source_map.get(table.source_id)
        table_cols = cols_by_table.get(t_id, [])
        col_metas = [
            ColumnGraphMeta(
                id=c.id,
                column_name=c.column_name,
                data_type=c.data_type,
                is_primary_key=bool(c.is_primary_key),
                is_foreign_key=(c.id in fk_col_ids),
                description=c.description,
            )
            for c in table_cols
        ]
        nodes.append(
            DomainGraphNode(
                id=str(table.id),
                table_id=table.id,
                table_name=table.table_name,
                business_name=table.business_name,
                schema_name=table.schema_name,
                source_id=table.source_id,
                source_name=src.name if src else "Unknown Source",
                source_type=src.type if src else "database",
                row_count=table.row_count,
                column_count=len(col_metas),
                columns=col_metas,
            )
        )

    # Construct edges (strictly dropping any edges where either endpoint is not visible)
    edges: list[DomainGraphEdge] = []
    for rel in relationships:
        from_col = col_map.get(rel.from_column_id)
        to_col = col_map.get(rel.to_column_id)
        if not from_col or not to_col:
            continue
        from_table = table_map.get(from_col.table_id)
        to_table = table_map.get(to_col.table_id)
        if not from_table or not to_table:
            continue

        edges.append(
            DomainGraphEdge(
                id=str(rel.id),
                relationship_id=rel.id,
                source_table_id=str(from_table.id),
                source_column_id=str(from_col.id),
                source_column_name=from_col.column_name,
                target_table_id=str(to_table.id),
                target_column_id=str(to_col.id),
                target_column_name=to_col.column_name,
                cardinality=rel.cardinality or "many_to_one",
                relationship_source=rel.source or "foreign_key",
                confidence=float(rel.confidence) if rel.confidence is not None else 1.0,
                status=rel.status or "draft",
                evidence=rel.evidence or {},
            )
        )

    return DomainGraphResponse(
        domain_id=domain.id,
        domain_name=domain.name,
        nodes=nodes,
        edges=edges,
        total_nodes=len(nodes),
        total_edges=len(edges),
    )


@router.post("/{domain_id}/documents", response_model=DocumentSummary, status_code=201)
async def upload_domain_document(
    domain_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    session: Session = Depends(get_session),
    current_user: User = Depends(require_permission(Permission.MANAGE_SEMANTIC)),
) -> DocumentSummary:
    """Upload PDF, DOCX, CSV, or XLSX document. Saves the file immediately and returns a 'pending' record.
    The heavy work (LLM term extraction, embedding, ChromaDB upsert) runs in the background."""
    domain = session.query(Domain).filter(Domain.id == domain_id, Domain.tenant_id == current_user.tenant_id).first()
    if not domain:
        raise HTTPException(status_code=404, detail="Domain not found")
    verify_user_has_domain_access(session, current_user, domain)

    content_bytes = await file.read()
    raw_name = file.filename or "uploaded_document"
    file_name = os.path.basename(raw_name).strip() or "uploaded_document"
    file_size = len(content_bytes)
    if file_size > 20 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="File exceeds 20MB maximum limit.")
    ext = file_name.split(".")[-1].lower() if "." in file_name else "txt"
    if ext not in {"pdf", "docx", "xlsx", "csv", "md", "txt", "pptx", "html"}:
        raise HTTPException(status_code=400, detail=f"Unsupported file type: .{ext}")
    sha256_hash = hashlib.sha256(content_bytes).hexdigest()

    # Save to local storage directory immediately
    domain_dir = os.path.join(STORAGE_BASE, str(current_user.tenant_id), str(domain.id))
    os.makedirs(domain_dir, exist_ok=True)

    file_id = uuid.uuid4()
    local_file_path = os.path.join(domain_dir, f"{file_id}_{file_name}")
    with open(local_file_path, "wb") as f:
        f.write(content_bytes)

    # Save the document record immediately with status='pending' — return this to the user right away
    doc_record = DomainDocument(
        id=file_id,
        domain_id=domain.id,
        file_name=file_name,
        file_type=ext,
        file_path=local_file_path,
        file_size=file_size,
        sha256=sha256_hash,
        chunk_count=0,
        processing_status="pending"
    )
    session.add(doc_record)
    session.commit()
    session.refresh(doc_record)

    # 3. Vector Embeddings in ChromaStore
    # if chunks:
    #     embed_provider = get_embedding_provider()
    #     chroma_objects = []
    #     for idx, chunk in enumerate(chunks):
    #         embedding = embed_provider.embed([chunk])[0]
    #         vec_id = f"domain_{domain.id}_doc_{file_id}_chunk_{idx}"
    #         meta = {
    #             "tenant_id": str(current_user.tenant_id),
    #             "domain_id": str(domain.id),
    #             "document_id": str(file_id),
    #             "file_name": file_name,
    #             "chunk_index": idx
    #         }
    #         chroma_objects.append(EmbeddedObject(id=vec_id, embedding=embedding, text=chunk, metadata=meta))
    # Schedule the heavy processing as a background task
    background_tasks.add_task(
        _process_document_background,
        file_id=file_id,
        domain_id=domain.id,
        domain_name=domain.name,
        source_id=domain.source_id,
        tenant_id=current_user.tenant_id,
        content_bytes=content_bytes,
        file_name=file_name,
    )

    log.info("domain_document_upload_queued", domain=domain.name, file=file_name, doc_id=str(file_id))

    return DocumentSummary(
        id=doc_record.id,
        file_name=doc_record.file_name,
        file_type=doc_record.file_type,
        file_size=doc_record.file_size,
        chunk_count=doc_record.chunk_count,
        processing_status=doc_record.processing_status,
        created_at=doc_record.created_at
    )


def _process_document_background(
    file_id: uuid.UUID,
    domain_id: uuid.UUID,
    domain_name: str,
    source_id,
    tenant_id: uuid.UUID,
    content_bytes: bytes,
    file_name: str,
) -> None:
    """Background worker: parse text, extract LLM terms, embed chunks, upsert into ChromaDB."""
    from app.db import get_engine
    from sqlalchemy.orm import Session

    engine = get_engine()
    db = Session(bind=engine)
    try:
        doc_record = db.query(DomainDocument).filter(DomainDocument.id == file_id).first()
        if not doc_record:
            return

        # 1. Parse text
        try:
            raw_text = parse_document(content_bytes, file_name)
        except Exception as parse_err:
            log.error("domain_doc_parse_failed", file=file_name, error=str(parse_err))
            raw_text = ""

        if not raw_text or not raw_text.strip():
            doc_record.chunk_count = 0
            doc_record.processing_status = "failed"
            db.commit()
            return

        chunks = chunk_text(
            raw_text,
            max_chars=1000,
            overlap=100,
        )

        if not chunks:
            doc_record.chunk_count = 0
            doc_record.processing_status = "failed"
            db.commit()
            return

        # 2. Extract domain business terms via LLM (safe non-blocking extraction)
        extracted_terms = []
        try:
            seen_terms: set[str] = set()
            for offset in range(0, min(len(raw_text), 24000), 8000):
                window_terms = extract_domain_terms(raw_text[offset:offset + 8000], domain_name)
                for t in window_terms:
                    key = (t.term or "").strip().lower()
                    if key and key not in seen_terms:
                        seen_terms.add(key)
                        extracted_terms.append(t)
            for term_obj in extracted_terms:
                term_rec = DomainTerm(
                    domain_id=domain_id,
                    document_id=file_id,
                    term=term_obj.term,
                    definition=term_obj.definition,
                    synonyms=term_obj.synonyms,
                    category=term_obj.category or "business_term",
                )
                db.add(term_rec)
            db.commit()

            # 2.5 Extract structured entities (Phase 1 - SAFE: feature flag controlled)
            if get_settings().enable_document_entity_extraction:
                try:
                    from app.document_ingestion.entity_extractor import EntityExtractor
                    
                    extractor = EntityExtractor()
                    entities = extractor.extract_entities(raw_text)
                    
                    if entities:
                        entity_count = 0
                        for entity_type, entity_list in entities.items():
                            for entity in entity_list:
                                entity_name = entity.get("name") or entity.get("value")
                                entity_value = entity.get("value") if entity_type in ["amounts", "dates"] else None
                                
                                entity_rec = DocumentEntity(
                                    document_id=file_id,
                                    entity_type=entity_type.rstrip('s'),  # 'customers' -> 'customer'
                                    entity_name=entity_name,
                                    entity_value=entity_value,
                                    confidence=entity["confidence"],
                                    context=raw_text[max(0, entity["start"]-50):entity["end"]+50],
                                    start_pos=entity["start"],
                                    end_pos=entity["end"]
                                )
                                db.add(entity_rec)
                                entity_count += 1
                        
                        db.commit()
                        log.info("domain_entities_extracted", 
                                file=file_name, 
                                entity_count=entity_count,
                                feature="phase1_entity_extraction")
                except Exception as exc:
                    db.rollback()
                    log.warning("domain_entity_extraction_failed", 
                            file=file_name, 
                            error=str(exc),
                            feature="phase1_entity_extraction")
        except Exception as exc:
            db.rollback()
            log.warning("domain_term_extraction_failed", file=file_name, error=str(exc))

        # 2.6 Link entities to database (Phase 2 - SAFE: feature flag controlled)
        if get_settings().enable_entity_linking:
            try:
                from app.document_ingestion.entity_linker import EntityLinker
                
                linker = EntityLinker(db, tenant_id, source_id)
                
                # Get all extracted entities for this document
                doc_entities = db.query(DocumentEntity).filter(
                    DocumentEntity.document_id == file_id
                ).all()
                
                links_created = 0
                for entity in doc_entities:
                    db_id = None
                    entity_type_db = None
                    
                    if entity.entity_type == "customer":
                        db_id = linker.link_customer(entity.entity_name, entity.confidence)
                        entity_type_db = "Customer"
                    elif entity.entity_type == "product":
                        db_id = linker.link_product(entity.entity_name, entity.confidence)
                        entity_type_db = "Product"
                    elif entity.entity_type == "organization":
                        db_id = linker.link_account(entity.entity_name, entity.confidence)
                        entity_type_db = "Account"
                    
                    if db_id:
                        # Check if link already exists
                        existing_link = db.query(DocumentEntityLink).filter(
                            DocumentEntityLink.document_entity_id == entity.id,
                            DocumentEntityLink.database_id == db_id
                        ).first()
                        
                        if not existing_link:
                            link = DocumentEntityLink(
                                document_entity_id=entity.id,
                                entity_type=entity_type_db,
                                database_id=db_id,
                                link_confidence=entity.confidence,
                                link_method="fuzzy_match"
                            )
                            db.add(link)
                            links_created += 1
                
                db.commit()
                log.info("domain_entities_linked", 
                        file=file_name, 
                        links_created=links_created,
                        feature="phase2_entity_linking")
            except Exception as exc:
                db.rollback()
                log.warning("domain_entity_linking_failed", 
                           file=file_name, 
                           error=str(exc),
                           feature="phase2_entity_linking")

        # 2.7 Build unified graph (Phase 2 - SAFE: feature flag controlled)
        if get_settings().enable_unified_graph:
            try:
                from app.graph.unified_graph import UnifiedKnowledgeGraph
                
                settings = get_settings()
                graph = UnifiedKnowledgeGraph(
                    neo4j_uri=settings.neo4j_uri,
                    neo4j_user=settings.neo4j_user,
                    neo4j_password=settings.neo4j_password
                )
                
                try:
                    # Add document node
                    graph.add_document_node(
                        doc_id=str(file_id),
                        metadata={
                            "file_name": file_name,
                            "domain_id": str(domain_id),
                            "document_type": "domain_document",
                            "tenant_id": str(tenant_id)
                        }
                    )
                    
                    # Add entity links to graph
                    entity_links = db.query(DocumentEntityLink).join(
                        DocumentEntity, DocumentEntityLink.document_entity_id == DocumentEntity.id
                    ).filter(
                        DocumentEntity.document_id == file_id
                    ).all()
                    
                    for link in entity_links:
                        entity = db.query(DocumentEntity).filter(
                            DocumentEntity.id == link.document_entity_id
                        ).first()
                        
                        if entity:
                            graph.add_entity_link(
                                doc_id=str(file_id),
                                entity_type=link.entity_type,
                                entity_name=entity.entity_name,
                                db_id=link.database_id,
                                confidence=link.link_confidence
                            )
                    
                    log.info("unified_graph_built", 
                            file=file_name, 
                            links=len(entity_links),
                            feature="phase2_unified_graph")
                finally:
                    graph.close()
                    
            except Exception as exc:
                log.warning("unified_graph_build_failed", 
                           file=file_name, 
                           error=str(exc),
                           feature="phase2_unified_graph")

        # 3. Batch embed all chunks at once, then upsert to ChromaDB
        if chunks:
            try:
                embed_provider = get_embedding_provider()
                embeddings = embed_provider.embed(chunks)
                chroma_objects = [
                    EmbeddedObject(
                        id=f"domain_{domain_id}_doc_{file_id}_chunk_{idx}",
                        embedding=emb,
                        text=chunk,
                        metadata={
                            "tenant_id": str(tenant_id),
                            "source_id": str(source_id) if source_id else "",
                            "domain_id": str(domain_id),
                            "document_id": str(file_id),
                            "object_id": str(file_id),
                            "object_type": "domain_document",
                            "file_name": file_name,
                            "chunk_index": idx,
                        }
                    )
                    for idx, (chunk, emb) in enumerate(zip(chunks, embeddings))
                ]
                ChromaStore().upsert(tenant_id, chroma_objects, source_id=source_id)
            except Exception as exc:
                log.error(
                    "chroma_upsert_domain_document_failed",
                    file=file_name,
                    error=str(exc),
                )
            try:
                if get_settings().rag_pipeline_v2:
                    from app.rag.ingest import index_domain_document
                    index_domain_document(
                        db,
                        text=raw_text,
                        tenant_id=str(tenant_id),
                        domain_id=str(domain_id),
                        document_id=str(file_id),
                        file_name=file_name,
                        source_id=str(source_id) if source_id else None,
                    )
            except Exception as exc:
                log.warning("rag_v2_domain_dual_write_failed", error=str(exc))

        # 4. Update record with final chunk count and mark as complete
        doc_record = db.query(DomainDocument).filter(DomainDocument.id == file_id).first()
        if doc_record:
            doc_record.chunk_count = len(chunks)
            doc_record.processing_status = "complete"
            db.commit()
            log.info("domain_document_processed", domain=domain_name, file=file_name, chunks=len(chunks), terms=len(extracted_terms))

    except Exception as exc:
        log.error("domain_document_background_failed", file=file_name, error=str(exc))
        try:
            db.rollback()
            doc_record = db.query(DomainDocument).filter(DomainDocument.id == file_id).first()
            if doc_record:
                doc_record.processing_status = "failed"
                db.commit()
        except Exception:
            pass
    finally:
        db.close()


@router.get("/{domain_id}/documents/{document_id}/download")
def download_domain_document(
    domain_id: uuid.UUID,
    document_id: uuid.UUID,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """Download a specific domain document."""
    domain = session.query(Domain).filter(Domain.id == domain_id, Domain.tenant_id == current_user.tenant_id).first()
    if not domain:
        raise HTTPException(status_code=404, detail="Domain not found")
    verify_user_has_domain_access(session, current_user, domain)

    doc_record = session.query(DomainDocument).filter(DomainDocument.id == document_id, DomainDocument.domain_id == domain.id).first()
    if not doc_record:
        raise HTTPException(status_code=404, detail="Document not found")
        
    if not os.path.exists(doc_record.file_path):
        raise HTTPException(status_code=404, detail="File missing on disk")

    import mimetypes
    mime_type, _ = mimetypes.guess_type(doc_record.file_name)
    if not mime_type:
        mime_type = "application/octet-stream"

    return FileResponse(
        path=doc_record.file_path,
        filename=doc_record.file_name,
        media_type=mime_type
    )


@router.delete("/{domain_id}", status_code=204)
def delete_domain(
    domain_id: uuid.UUID,
    session: Session = Depends(get_session),
    current_user: User = Depends(require_permission(Permission.MANAGE_SEMANTIC)),
) -> None:
    """Delete domain and associated tables, terms, and local files."""
    domain = session.query(Domain).filter(Domain.id == domain_id, Domain.tenant_id == current_user.tenant_id).first()
    if not domain:
        raise HTTPException(status_code=404, detail="Domain not found")
    verify_user_has_domain_access(session, current_user, domain)

    session.delete(domain)
    session.commit()


@router.post("/{domain_id}/query", response_model=DomainQueryResponse)
def query_domain_knowledge(
    domain_id: uuid.UUID,
    payload: DomainQueryPayload,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
) -> DomainQueryResponse:
    """Perform plain-English RAG retrieval and hallucination-free QA grounded in domain documents & terms."""
    domain = session.query(Domain).filter(Domain.id == domain_id, Domain.tenant_id == current_user.tenant_id).first()
    if not domain:
        raise HTTPException(status_code=404, detail="Domain not found")
    verify_user_has_domain_access(session, current_user, domain)

    from app.config import get_settings
    if get_settings().rag_pipeline_v2:
        from app.rag.pipeline import RetrievalScope, retrieve
        from app.rag.grounding import build_grounded_prompt, enforce_citations
        chunks = retrieve(
            question=payload.question,
            scope=RetrievalScope(
                tenant_id=str(current_user.tenant_id),
                source_id=str(domain.source_id) if domain.source_id else None,
                domain_id=str(domain.id),
                object_types=["domain_child"],
            ),
            db=session,
        )
        prompt = build_grounded_prompt(
            question=payload.question,
            chunks=chunks,
            title=f"Domain: {domain.name}",
        )
        answer = enforce_citations(LLMProvider().generate_text(prompt=prompt), chunks)
        return DomainQueryResponse(
            answer=answer,
            sources=[
                DomainQueryHit(
                    text=chunk.text,
                    distance=float(chunk.distance or 0),
                    metadata={"id": chunk.id, "file_name": chunk.file_name, "section_path": chunk.section_path},
                )
                for chunk in chunks
            ],
        )

    embed_provider = get_embedding_provider()
    query_vec = embed_provider.embed_query(payload.question)

    store = ChromaStore()
    retrieval_hits = store.query(current_user.tenant_id, query_vec, n_results=payload.top_k)
    
    # Filter hits for this domain_id
    domain_hits = [h for h in retrieval_hits if h.metadata.get("domain_id") == str(domain.id)]

    # Fetch glossary terms
    terms = session.query(DomainTerm).filter(DomainTerm.domain_id == domain.id).limit(10).all()
    terms_context = "\n".join(f"- {t.term}: {t.definition}" for t in terms)

    doc_context = "\n\n".join(f"[Source: {h.metadata.get('file_name', 'Doc')}]\n{h.text}" for h in domain_hits)

    prompt = f"""You are an expert business assistant grounded in the '{domain.name}' domain knowledge base.

DOMAIN BUSINESS TERMS:
{terms_context if terms_context else "None defined"}

RETRIEVED DOCUMENT CONTEXT:
{doc_context if doc_context else "No document chunks retrieved"}

USER QUESTION:
{payload.question}

Provide a precise, accurate, plain-English answer grounded STRICTLY in the provided domain terms and document context. Do not invent details not present in the reference documents."""
    provider = LLMProvider()
    response = provider.generate_text(prompt=prompt)
    sources_out = [
        DomainQueryHit(
            text=h.text,
            distance=float(h.distance),
            metadata=h.metadata,
        )
        for h in domain_hits
    ]

    return DomainQueryResponse(answer=response.strip(), sources=sources_out)


def _format_user_name(user_email: str) -> str:
    if not user_email:
        return "Admin"
    name_part = user_email.split("@")[0]
    parts = [p for p in name_part.replace(".", " ").replace("_", " ").replace("-", " ").split() if p]
    if parts:
        return " ".join(p.capitalize() for p in parts)
    return user_email


class CreateTermPayload(BaseModel):
    term: Optional[str] = None
    definition: str
    category: Optional[str] = "knowledge"
    synonyms: Optional[List[str]] = Field(default_factory=list)
    author_name: Optional[str] = None


@router.post("/{domain_id}/terms", response_model=TermSummary, status_code=201)
def create_domain_term(
    domain_id: uuid.UUID,
    payload: CreateTermPayload,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
) -> TermSummary:
    """Create a domain knowledge / glossary term and embed it into ChromaStore."""
    domain = session.query(Domain).filter(Domain.id == domain_id, Domain.tenant_id == current_user.tenant_id).first()
    if not domain:
        raise HTTPException(status_code=404, detail="Domain not found")
    verify_user_has_domain_access(session, current_user, domain)

    term_name = (payload.term or payload.definition[:50]).strip()
    term_rec = DomainTerm(
        id=uuid.uuid4(),
        domain_id=domain.id,
        term=term_name,
        definition=payload.definition.strip(),
        synonyms=payload.synonyms or [],
        category=payload.category or "knowledge",
    )
    session.add(term_rec)
    session.commit()
    session.refresh(term_rec)

    # Embed into ChromaStore
    try:
        embed_provider = get_embedding_provider()
        emb_text = f"Knowledge: {term_rec.term}\n{term_rec.definition}"
        vec = embed_provider.embed([emb_text])[0]
        store = ChromaStore()
        store.upsert(
            tenant_id=current_user.tenant_id,
            source_id=domain.source_id,
            objects=[
                EmbeddedObject(
                    id=f"domain_{domain.id}_term_{term_rec.id}",
                    embedding=vec,
                    text=emb_text,
                    metadata={
                        "tenant_id": str(current_user.tenant_id),
                        "source_id": str(domain.source_id) if domain.source_id else "",
                        "domain_id": str(domain.id),
                        "term_id": str(term_rec.id),
                        "term": term_rec.term,
                        "category": term_rec.category or "knowledge",
                        "object_type": "domain_knowledge" if (term_rec.category == "knowledge" or not term_rec.category) else "domain_term",
                    },
                )
            ],
        )
    except Exception as e:
        log.warn("failed_to_embed_term", error=str(e), term_id=str(term_rec.id))

    author = payload.author_name or _format_user_name(current_user.email)
    return TermSummary(
        id=term_rec.id,
        term=term_rec.term,
        definition=term_rec.definition,
        synonyms=term_rec.synonyms or [],
        category=term_rec.category,
        created_by_name=author,
        created_at=term_rec.created_at,
    )


@router.put("/{domain_id}/terms/{term_id}", response_model=TermSummary)
def update_domain_term(
    domain_id: uuid.UUID,
    term_id: uuid.UUID,
    payload: CreateTermPayload,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
) -> TermSummary:
    """Update a domain knowledge / glossary term and refresh its embedding."""
    domain = session.query(Domain).filter(Domain.id == domain_id, Domain.tenant_id == current_user.tenant_id).first()
    if not domain:
        raise HTTPException(status_code=404, detail="Domain not found")
    verify_user_has_domain_access(session, current_user, domain)

    term_rec = session.query(DomainTerm).filter(DomainTerm.id == term_id, DomainTerm.domain_id == domain_id).first()
    if not term_rec:
        raise HTTPException(status_code=404, detail="Term not found")

    term_rec.definition = payload.definition.strip()
    if payload.term:
        term_rec.term = payload.term.strip()
    if payload.category:
        term_rec.category = payload.category
    if payload.synonyms is not None:
        term_rec.synonyms = payload.synonyms

    session.commit()
    session.refresh(term_rec)

    domain = session.query(Domain).filter(Domain.id == domain_id).first()
    source_id = domain.source_id if domain else None

    try:
        embed_provider = get_embedding_provider()
        emb_text = f"Knowledge: {term_rec.term}\n{term_rec.definition}"
        vec = embed_provider.embed([emb_text])[0]
        store = ChromaStore()
        store.upsert(
            tenant_id=current_user.tenant_id,
            source_id=source_id,
            objects=[
                EmbeddedObject(
                    id=f"domain_{domain_id}_term_{term_rec.id}",
                    embedding=vec,
                    text=emb_text,
                    metadata={
                        "tenant_id": str(current_user.tenant_id),
                        "source_id": str(source_id) if source_id else "",
                        "domain_id": str(domain_id),
                        "term_id": str(term_rec.id),
                        "term": term_rec.term,
                        "category": term_rec.category or "knowledge",
                        "object_type": "domain_knowledge" if (term_rec.category == "knowledge" or not term_rec.category) else "domain_term",
                    },
                )
            ],
        )
    except Exception as e:
        log.warn("failed_to_update_term_embedding", error=str(e), term_id=str(term_rec.id))

    author = payload.author_name or _format_user_name(current_user.email)
    return TermSummary(
        id=term_rec.id,
        term=term_rec.term,
        definition=term_rec.definition,
        synonyms=term_rec.synonyms or [],
        category=term_rec.category,
        created_by_name=author,
        created_at=term_rec.created_at,
    )


@router.delete("/{domain_id}/terms/{term_id}", status_code=204)
def delete_domain_term(
    domain_id: uuid.UUID,
    term_id: uuid.UUID,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
) -> None:
    """Delete a domain knowledge / glossary term."""
    domain = session.query(Domain).filter(Domain.id == domain_id, Domain.tenant_id == current_user.tenant_id).first()
    if not domain:
        raise HTTPException(status_code=404, detail="Domain not found")
    verify_user_has_domain_access(session, current_user, domain)

    term_rec = session.query(DomainTerm).filter(DomainTerm.id == term_id, DomainTerm.domain_id == domain_id).first()
    if not term_rec:
        raise HTTPException(status_code=404, detail="Term not found")

    session.delete(term_rec)
    session.commit()

    domain = session.query(Domain).filter(Domain.id == domain_id).first()
    source_id = domain.source_id if domain else None

    try:
        store = ChromaStore()
        store.delete(
            tenant_id=current_user.tenant_id,
            object_id=f"domain_{domain_id}_term_{term_id}",
            source_id=source_id,
        )
    except Exception as e:
        log.warn("failed_to_delete_term_embedding", error=str(e), term_id=str(term_id))



