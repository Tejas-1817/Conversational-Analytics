"""One-off: re-index existing domain documents into the v2 Chroma collection."""
import os

from sqlalchemy.orm import sessionmaker

from app.db import get_engine
from app.models import Domain, DomainDocument
from app.rag.ingest import index_domain_document
from app.services.domain_parser import parse_document

Session = sessionmaker(bind=get_engine(), expire_on_commit=False)
db = Session()

docs = db.query(DomainDocument).all()
print(f"found {len(docs)} documents")

for doc in docs:
    domain = db.query(Domain).filter(Domain.id == doc.domain_id).first()
    if not domain:
        print(f"{doc.file_name}: SKIP (no domain)")
        continue
    if not os.path.exists(doc.file_path):
        print(f"{doc.file_name}: SKIP (file missing: {doc.file_path})")
        continue
    try:
        with open(doc.file_path, "rb") as f:
            text = parse_document(f.read(), doc.file_name)
        n = index_domain_document(
            db,
            text=text,
            tenant_id=str(domain.tenant_id),
            domain_id=str(doc.domain_id),
            document_id=str(doc.id),
            file_name=doc.file_name,
            source_id=str(domain.source_id) if domain.source_id else None,
        )
        print(f"{doc.file_name}: indexed {n} chunks")
    except Exception as exc:
        print(f"{doc.file_name}: FAILED {exc}")

db.close()
print("DONE")