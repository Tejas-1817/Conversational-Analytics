"""One-off: push MENTIONS edges to Neo4j for existing document_entity_links."""
from sqlalchemy.orm import sessionmaker

from app.config import get_settings
from app.db import get_engine
from app.graph.unified_graph import UnifiedKnowledgeGraph
from app.models import DocumentEntity, DocumentEntityLink, Domain, DomainDocument

Session = sessionmaker(bind=get_engine(), expire_on_commit=False)
db = Session()
settings = get_settings()

links = db.query(DocumentEntityLink).join(
    DocumentEntity, DocumentEntityLink.document_entity_id == DocumentEntity.id
).all()
print(f"links in DB: {len(links)}")

graph = UnifiedKnowledgeGraph(
    neo4j_uri=settings.neo4j_uri,
    neo4j_user=settings.neo4j_user,
    neo4j_password=settings.neo4j_password,
)

done = set()
for link in links:
    entity = db.query(DocumentEntity).filter(
        DocumentEntity.id == link.document_entity_id
    ).first()
    doc = db.query(DomainDocument).filter(
        DomainDocument.id == entity.document_id
    ).first()
    if not doc:
        continue
    domain = db.query(Domain).filter(Domain.id == doc.domain_id).first()
    key = str(doc.id)
    if key not in done:
        graph.add_document_node(
            doc_id=key,
            metadata={
                "file_name": doc.file_name,
                "domain_id": str(doc.domain_id),
                "document_type": "domain_document",
                "tenant_id": str(domain.tenant_id) if domain else "",
            },
        )
        done.add(key)
    graph.add_entity_link(
        doc_id=key,
        entity_type=link.entity_type,
        entity_name=entity.entity_name,
        db_id=link.database_id,
        confidence=link.link_confidence,
    )
    print(f"  {doc.file_name}: {entity.entity_name} -> {link.database_id}")

db.close()
print("DONE")
