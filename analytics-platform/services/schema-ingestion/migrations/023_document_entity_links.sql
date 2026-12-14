-- Phase 2: Entity Linking
-- SAFE: Only creates new table

CREATE TABLE IF NOT EXISTS document_entity_links (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    document_entity_id UUID NOT NULL REFERENCES document_entities(id) ON DELETE CASCADE,
    entity_type VARCHAR(50) NOT NULL,  -- 'Customer', 'Product', 'Account'
    database_id TEXT NOT NULL,          -- ID in customers/products/accounts table
    link_confidence FLOAT NOT NULL,
    link_method VARCHAR(50),            -- 'exact_match', 'fuzzy_match', 'manual'
    created_at TIMESTAMP DEFAULT NOW()
);

-- Indexes
CREATE INDEX IF NOT EXISTS idx_entity_links_entity_id ON document_entity_links(document_entity_id);
CREATE INDEX IF NOT EXISTS idx_entity_links_db_id ON document_entity_links(database_id, entity_type);
CREATE INDEX IF NOT EXISTS idx_entity_links_confidence ON document_entity_links(link_confidence);

-- Comments
COMMENT ON TABLE document_entity_links IS 'Links between document entities and database records (Phase 2)';
COMMENT ON COLUMN document_entity_links.link_method IS 'How the link was created: exact_match, fuzzy_match, manual';