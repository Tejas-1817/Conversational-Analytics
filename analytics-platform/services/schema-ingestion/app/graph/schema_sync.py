"""Sync ingested schema metadata into Neo4j for Graph RAG JOIN reasoning."""
import structlog
from sqlalchemy.orm import Session
from app.models import TableMeta, ColumnMeta, Relationship, DataSource

log = structlog.get_logger(__name__)

def sync_schema_to_graph(driver, db: Session, tenant_id) -> int:
    """MERGE Table/Column nodes and FOREIGN_KEY edges. Idempotent.

    TableMeta/ColumnMeta/Relationship have no tenant_id column — tenancy is
    scoped through DataSource (TableMeta.source_id -> DataSource.tenant_id).
    """
    source_ids = [s.id for s in db.query(DataSource.id).filter(
        DataSource.tenant_id == tenant_id).all()]
    tables = db.query(TableMeta).filter(
        TableMeta.source_id.in_(source_ids),
        TableMeta.is_active == True,  # noqa: E712
    ).all()

    table_ids = [t.id for t in tables]
    column_ids = [c.id for c in db.query(ColumnMeta.id).filter(
        ColumnMeta.table_id.in_(table_ids)).all()] if table_ids else []

    count = 0
    with driver.session() as s:
        # Batch fetch all columns for all tables at once
        all_columns = db.query(ColumnMeta).filter(
            ColumnMeta.table_id.in_(table_ids)
        ).all() if table_ids else []

        # Group columns by table_id
        columns_by_table = {}
        for col in all_columns:
            if col.table_id not in columns_by_table:
                columns_by_table[col.table_id] = []
            columns_by_table[col.table_id].append(col)

        # Process tables with batched columns
        for t in tables:
            s.run("MERGE (t:Table {id:$id}) SET t.name=$name, t.tenant_id=$tid",
                  id=str(t.id), name=t.table_name, tid=str(tenant_id))
            
            # Get columns for this table from the batched result
            table_columns = columns_by_table.get(t.id, [])
            for c in table_columns:
                s.run("MATCH (t:Table {id:$tid}) MERGE (c:Column {id:$cid}) "
                      "SET c.name=$cname MERGE (t)-[:HAS_COLUMN]->(c)",
                      tid=str(t.id), cid=str(c.id), cname=c.column_name)
                count += 1
        
        # Process relationships
        for r in db.query(Relationship).filter(
                Relationship.from_column_id.in_(column_ids)).all() if column_ids else []:
            s.run("MATCH (a:Column {id:$f}) MATCH (b:Column {id:$t2}) "
                  "MERGE (a)-[:FOREIGN_KEY {via:$via}]->(b)",
                  f=str(r.from_column_id), t2=str(r.to_column_id), via=r.source or "inferred")
    
    log.info("schema_graph_synced", tables=len(tables), columns=count)
    return count