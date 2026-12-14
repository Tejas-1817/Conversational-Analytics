"""Test entity linker before integration."""
from app.document_ingestion.entity_linker import EntityLinker
from app.db import get_session
from app.models import Customer
import uuid

def test_entity_linker():
    db = get_session()
    tenant_id = uuid.UUID("your-tenant-id")  # Replace with actual tenant ID
    
    linker = EntityLinker(db, tenant_id)
    
    # Test customer linking
    test_entities = [
        ("John Smith", 0.85),
        ("Acme Corp", 0.80),
        ("NonExistent Customer", 0.90),
    ]
    
    for entity_name, confidence in test_entities:
        customer_id = linker.link_customer(entity_name, confidence)
        if customer_id:
            customer = db.query(Customer).filter(Customer.id == customer_id).first()
            print(f"✅ Linked '{entity_name}' → {customer.name} (ID: {customer_id})")
        else:
            print(f"❌ Failed to link '{entity_name}'")
    
    db.close()

if __name__ == "__main__":
    test_entity_linker()