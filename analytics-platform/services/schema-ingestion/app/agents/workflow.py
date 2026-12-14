"""
LangGraph Workflow for Agentic RAG (Phase 3)
SAFE: Only called when feature flag is enabled.
"""
from langgraph.graph import StateGraph, END
from sqlalchemy.orm import Session
import uuid
import structlog

from app.agents.state import AnalyticsState
from app.agents.query_parser import QueryParserAgent
from app.agents.document_retriever import DocumentRetrieverAgent
from app.agents.entity_linker import EntityLinkerAgent
from app.agents.schema_reasoner import SchemaReasonerAgent
from app.agents.sql_generator import SQLGeneratorAgent
from app.agents.data_fusion import DataFusionAgent
from app.graph.unified_graph import UnifiedKnowledgeGraph
from app.embeddings.registry import get_embedding_provider

log = structlog.get_logger(__name__)

def build_workflow(db: Session, tenant_id: uuid.UUID, domain_id: uuid.UUID, 
                  neo4j_uri: str, neo4j_user: str, neo4j_password: str) -> StateGraph:
    """Build LangGraph workflow for cross-domain analytics."""
    
    # Resolve source_id from domain -> tables -> source
    from app.models import DomainTable, TableMeta
    dts = db.query(DomainTable).filter(DomainTable.domain_id == domain_id).all()
    tm = db.query(TableMeta).filter(TableMeta.id.in_([d.table_id for d in dts])).first()
    source_id = tm.source_id if tm else None
    
    # Initialize agents
    query_parser = QueryParserAgent()
    doc_retriever = DocumentRetrieverAgent(db, get_embedding_provider())
    entity_linker = EntityLinkerAgent(db, tenant_id, source_id)
    
    graph = UnifiedKnowledgeGraph(neo4j_uri, neo4j_user, neo4j_password)
    try:
        from app.graph.schema_sync import sync_schema_to_graph
        sync_schema_to_graph(graph.driver, db, tenant_id)
    finally:
        # Ensure connection is closed even if sync fails
        if hasattr(graph, 'close'):
            graph.close()
    schema_reasoner = SchemaReasonerAgent(db)
    
    sql_generator = SQLGeneratorAgent()
    data_fusion = DataFusionAgent(db)
    
    # Build workflow
    workflow = StateGraph(AnalyticsState)
    
    # Add nodes
    workflow.add_node("parse_query", query_parser.parse)
    workflow.add_node("retrieve_documents", doc_retriever.retrieve)
    workflow.add_node("link_entities", entity_linker.link)
    workflow.add_node("reason_schema", schema_reasoner.reason)
    workflow.add_node("generate_sql", sql_generator.generate)
    workflow.add_node("execute_sql", lambda s: execute_sql_node(s, db, domain_id))
    workflow.add_node("merge_results", data_fusion.merge)
    
    # Define edges
    workflow.set_entry_point("parse_query")
    workflow.add_edge("parse_query", "retrieve_documents")
    workflow.add_edge("retrieve_documents", "link_entities")
    workflow.add_edge("link_entities", "reason_schema")
    workflow.add_edge("reason_schema", "generate_sql")
    workflow.add_edge("generate_sql", "execute_sql")
    workflow.add_edge("execute_sql", "merge_results")
    workflow.add_edge("merge_results", END)
    
    return workflow.compile()

def execute_sql_node(state: AnalyticsState, db: Session, domain_id: uuid.UUID) -> AnalyticsState:
    from app.chat_sql.sql_executor import SQLExecutor
    from app.models import DomainTable, TableMeta, DataSource

    if not state.get("sql_query"):
        return state
    # Resolve DataSource via domain -> tables -> source
    dts = db.query(DomainTable).filter(DomainTable.domain_id == domain_id).all()
    table_ids = [d.table_id for d in dts]
    tm = db.query(TableMeta).filter(TableMeta.id.in_(table_ids)).first()
    source = db.query(DataSource).filter(DataSource.id == tm.source_id).first() if tm else None
    if not source:
        state["error"] = "No data source found for domain"
        return state

    # Validate SQL is read-only before execution
    sql_query = state["sql_query"].strip().upper()
    forbidden_keywords = ["INSERT", "UPDATE", "DELETE", "DROP", "CREATE", "ALTER", "TRUNCATE", "GRANT", "REVOKE"]
    for keyword in forbidden_keywords:
        if keyword in sql_query:
            state["error"] = f"Forbidden SQL operation detected: {keyword}"
            log.warning("sql_validation_failed", keyword=keyword, query=state["sql_query"])
            return state

    # Ensure it's a SELECT query
    if not sql_query.startswith("SELECT") and not sql_query.startswith("WITH"):
        state["error"] = "Only SELECT queries are allowed"
        log.warning("sql_validation_failed", reason="not_select", query=state["sql_query"])
        return state

    # Execute with additional safety
    rows, count, elapsed, columns, error, truncated = SQLExecutor.execute_query(
        state["sql_query"], source=source, limit=1000, timeout_ms=10000
    )
    if error:
        state["error"] = error
        return state
    state["db_results"] = [dict(r._mapping) if hasattr(r, "_mapping") else dict(r) for r in rows]
    return state