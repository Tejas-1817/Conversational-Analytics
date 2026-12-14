"""Test entity extractor before integration."""
from app.document_ingestion.entity_extractor import EntityExtractor

def test_entity_extractor():
    extractor = EntityExtractor()
    
    test_text = """
    CONTRACT AGREEMENT
    
    This Agreement is entered into on January 15, 2024, by and between:
    - Provider: Acme Corp
    - Customer: John Smith
    
    SERVICE TERMS
    The Provider agrees to deliver Enterprise Plan services...
    
    PRICING
    Monthly Fee: $5,000
    Annual Commitment: $50,000
    
    SLA TERMS
    Uptime Guarantee: 99.9%
    Response Time: 4 hours
    """
    
    entities = extractor.extract_entities(test_text)
    
    print("Extracted entities:")
    for entity_type, entity_list in entities.items():
        print(f"\n{entity_type}:")
        for entity in entity_list:
            print(f"  - {entity['name']} (confidence: {entity['confidence']})")
    
    # Assertions
    assert len(entities["customers"]) > 0, "Should extract customers"
    assert len(entities["products"]) > 0, "Should extract products"
    assert len(entities["amounts"]) > 0, "Should extract amounts"
    assert len(entities["dates"]) > 0, "Should extract dates"
    
    print("\n✅ All tests passed!")

if __name__ == "__main__":
    test_entity_extractor()