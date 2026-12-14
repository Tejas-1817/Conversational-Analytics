"""One-off: exercise the Phase 3 agentic workflow end-to-end (no HTTP)."""
import time
import uuid

from sqlalchemy.orm import sessionmaker

from app.config import get_settings
from app.db import get_engine
from app.models import User
from app.agents.state import AnalyticsState
from app.agents.workflow import build_workflow

Session = sessionmaker(bind=get_engine(), expire_on_commit=False)
db = Session()
settings = get_settings()

user = db.query(User).filter(User.email == "admin@example.com").first()
print("user:", user.id if user else None, "tenant:", user.tenant_id if user else None)

domain_id = uuid.UUID("86bdea63-825c-4e3a-a72b-125ded8fc985")  # Customer360
query = "What do we know about Futura Energy?"

print("building workflow (triggers schema_sync)...")
workflow = build_workflow(
    db=db,
    tenant_id=user.tenant_id,
    domain_id=domain_id,
    neo4j_uri=settings.neo4j_uri,
    neo4j_user=settings.neo4j_user,
    neo4j_password=settings.neo4j_password,
)

initial_state = AnalyticsState(
    query=query,
    tenant_id=str(user.tenant_id),
    domain_id=str(domain_id),
    intent=None,
    requires_documents=False,
    requires_database=False,
    extracted_filters={},
    documents=[],
    doc_entities={},
    db_entities={},
    graph_filters={},
    sql_query=None,
    db_results=None,
    final_answer=None,
    error=None,
)

start = time.time()
result = workflow.invoke(initial_state)
elapsed = (time.time() - start) * 1000

print(f"\n=== RESULT ({elapsed:.0f} ms) ===")
print("error:", result.get("error"))
print("intent:", result.get("intent"))
print("sql_query:", result.get("sql_query"))
print("documents_used:", len(result.get("documents", [])))
print("final_answer:", str(result.get("final_answer"))[:2000])
db.close()
