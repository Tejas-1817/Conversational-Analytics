"""
Agentic RAG API Endpoint (Phase 3)
SAFE: Only active when feature flag is enabled.
"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from pydantic import BaseModel
import uuid
import structlog

from app.db import get_session
from app.api.deps import get_current_user
from app.models import User
from app.agents.state import AnalyticsState
from app.agents.workflow import build_workflow
from app.config import get_settings

log = structlog.get_logger(__name__)

router = APIRouter(prefix="/agentic-rag", tags=["agentic-rag"])

class CrossDomainQueryRequest(BaseModel):
    query: str
    domain_id: uuid.UUID

class CrossDomainQueryResponse(BaseModel):
    query: str
    results: dict
    sql_query: str | None
    documents_used: int
    execution_time_ms: float

@router.post("/cross-domain-query", response_model=CrossDomainQueryResponse)
async def cross_domain_query(
    request: CrossDomainQueryRequest,
    db: Session = Depends(get_session),
    current_user: User = Depends(get_current_user)
):
    """
    Execute cross-domain query using Agentic RAG.
    
    SAFE: Only available when ENABLE_AGENTIC_RAG = True
    """
    settings = get_settings()
    
    # Feature flag check
    if not settings.enable_agentic_rag:
        raise HTTPException(
            status_code=403,
            detail="Agentic RAG is not enabled. Set ENABLE_AGENTIC_RAG=True in config."
        )
    
    try:
        # Build workflow
        workflow = build_workflow(
            db=db,
            tenant_id=current_user.tenant_id,
            domain_id=request.domain_id,
            neo4j_uri=settings.neo4j_uri,
            neo4j_user=settings.neo4j_user,
            neo4j_password=settings.neo4j_password
        )
        
        # Initial state
        initial_state = AnalyticsState(
            query=request.query,
            tenant_id=str(current_user.tenant_id),
            domain_id=str(request.domain_id),
            intent=None,
            requires_documents=False,
            requires_database=False,
            extracted_filters={},
            documents=[],
            doc_entities={},
            db_entities={},
            graph_filters={},
            sql_query=None,
            schema_context=None,
            db_results=None,
            final_answer=None,
            error=None
        )
        
        # Execute workflow
        import time
        start_time = time.time()
        result = workflow.invoke(initial_state)
        execution_time = (time.time() - start_time) * 1000
        
        if result.get("error"):
            raise HTTPException(status_code=400, detail=result["error"])
        
        return CrossDomainQueryResponse(
            query=request.query,
            results=result["final_answer"],
            sql_query=result.get("sql_query"),
            documents_used=len(result.get("documents", [])),
            execution_time_ms=execution_time
        )
        
    except Exception as exc:
        log.error("cross_domain_query_failed", error=str(exc))
        raise HTTPException(status_code=500, detail="Query execution failed")