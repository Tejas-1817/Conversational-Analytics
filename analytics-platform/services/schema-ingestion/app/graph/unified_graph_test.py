"""Test unified graph before integration."""
from app.graph.unified_graph import UnifiedKnowledgeGraph
from app.config import get_settings
import uuid

def test_unified_graph():
    settings = get_settings()
    
    graph = UnifiedKnowledgeGraph(
        neo4j_uri=settings.neo4j_uri,
        neo4j_user=settings.neo4j_user,
        neo4j_password=settings.neo4j_password
    )
    
    # Test adding document node
    doc_id = str(uuid.uuid4())
    graph.add_document_node(doc_id, {
        "file_name": "test_contract.pdf",
        "domain_id": str(uuid.uuid4()),
        "document_type": "domain_document",
        "tenant_id": str(uuid.uuid4())
    })
    
    # Test adding entity link
    customer_id = uuid.uuid4()
    graph.add_entity_link(
        doc_id=doc_id,
        entity_type="Customer",
        entity_name="John Smith",
        db_id=customer_id,
        confidence=0.85
    )
    
    # Test querying
    customers = graph.query_customers_from_documents(uuid.uuid4())
    print(f"Found {len(customers)} customers")
    
    # Test JOIN path
    join_path = graph.get_join_path("customers", "orders")
    print(f"Join path: {join_path}")
    
    graph.close()
    print("✅ Graph tests passed!")

if __name__ == "__main__":
    test_unified_graph()