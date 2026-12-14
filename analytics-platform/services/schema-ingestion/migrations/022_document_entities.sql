-- Phase 1: Document Entity Extraction
-- SAFE: Only creates new table, doesn't modify existing tables

CREATE TABLE IF NOT EXISTS document_entities (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id UUID NOT NULL REFERENCES domain_documents(id) ON DELETE CASCADE,
    entity_type VARCHAR(50) NOT NULL,  -- customer, product, date, amount, organization
    entity_name VARCHAR(255) NOT NULL,
    entity_value TEXT,                  -- For amounts, dates, etc.
    confidence FLOAT NOT NULL,
    context TEXT,                       -- Surrounding text for verification
    start_pos INTEGER,
    end_pos INTEGER,
    created_at TIMESTAMP DEFAULT NOW()
);

-- Indexes for performance
CREATE INDEX IF NOT EXISTS idx_document_entities_doc_id ON document_entities(document_id);
CREATE INDEX IF NOT EXISTS idx_document_entities_type_name ON document_entities(entity_type, entity_name);
CREATE INDEX IF NOT EXISTS idx_document_entities_confidence ON document_entities(confidence);

-- Comments for documentation
COMMENT ON TABLE document_entities IS 'Structured entities extracted from uploaded documents (Phase 1)';
COMMENT ON COLUMN document_entities.entity_type IS 'Type: customer, product, date, amount, organization';
COMMENT ON COLUMN document_entities.confidence IS 'Extraction confidence score (0.0 to 1.0)';