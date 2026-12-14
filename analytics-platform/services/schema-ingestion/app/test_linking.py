"""One-off verification: run entity linking against existing document_entities."""
from collections import Counter

from sqlalchemy.orm import sessionmaker

from app.db import get_engine
from app.models import (
    DocumentEntity,
    DocumentEntityLink,
    Domain,
    DomainDocument,
)
from app.document_ingestion.entity_linker import EntityLinker

Session = sessionmaker(bind=get_engine(), expire_on_commit=False)
db = Session()

docs = db.query(DomainDocument).all()
print(f"documents: {len(docs)}")

for doc in docs:
    domain = db.query(Domain).filter(Domain.id == doc.domain_id).first()
    if not domain:
        print(f"{doc.file_name}: NO DOMAIN, skip")
        continue
    entities = db.query(DocumentEntity).filter(
        DocumentEntity.document_id == doc.id
    ).all()
    if not entities:
        print(f"{doc.file_name}: no entities, skip")
        continue

    types = Counter(e.entity_type for e in entities)
    linker = EntityLinker(db, domain.tenant_id, domain.source_id)

    created = 0
    samples = []
    for e in entities:
        db_id = None
        etype = None
        if e.entity_type == "customer":
            db_id = linker.link_customer(e.entity_name, e.confidence)
            etype = "Customer"
        elif e.entity_type == "product":
            db_id = linker.link_product(e.entity_name, e.confidence)
            etype = "Product"
        elif e.entity_type == "organization":
            db_id = linker.link_account(e.entity_name, e.confidence)
            etype = "Account"

        if db_id:
            exists = db.query(DocumentEntityLink).filter(
                DocumentEntityLink.document_entity_id == e.id,
                DocumentEntityLink.database_id == db_id,
            ).first()
            if not exists:
                db.add(DocumentEntityLink(
                    document_entity_id=e.id,
                    entity_type=etype,
                    database_id=db_id,
                    link_confidence=e.confidence,
                    link_method="fuzzy_match",
                ))
                created += 1
                samples.append(f"{e.entity_name}->{db_id}")

    db.commit()
    print(f"{doc.file_name}: entities={len(entities)} types={dict(types)} links_created={created} {samples[:3]}")

db.close()
print("DONE")
