"""
Document Retriever Agent for Agentic RAG (Phase 3)
SAFE: Only called when feature flag is enabled.
"""
from sqlalchemy.orm import Session
from typing import List, Dict, Any
import uuid
import structlog

from app.agents.state import AnalyticsState
from app.models import Domain
from app.rag.pipeline import retrieve
from app.rag.models import RetrievalScope

log = structlog.get_logger(__name__)

class DocumentRetrieverAgent:
    """Retrieve relevant documents using vector search."""
    
    def __init__(self, db: Session, embedding_provider):
        self.db = db
        self.embedding_provider = embedding_provider
    
    def retrieve(self, state: AnalyticsState) -> AnalyticsState:
        """Retrieve documents relevant to the query."""
        
        if not state["requires_documents"]:
            state["documents"] = []
            log.info("document_retrieval_skipped", reason="not_required")
            return state
        
        try:
            # Verify domain belongs to the tenant
            domain = self.db.query(Domain).filter(
                Domain.id == uuid.UUID(state["domain_id"]),
                Domain.tenant_id == uuid.UUID(state["tenant_id"])
            ).first()

            if not domain:
                log.warning("domain_not_found_or_unauthorized", 
                    domain_id=state["domain_    id"], 
                    tenant_id=state["tenan            t_id"])
                state["error"] = "Domain not found or access             deni            ed"
            return state

            # Build retrieval scope
            scope = RetrievalScope(
                tenant_id=state["tenant_id"],
                source_id=str(domain.source_id) if domain and domain.source_id else None,
                domain_id=state["domain_id"],
                object_types=["domain_document", "domain_child"]
            )
            
            chunks = retrieve(
                question=state["query"],
                scope=scope,
                db=self.db,
                conversation_context=""
            )

            # Agentic-specific reranking: boost chunks with entity mentions
            if chunks and state.get("extracted_filters"):
                # Simple heuristic: boost chunks that mention entities from filters
                entity_keywords = []
            if state["extracted_filters"].get("document_topic"):
                entity_keywords.append(state["extracted_filters"]["document_topic"].lower())
    
            # Re-rank by keyword presence
            def rerank_score(chunk):
                text_lower = chunk.text.lower()
                score = 1 - (chunk.distance if chunk.distance is not None else 0)
                # Boost if chunk contains entity keywords
                for kw in entity_keywords:
                    if kw in text_lower:
                        score *= 1.2  # 20% boost
                return score
    
            chunks.sort(key=rerank_score, reverse=True)
            chunks = chunks[:10]  # Keep top 10
            
            # Group chunks by document
            documents = {}
            for chunk in chunks:
                doc_id = chunk.document_id
                if doc_id not in documents:
                    documents[doc_id] = {
                        "document_id": doc_id,
                        "file_name": chunk.file_name,
                        "chunks": []
                    }
                documents[doc_id]["chunks"].append({
                    "text": chunk.text,
                    "relevance_score": 1 - (chunk.distance if chunk.distance is not None else 0),
                    "chunk_index": chunk.metadata.get("chunk_index")
                })
            
            state["documents"] = list(documents.values())
            
            log.info("documents_retrieved", 
                    document_count=len(state["documents"]),
                    chunk_count=len(chunks))
            
            return state
            
        except Exception as exc:
            log.error("document_retrieval_failed", error=str(exc))
            state["error"] = f"Document retrieval failed: {str(exc)}"
            return state