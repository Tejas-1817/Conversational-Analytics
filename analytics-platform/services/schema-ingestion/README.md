# Schema Ingestion & Semantic Metadata Service

The core backend service of the Conversational Analytics Platform. 
It connects to customer databases, ingests and profiles schemas, detects relationships, classifies dimensions/measures, builds AI-enriched semantic models, and powers natural language SQL query planning and execution.

---

## 🚀 Pipeline & Feature Implementation Matrix

| Module / Pipeline Stage | Status | Description |
|---|---|---|
| **Metadata Repository (`migrations/`)** | ✅ Complete | Full DDL schema for Multi-tenant Data Sources, Ingestion Jobs, Semantic Layer, RLS & Audit Logs |
| **Source Connection & Security** | ✅ Implemented | Encrypted credentials (Fernet), read-only verification, statement timeouts |
| **Stage 1: Introspection** | ✅ Implemented | Database reflection (tables, columns, primary/foreign keys, schemas) |
| **Stage 2: Data Profiling** | ✅ Implemented | Column stats, distinct values, null rates, PII-masked sampling |
| **Stage 3: Relationship Detection** | ✅ Implemented | Declared FKs + Naming heuristics + Sampled value overlap + Structured LLM suggestions |
| **Stage 4: Role Classification** | ✅ Implemented | Automated labeling of dimensions, measures, keys, and attributes |
| **Stage 5: Semantic Generation** | ✅ Implemented | Copy-on-Write incremental versioning, AI metric/dimension enrichment, semantic graph validation, atomic promotion |
| **Vector Embedding Pipeline (`app/embeddings/`)** | ✅ Implemented | On-device sentence-transformers (`all-MiniLM-L6-v2`), tenant-isolated persistent ChromaDB vector store, feedback learning loop |
| **Schema Snapshot Exporter (`app/ingestion/`)** | ✅ Implemented | Automatic PII-masked DDL snapshotting (`v1.json`, `.txt`), vector embeddings export (`embeddings_<timestamp>.json`), persistent ChromaDB sync |
| **Chat, NLU & SQL Validation (`app/chat_sql/`)** | ✅ Implemented | Router Intent Classification ➔ Hybrid Entity Retrieval ➔ Offline AST SQL Validation (`sqlglot` + catalog check) ➔ Planner ➔ SQL Compiler & Executor |
| **Multi-Tenancy & RBAC** | ✅ Implemented | Tenant session scoping, Row-Level Security policies, `ADMIN`/`ANALYST`/`VIEWER` roles |
| **Pluggable LLM Registry** | ✅ Implemented | Ollama (local models), Gemini, HuggingFace, Mock providers |

---

## 🛠️ Quickstart

### 1. Environment Setup
```bash
cp .env.example .env

# Generate Fernet encryption key for stored connection credentials:
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

### 2. Seed Demo Database & Tenant Data
```bash
python scripts/seed_demo.py
```

### 3. Run Backend API & Background Worker

Open two separate terminals:

**Terminal A (API Server):**
```bash
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
# API Documentation: http://127.0.0.1:8000/docs
```

**Terminal B (RQ Worker):**
```bash
python -m app.worker
```

---

## 📁 Repository Layout

```text
migrations/                   PostgreSQL DDL migration scripts (Source of Truth)
app/config.py                 Settings & profiling guardrails
app/models.py                 SQLAlchemy ORM models (DataSource, TableMeta, SemanticModel, etc.)
app/security/crypto.py        Fernet credential encryption
app/connectors/factory.py     Read-only database engine factory + session guards
app/embeddings/               Vector embedding pipeline & persistent ChromaDB store
  ├── chroma_store.py         Tenant-isolated ChromaDB collection manager & retrieval filter
  ├── job.py                  Semantic object collector & batch embedding encoder
  ├── feedback_job.py         User feedback learning loop embedding job
  ├── provider.py             Abstract EmbeddingProvider interface
  ├── registry.py             Pluggable embedding registry (SentenceTransformers, Mock)
  └── providers/              Local sentence-transformers (`all-MiniLM-L6-v2`) implementation
