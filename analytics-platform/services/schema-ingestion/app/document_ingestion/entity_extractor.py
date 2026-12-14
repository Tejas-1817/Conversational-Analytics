"""
Entity Extractor for Document RAG (Phase 1)
SAFE: This module is isolated and only called when feature flag is enabled.
"""
import spacy
import re
from typing import Dict, List, Any
import structlog

log = structlog.get_logger(__name__)

class EntityExtractor:
    """Extract structured entities from document text using spaCy NER."""
    
    def __init__(self):
        try:
            self.nlp = spacy.load("en_core_web_lg")
            log.info("entity_extractor_initialized")
        except Exception as exc:
            log.error("entity_extractor_init_failed", error=str(exc))
            raise
    
    def extract_entities(self, text: str) -> Dict[str, List[Dict[str, Any]]]:
        """
        Extract structured entities from document text.
        
        Args:
            text: Raw document text
            
        Returns:
            Dictionary of entity types to lists of entities
        """
        if not text or len(text.strip()) < 50:
            log.warning("entity_extraction_skipped", reason="text_too_short")
            return {}
        
        try:
            doc = self.nlp(text[:50000])  # Limit to 50k chars for performance
            entities = {
                "customers": [],
                "products": [],
                "dates": [],
                "amounts": [],
                "organizations": [],
            }
            
            # spaCy NER extraction
            for ent in doc.ents:
                entity_data = {
                    "name": ent.text,
                    "confidence": 0.85,  # Default confidence
                    "start": ent.start_char,
                    "end": ent.end_char
                }
                
                if ent.label_ == "PERSON":
                    entities["customers"].append(entity_data)
                elif ent.label_ == "ORG":
                    entities["organizations"].append(entity_data)
                elif ent.label_ == "MONEY":
                    entity_data["value"] = ent.text
                    entities["amounts"].append(entity_data)
                elif ent.label_ == "DATE":
                    entity_data["value"] = ent.text
                    entities["dates"].append(entity_data)
            
            # Custom product patterns
            product_patterns = [
                r'\b(Enterprise|Premium|Basic|Standard)\s+(Plan|Tier|Package)\b',
                r'\b(SaaS|API|Cloud)\s+(Service|Solution)\b'
            ]
            for pattern in product_patterns:
                matches = re.finditer(pattern, text, re.I)
                for match in matches:
                    entities["products"].append({
                        "name": match.group(),
                        "confidence": 0.75,
                        "start": match.start(),
                        "end": match.end()
                    })
            
            # Deduplicate entities
            for entity_type in entities:
                seen = set()
                unique = []
                for entity in entities[entity_type]:
                    key = entity["name"].lower()
                    if key not in seen:
                        seen.add(key)
                        unique.append(entity)
                entities[entity_type] = unique
            
            log.info("entities_extracted", 
                    customer_count=len(entities["customers"]),
                    product_count=len(entities["products"]),
                    date_count=len(entities["dates"]),
                    amount_count=len(entities["amounts"]))
            
            return entities
            
        except Exception as exc:
            log.error("entity_extraction_failed", error=str(exc))
            return {}