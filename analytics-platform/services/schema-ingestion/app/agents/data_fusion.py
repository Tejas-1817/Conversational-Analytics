"""
Data Fusion Agent for Agentic RAG (Phase 3)
Merges SQL results with document evidence.
SAFE: Only called when feature flag is enabled.
"""
from sqlalchemy.orm import Session
import structlog

import uuid
from app.agents.state import AnalyticsState
from app.models import DocumentEntity, DocumentEntityLink

log = structlog.get_logger(__name__)

class DataFusionAgent:
    """Merge SQL results with document evidence."""
    
    def __init__(self, db: Session):
        self.db = db
    
    def merge(self, state: AnalyticsState) -> AnalyticsState:
        """Combine SQL results with document snippets."""
        
        if not state["db_results"]:
            state["final_answer"] = {"error": "No results found"}
            log.warning("data_fusion_no_results")
            return state
        
        try:
            # Collect all entity links for retrieved documents once (avoids N+1 queries)
            doc_ids = [doc["document_id"] for doc in state["documents"]]
            rows = (
                self.db.query(DocumentEntityLink, DocumentEntity)
                .join(DocumentEntity, DocumentEntityLink.document_entity_id == DocumentEntity.id)
                .filter(DocumentEntity.document_id.in_(doc_ids))
                .filter(DocumentEntity.tenant_id == uuid.UUID(state["tenant_id"]))
                .all()
            ) if doc_ids else []

            # Index evidence by link key: "accounts:36" -> "36"
            doc_by_id = {str(d["document_id"]): d for d in state["documents"]}
            evidence_by_key: dict[str, list] = {}
            for link, entity in rows:
                key = str(link.database_id).split(":")[-1]
                doc = doc_by_id.get(str(entity.document_id))
                if not doc:
                    continue
                evidence_by_key.setdefault(key, []).append({
                    "document_id": str(entity.document_id),
                    "file_name": doc["file_name"],
                    "entity_name": entity.entity_name,
                    "snippet": doc["chunks"][0]["text"][:200] if doc["chunks"] else "",
                    "relevance_score": doc["chunks"][0]["relevance_score"] if doc["chunks"] else 0,
                })

            merged = []
            for db_row in state["db_results"]:
                # Collect all id-like values in the row (account_id, id, etc.)
                id_values = {
                    str(v) for k, v in db_row.items()
                    if v is not None and (k == "id" or k.endswith("_id"))
                }
                # First name-like column becomes the display name
                name_value = next(
                    (db_row[k] for k in db_row if k == "name" or k.endswith("name")),
                    None,
                )

                # Gather evidence whose link key matches any id value in this row
                evidence, seen = [], set()
                for key in id_values:
                    for e in evidence_by_key.get(key, []):
                        if e["document_id"] not in seen:
                            seen.add(e["document_id"])
                            evidence.append(e)

                merged.append({
                    "data": db_row,
                    "entity_name": name_value,
                    "evidence": evidence,
                })

            state["final_answer"] = {
                "rows": merged,
                "row_count": len(state["db_results"]),
                "sql_query": state["sql_query"],
                "documents_used": len(state["documents"]),
            }

            log.info("data_fused",
                    row_count=len(merged),
                    documents_used=len(state["documents"]))

            return state
            
        except Exception as exc:
            log.error("data_fusion_failed", error=str(exc))
            state["error"] = f"Data fusion failed: {str(exc)}"
            return state