app/chat_sql/                 Natural language to SQL execution engine & safety
  ├── schema_provider.py      Dynamic catalog builder for SQL generation
  ├── sql_generator.py        LLM query generator
  └── sql_validator.py        Offline AST parser (`sqlglot`), keyword filter, & catalog check
app/ingestion/
  ├── introspector.py         Stage 1: Catalog walk (SQLAlchemy Inspector)
  ├── profiler.py             Stage 2: Column stats & PII-masked sampling
  ├── relationships.py        Stage 3: FK, naming, value overlap, & structured LLM relationship detection
  ├── classifier.py           Stage 4: Dimension/measure heuristic role classification
  ├── semantic_generator.py   Stage 5: Incremental versioning & AI semantic layer builder
  ├── schema_export.py        Snapshot exporter (PII masking, JSON/TXT DDL, ChromaDB vector sync)
  └── pipeline.py             Orchestrates stages 1-5 as picklable RQ jobs
app/engine/
  ├── router_service.py       Intent classification (analytics vs greeting vs help)
  ├── retrieval_service.py    Keyword & vector hybrid retrieval for metrics/dimensions
  ├── planner_service.py      Prompt engineering & structured JSON query plan generation
  ├── compiler_service.py     Dialect-specific SQL generation & validation
  └── executor_service.py     Tenant-scoped SQL execution & result formatting
app/tasks/
  └── chat_tasks.py           5-Stage chat processing task & live trace updates
app/api/                      API Endpoints (sources, jobs, semantic, metadata, auth, users)
app/worker.py                 RQ background worker process (`python -m app.worker`)
```

---

## 🔐 Core System Guardrails

1. **Read-Only Session Isolation**: External database sessions carry connection-level read-only flags and statement timeouts.
2. **Read-Only Verification**: Source registration rejects credentials with write or DDL privileges.
3. **Sampled Profiling**: Data sampling is strictly bounded by configurable limits to prevent full table scans.
4. **PII Masking**: Sample values are PII-masked before persistence and before being sent to LLM prompts.
5. **Incremental Copy-on-Write Versioning**: Re-running ingestion on existing sources only updates changed tables and preserves human edits via versioning.
6. **Audit Trail**: All administrative and review actions land in `audit_log`.

---

## 📊 Dashboard AI Overview Summary

Dashboards are strictly creator-only (`404` for all non-creators) and support an on-demand **Summarize** workflow (`POST /dashboards/{dash_id}/summary/generate` + `PATCH /dashboards/{dash_id}`):

- **PII & Permissions**: Reuses `execute_insight_for_user` (table RBAC, 10,000-row cap, `mask_result_rows`). Masked columns and locked widgets are excluded from prompts.
- **Deterministic Facts & Grounding**: Computes stats in Python (`app/services/dashboard_summary.py`), wraps untrusted text in `<<<UNTRUSTED_DASHBOARD_FACTS>>>`, verifies numbers/dates/`[W#]` citations (1 automatic retry, then warning), and falls back to a deterministic summary if the LLM is unavailable.
- **Configuration (`app/config.py` / `.env`)**:
  - `DASHBOARD_SUMMARY_MAX_WIDGETS` (default `12`)
  - `DASHBOARD_SUMMARY_MAX_FACTS_CHARS` (default `12000`)
  - `DASHBOARD_SUMMARY_RATE_LIMIT` (default `10/hour` per user)
  - `DASHBOARD_SUMMARY_CACHE_TTL_SECONDS` (default `300`)
  - `DASHBOARD_SUMMARY_TIMEOUT_SECONDS` (default `45`)
  - **Tenant switch**: `tenant_policies.allow_dashboard_ai_summary` (`true` by default; returns `403` when `false`).
