"""
Entity Linker Agent for Agentic RAG (Phase 3)
SAFE: Only called when feature flag is enabled.
"""
from sqlalchemy.orm import Session
import uuid
import structlog

from app.agents.state import AnalyticsState
from app.document_ingestion.entity_linker import EntityLinker
from app.models import DocumentEntity, DocumentEntityLink

log = structlog.get_logger(__name__)

class EntityLinkerAgent:
    """Link document entities to database records."""
    
    def __init__(self, db: Session, tenant_id: uuid.UUID, source_id: uuid.UUID | None = None):
        self.db = db
        self.tenant_id = tenant_id
        self.linker = EntityLinker(db, tenant_id, source_id)
    
    def link(self, state: AnalyticsState) -> AnalyticsState:
        """Link entities from retrieved documents to database."""
        
        if not state["documents"]:
            state["db_entities"] = {}
            log.info("entity_linking_skipped", reason="no_documents")
            return state
        
        try:
            linked_customers = []
            linked_products = []
            linked_accounts = []
            
            
            for doc in state["documents"]:
                # Get entities for this document
                doc_entities = self.db.query(DocumentEntity).filter(
                    DocumentEntity.document_id == doc["document_id"]
                ).all()
                
                for entity in doc_entities:
                    if entity.entity_type == "customer":
                        customer_id = self.linker.link_customer(entity.entity_name, entity.confidence)
                        if customer_id:
                            linked_customers.append(customer_id)
                    elif entity.entity_type == "product":
                        product_id = self.linker.link_product(entity.entity_name, entity.confidence)
                        if product_id:
                            linked_products.append(product_id)
                    elif entity.entity_type == "organization":
                        account_id = self.linker.link_account(entity.entity_name, entity.confidence)
                        if account_id:
                            linked_accounts.append(account_id)
            
            state["db_entities"] = {
                "customer_ids": list(set(linked_customers)),
                "product_ids": list(set(linked_products)),
                "account_ids": list(set(linked_accounts))
            }
            
            # Build graph filters
            state["graph_filters"] = {
                "customer_id IN": state["db_entities"]["customer_ids"],
                "document_type": state["extracted_filters"].get("document_type")
            }
            
            log.info("entities_linked", 
                    customers=len(state["db_entities"]["customer_ids"]),
                    products=len(state["db_entities"]["product_ids"]))
            
            return state
            
        except Exception as exc:
            log.error("entity_linking_failed", error=str(exc))
            state["error"] = f"Entity linking failed: {str(exc)}"
            return state