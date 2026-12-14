"""
Agent State Definition for Agentic RAG (Phase 3)
SAFE: Only used when feature flag is enabled.
"""
from typing import TypedDict, List, Dict, Any, Optional

class AnalyticsState(TypedDict):
    """State for cross-domain analytics workflow."""
    
    # Input
    query: str
    tenant_id: str
    domain_id: str
    
    # Query Analysis
    intent: Optional[str]  # "cross_domain" | "db_only" | "doc_only"
    requires_documents: bool
    requires_database: bool
    extracted_filters: Dict[str, Any]
    
    # Document Processing
    documents: List[Dict[str, Any]]
    doc_entities: Dict[str, List[str]]
    db_entities: Dict[str, List[str]]
    graph_filters: Dict[str, Any]
    
    # SQL Generation
    sql_query: Optional[str]
    schema_context: Optional[str]
    db_results: Optional[List[Dict[str, Any]]]
    
    # Final Output
    final_answer: Optional[Dict[str, Any]]
    error: Optional[str]