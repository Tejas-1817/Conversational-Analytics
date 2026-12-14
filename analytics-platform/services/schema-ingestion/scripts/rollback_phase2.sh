#!/bin/bash
# Rollback Phase 2: Entity Linking + Graph

echo "Rolling back Phase 2..."

# Disable feature flags
sed -i 's/enable_entity_linking: bool = True/enable_entity_linking: bool = False/' app/config.py
sed -i 's/enable_unified_graph: bool = True/enable_unified_graph: bool = False/' app/config.py

# Drop new table
psql -h staging-db -U postgres -d analytics_db -c "DROP TABLE IF EXISTS document_entity_links CASCADE;"

# Restart service
docker compose restart schema-ingestion

echo "Rollback complete. Phase 2 disabled."