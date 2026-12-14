#!/bin/bash
# Complete rollback for Document RAG + Graph RAG + Agentic RAG

echo "=========================================="
echo "ROLLING BACK ALL PHASES"
echo "=========================================="

# Phase 3: Agentic RAG
echo "Disabling Phase 3 (Agentic RAG)..."
sed -i 's/enable_agentic_rag: bool = True/enable_agentic_rag: bool = False/' app/config.py
sed -i 's/enable_cross_domain_queries: bool = True/enable_cross_domain_queries: bool = False/' app/config.py

# Phase 2: Entity Linking + Graph
echo "Disabling Phase 2 (Entity Linking + Graph)..."
sed -i 's/enable_entity_linking: bool = True/enable_entity_linking: bool = False/' app/config.py
sed -i 's/enable_unified_graph: bool = True/enable_unified_graph: bool = False/' app/config.py

# Phase 1: Entity Extraction
echo "Disabling Phase 1 (Entity Extraction)..."
sed -i 's/enable_document_entity_extraction: bool = True/enable_document_entity_extraction: bool = False/' app/config.py

# Restart service
echo "Restarting service..."
docker compose restart schema-ingestion

echo "=========================================="
echo "ROLLBACK COMPLETE"
echo "=========================================="
echo "All features disabled. Service restarted."