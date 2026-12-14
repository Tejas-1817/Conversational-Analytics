"""
Unified Knowledge Graph for Document RAG + Graph RAG (Phase 2)
SAFE: Only called when feature flag is enabled.
"""
from neo4j import GraphDatabase
from typing import Dict, Any, List, Optional
import re
import uuid
import structlog

log = structlog.get_logger(__name__)

class UnifiedKnowledgeGraph:
    """Cross-domain knowledge graph connecting documents, database, and code."""
    
    def __init__(self, neo4j_uri: str, neo4j_user: str, neo4j_password: str):
        try:
            self.driver = GraphDatabase.driver(neo4j_uri, auth=(neo4j_user, neo4j_password))
            log.info("unified_graph_initialized", uri=neo4j_uri)
        except Exception as exc:
            log.error("unified_graph_init_failed", error=str(exc))
            raise
    
    def close(self):
        """Close Neo4j connection."""
        if self.driver:
            self.driver.close()
    
    def add_document_node(self, doc_id: str, metadata: Dict[str, Any]):
        """Add document to Neo4j graph."""
        try:
            with self.driver.session() as session:
                session.run("""
                    MERGE (d:Document {id: $doc_id})
                    SET d.file_name = $file_name,
                        d.domain_id = $domain_id,
                        d.document_type = $document_type,
                        d.tenant_id = $tenant_id,
                        d.created_at = datetime()
                """, doc_id=doc_id, **metadata)
                log.info("document_node_added", doc_id=doc_id)
        except Exception as exc:
            log.error("document_node_add_failed", doc_id=doc_id, error=str(exc))
    
    def add_entity_link(self, doc_id: str, entity_type: str, entity_name: str,
                       db_id: uuid.UUID, confidence: float):
        """Create cross-domain edge between document and database entity."""
        # Neo4j does not allow parameterized labels — validate and inline safely
        label = entity_type if entity_type and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", entity_type) else "Entity"
        try:
            with self.driver.session() as session:
                session.run(f"""
                    MERGE (d:Document {{id: $doc_id}})
                    MERGE (e:{label} {{id: $db_id}})
                    CREATE (d)-[:MENTIONS {{confidence: $confidence, entity_name: $entity_name}}]->(e)
                """, doc_id=doc_id, db_id=str(db_id),
                    confidence=confidence, entity_name=entity_name)
                log.info("entity_link_created", 
                        doc_id=doc_id, 
                        entity_type=entity_type,
                        entity_name=entity_name,
                        db_id=str(db_id))
        except Exception as exc:
            log.error("entity_link_failed", doc_id=doc_id, error=str(exc))
    
    def query_customers_from_documents(self, tenant_id: uuid.UUID) -> List[Dict[str, Any]]:
        """
        Find all customers mentioned in documents for a tenant.
        
        Returns:
            List of {"id": customer_id, "name": customer_name, "document_count": count}
        """
        try:
            with self.driver.session() as session:
                result = session.run("""
                    MATCH (d:Document)-[:MENTIONS]->(c:Customer)
                    WHERE d.tenant_id = $tenant_id
                    RETURN c.id as customer_id, c.name as customer_name, 
                           count(DISTINCT d) as document_count
                    ORDER BY document_count DESC
                """, tenant_id=str(tenant_id))
                
                customers = []
                for record in result:
                    customers.append({
                        "id": record["customer_id"],
                        "name": record["customer_name"],
                        "document_count": record["document_count"]
                    })
                
                log.info("customers_from_documents_queried", 
                        tenant_id=str(tenant_id),
                        customer_count=len(customers))
                return customers
                
        except Exception as exc:
            log.error("customers_from_documents_failed", error=str(exc))
            return []
    
    def get_join_path(self, table1: str, table2: str) -> Optional[Dict[str, Any]]:
        """
        Find shortest JOIN path between two tables using graph.
        
        Returns:
            {"tables": [...], "fk_columns": [...]} or None
        """
        try:
            with self.driver.session() as session:
                result = session.run("""
                    MATCH path = shortestPath((t1:Table {name: $table1})-[:FOREIGN_KEY*..3]-(t2:Table {name: $table2}))
                    RETURN [node in nodes(path) | node.name] as tables,
                           [rel in relationships(path) | rel.via] as fk_columns
                """, table1=table1, table2=table2)
                
                if result.peek():
                    record = result.single()
                    log.info("join_path_found", 
                            table1=table1, 
                            table2=table2,
                            path_length=len(record["tables"]))
                    return {
                        "tables": record["tables"],
                        "fk_columns": record["fk_columns"]
                    }
                
                log.warning("join_path_not_found", table1=table1, table2=table2)
                return None
                
        except Exception as exc:
            log.error("join_path_error", table1=table1, table2=table2, error=str(exc))
            return None