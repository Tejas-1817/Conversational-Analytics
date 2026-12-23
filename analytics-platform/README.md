# Conversational Analytics Platform & Code Intelligence

An enterprise-grade, multi-tenant **AI Conversational Analytics & Code Intelligence Platform** that transforms natural-language business questions into validated read-only SQL queries, interactive visualizations, live dashboards, domain-document insights, cross-domain knowledge graph reasoning, and Git repository architecture analysis.

Built with a **hybrid local-first & cloud-ready** architecture featuring **Hybrid RAG v2** (ChromaDB + PostgreSQL Full-Text Search + FlashRank), **Docling** document ingestion, **spaCy + RapidFuzz** entity extraction & linking, **Neo4j** knowledge graphs (Unified Document/Schema Graph & Code Intelligence GraphRAG), **LangGraph** Agentic RAG, and multi-provider LLM support (**Gemini**, **Ollama**, and **HuggingFace**).

---

## Key Features

### 1. Conversational Analytics & Multi-Turn Text-to-SQL (`app/chat_sql/`)
- **Context-Aware Multi-Turn Conversations**: Persists user questions, assistant responses, `generated_sql`, and structured `result_data` per conversation (`conversations` and `conversation_messages` tables). Supports `[Turn N]` and `[LATEST NON-EMPTY RESULT]` anchoring so follow-up questions (e.g., *"From these, show only..."*, *"Sort them by..."*) preserve prior entity subsets and filters across SQL generation, `review_sql`, `refine_sql`, `plan_multi_queries`, and `AnswerSynthesizer`.
- **Intent Classification & Multi-Query Planning**: Classifies questions into `data`, `strategy`, or `hybrid`, decomposing complex strategic questions into multiple focused SQL sub-queries (`plan_multi_queries`).
- **Offline AST Validation & Self-Correction Loop**: Validates generated SQL with `sqlglot` against the connected dialect and authorized table catalog (`SQLValidator`), runs semantic SQL review (`review_sql`), preflights queries, and performs bounded correction retries (`refine_sql`).
- **Domain Document Fallback**: When a question cannot be answered from database tables alone, falls back to retrieved Domain Knowledge Base documents to synthesize grounded answers with citations.
- **Multi-Tenant Redis Cache**: Caches standalone non-empty query results keyed by `(tenant_id, source_id, domain_id, question)` while bypassing cache for follow-up turns.
- **Copilot Chat UI**: Streaming SSE responses (`/api/v1/chat/sql/stream`), collapsible **Show Generated SQL Query** and **View Raw Data Grid** accordions, suggested follow-ups (`ChatRecommender`), feedback thumbs up/down, stop-generation support, and chat history management.

---

### 2. Hybrid RAG v2 & Domain Knowledge Base (`app/rag/`, `app/api/domains_router.py`)
- **Hybrid Retrieval Pipeline (`RAG_PIPELINE_V2`)**: Combines LLM query rewriting (`query_rewriter.py`), dense vector retrieval in ChromaDB (`_v2` collections), PostgreSQL full-text sparse search (`rag_chunks` table, `018_rag_chunks.sql`), Reciprocal Rank Fusion (`hybrid.py`), FlashRank cross-encoder reranking (`ms-marco-MiniLM-L-12-v2`), and citation grounding (`grounding.py`).
- **Docling Document Parsing (`app/services/domain_parser.py`)**: Ingests PDF, DOCX, XLSX, CSV, Markdown, HTML, PPTX, and TXT files (up to 20 MB) into Domains, extracting structured sections, parent-child chunks, and LLM-extracted business glossary terms (`DomainTerm`).
- **On-Device & Cloud Vector Storage (`app/embeddings/`)**: Uses local SentenceTransformers (`all-MiniLM-L6-v2`) embeddings with ChromaDB in `local`, `cloud` (Chroma Cloud), or `ephemeral` mode, plus approved SQL feedback embedding jobs (`feedback_job.py`).
- **Domain Relationship Graph**: Provides RBAC-filtered table/column/relationship graph visualization (`GET /domains/{domain_id}/graph`).

---

### 3. Document Entity Extraction, Unified Graph & Agentic RAG (`app/document_ingestion/`, `app/graph/`, `app/agents/`)
*(Feature-flag gated via `ENABLE_DOCUMENT_ENTITY_EXTRACTION`, `ENABLE_ENTITY_LINKING`, `ENABLE_UNIFIED_GRAPH`, and `ENABLE_AGENTIC_RAG`.)*
- **Entity Extraction (Phase 1 — `app/document_ingestion/entity_extractor.py`)**: Extracts `PERSON` (customers), `ORG` (organizations), `MONEY`, `DATE`, and product patterns from uploaded documents using **spaCy** (`en_core_web_lg`), storing results in `document_entities` (`022_document_entities.sql`).
- **Entity Linking (Phase 2 — `app/document_ingestion/entity_linker.py`)**: Fuzzy-matches extracted document entities against connected customer database tables (`RapidFuzz` `token_sort_ratio`) and stores links in `document_entity_links` (`023_document_entity_links.sql`).
- **Unified Knowledge Graph (Phase 2 — `app/graph/`)**: Syncs database schema metadata (`Table`, `Column`, `FOREIGN_KEY`) into **Neo4j** (`schema_sync.py`) and connects `:Document` nodes to database entity nodes via `:MENTIONS` edges (`unified_graph.py`).
- **Agentic RAG Workflow (Phase 3 — `app/agents/`, `app/api/agentic_rag.py`)**: Orchestrates a **LangGraph** state machine (`parse_query` → `retrieve_documents` → `link_entities` → `reason_schema` → `generate_sql` → `execute_sql` → `merge_results`) exposed at `POST /agentic-rag/cross-domain-query`.

---

### 4. Enterprise Visualization Pipeline & Live Dashboards (`app/engine/`, `ChartRenderer.tsx`)
- **Result Inspection & Deterministic Recommendation (`ResultInspector` + `ChartRecommender`)**: Profiles columns into `NUMERIC`, `PERCENTAGE`, `TIME_SERIES`, and `CATEGORICAL` using token-boundary rules and strict numeric value verification so text-only results render cleanly as tables rather than empty charts.
- **Supported Visuals (ECharts + React)**:
  - **KPI Card**, **Multi-KPI Cards**, **Entity Detail Card**
  - **Bar Chart**, **Horizontal Leaderboard**, **Line Chart**, **Area Chart**, **Pie / Donut Chart**
  - **Dual-Axis Combo Chart**, **Scatter**, **Pareto (80/20)**, **Funnel**, **Heatmap**, **Treemap**, **Gantt**, and **Geo Map**
  - **Interactive Data Grid (`InstantFilterTable`)** with per-column value checklists, search, sorting, column hiding, `(Blank)` filtering, PNG download, and CSV export
- **Live Dashboards, Tabs & AI Overview Summaries (`app/api/dashboards.py`, `app/services/dashboard_summary.py`)**:
  - Multi-answer bulk save from chat, drag-and-drop grid layouts (`react-grid-layout`), named multi-tab dashboards, narrative Markdown widgets, and AI-generated dashboard overview summaries (`021_dashboard_ai_summary_and_privacy.sql`).
  - Permission-fingerprinted live query cache (`dashboard_cache.py`), read-only insight execution, creator-private dashboard visibility defaults (`private`), and tenant-level AI summary policy toggles.

---

### 5. Multi-Source Connectors & Semantic Layer (`app/connectors/`, `app/ingestion/`, `app/semantic/`)
- **Implemented Data Source Connectors (`app/connectors/factory.py`)**:
  - **PostgreSQL** (`postgres`)
  - **MySQL** (`mysql`)
  - **Microsoft SQL Server / T-SQL** (`mssql`)
  - **Amazon Redshift** (`redshift`)
  - **Excel Workbooks** (`excel`, `.xlsx` materialized into read-only SQLite `?mode=ro`)
  - **Snowflake** (`snowflake`) — implemented in UI, API, connector factory, introspector, validator, and executor *(username/password auth only; MFA/key-pair/SSO not yet supported; `registry.py` list not yet synced)*
  - **Databricks** (`databricks`) — implemented in UI, API, connector factory, introspector, validator, and executor via PAT or OAuth client credentials *(`registry.py` list not yet synced)*
- **Planned / Not Yet Implemented**:
  - **BigQuery** (`bigquery`) — listed as `coming_soon` in the UI and present in the Postgres `source_type` enum only; connector, API schema, SQL executor/validator dialects, and Python drivers (`google-cloud-bigquery`, `sqlalchemy-bigquery`) are not yet implemented.
- **Automated 5-Stage Ingestion (`app/ingestion/pipeline.py`)**: Catalog introspection → PII-masked sampled profiling → FK/naming/value-overlap/LLM relationship detection → column role classification → versioned semantic layer generation (`metrics`, `dimensions`, `synonyms`, `business_glossary`). Also includes deterministic semantic generation (`app/semantic_engine/`, `app/api/deterministic_semantic.py`) and context-layer governance/rules (`app/context_layer/`).

---

### 6. GraphRAG Code Intelligence (`app/code_intel/`, `app/api/code_repos.py`)
- **Git Repository Ingestion**: Clones Git repositories (`GitPython`) and tracks branch indexing via background workers.
- **Multi-Language AST Parsing & Neo4j Knowledge Graph**: Parses source files into `Repository`, `File`, `Class`, `Function`, and `Import` nodes and structural edges (`graph_writer.py`).
- **Hybrid Code Retrieval**: Combines Neo4j Cypher traversal with ChromaDB AST-chunk vectors (`vector_writer.py`, `graphrag_query.py`) to return code snippets, graph facts, and referenced symbols.

---

### 7. Enterprise Security, RBAC & Multi-Tenancy (`app/api/deps.py`, `app/security/`, `app/main.py`)
- **Read-Only Connections & Guardrails**: External DB registration checks privileges (rejects write/DDL grants on Postgres/MySQL/MSSQL and blocks `ACCOUNTADMIN`/`SECURITYADMIN` on Snowflake) and sets per-connection timeouts (`statement_timeout_ms`).
- **Outbound Network Policy (`app/connectors/network_policy.py`)**: Guards DB connections against SSRF/loopback access (`DATABASE_ALLOW_LOOPBACK`, `DATABASE_ALLOWED_PRIVATE_CIDRS`).
- **AST SQL Safety**: `sqlglot` rejects non-`SELECT`/`WITH` statements, mutations (`INSERT`, `UPDATE`, `DELETE`, `DROP`, `ALTER`, `CREATE`, `TRUNCATE`), and unauthorized tables.
- **Auth & Access Control**: JWT access + refresh tokens, optional OIDC/SSO (`OIDC_ENABLED`), API keys (`api_keys.py`), RBAC roles (`ADMIN`, `USER`, `ANALYST`, `VIEWER`), granular per-source, per-table, and per-domain ACLs, plus RLS & column security models (`app/security/rls.py`, `app/security/column_security.py`).
- **Credential Encryption & HTTP Hardening**: Fernet symmetric encryption or HashiCorp Vault (`SECRET_BACKEND=vault`), OWASP security headers middleware, CORS allowlists, request size limits, correlation IDs, and `slowapi` rate limiting.

---

## Architecture & Tech Stack

| Component | Technologies |
| :--- | :--- |
| **Frontend UI** | React 19, TypeScript 6, Vite 8, TanStack React Query, Zod, ECharts (`echarts`, `echarts-for-react`), `react-grid-layout`, React Router 7, Lucide Icons, `react-markdown` + `remark-gfm`, Vitest + Testing Library, Oxlint |
| **Backend API** | Python 3.10+ / 3.13 (Docker image: `python:3.12-slim` with CPU-only PyTorch), FastAPI, SQLAlchemy 2.0 ORM, Pydantic v2, Structlog, `sqlglot`, Pandas, OpenPyXL |
| **Document & RAG Pipeline** | Docling, SentenceTransformers (`all-MiniLM-L6-v2`), FlashRank (`ms-marco-MiniLM-L-12-v2`), ChromaDB (local / Chroma Cloud / ephemeral), PostgreSQL FTS (`rag_chunks`) |
| **Entity, Graph & Agentic Stack** | spaCy (`en_core_web_lg`), RapidFuzz / FuzzyWuzzy, Neo4j 5 (`neo4j`), LangGraph + LangChain |
| **Data Warehouse Drivers** | `psycopg`, `pymysql`, `pymssql`, `pyodbc`, `snowflake-sqlalchemy` + `snowflake-connector-python`, `databricks-sqlalchemy` + `databricks-sql-connector` |
| **Code Intelligence** | `GitPython`, multi-language AST parser, Neo4j, ChromaDB |
| **LLM Providers** | Gemini (`google-genai`), Ollama (local models), HuggingFace, Mock |
| **Task Queue & Cache** | Redis 7 + RQ (`app.worker`) for background jobs, plus Redis query/dashboard caches |
| **Metadata DB** | PostgreSQL 16 (`migrations/001_init.sql` through `023_document_entity_links.sql`) |

---

## Quickstart & Local Deployment

### Prerequisites
- **Node.js** 18+
- **Python** 3.10+ (tested locally on 3.13; Docker uses `python:3.12-slim`)
- **Docker** (or local PostgreSQL 16 & Redis 7)
- *(Optional)* **Neo4j** for Code Intelligence and Unified Knowledge Graph features
- *(Optional)* **Ollama** locally, or a **Gemini** / **HuggingFace** API key

---

### Step 1: Start Infrastructure (PostgreSQL & Redis)

From `services/schema-ingestion`:

```bash
cd services/schema-ingestion
docker compose up -d metadata-db redis
```

*(Optional)* Start the sample PostgreSQL source database (`demo-source-db` on port `5443`):

```bash
docker compose up -d demo-source-db
```

Docker Compose exposes `metadata-db` on host port **`5442`** and `redis` on host port **`6380`** by default.

*(Optional)* To build and run the backend containers (`api` and `worker`) via Docker Compose:

```bash
docker compose build
docker compose up -d api worker
```

*(The `Dockerfile` installs CPU-only PyTorch wheels before `requirements.txt` to avoid pulling multi-GB CUDA packages.)*

---

### Step 2: Configure & Start the Backend Locally (`services/schema-ingestion`)

```bash
cd services/schema-ingestion

# Create and activate virtual environment
python -m venv venv

# Windows (PowerShell):
.\venv\Scripts\Activate.ps1
# macOS/Linux:
# source venv/bin/activate

# Install dependencies
pip install -r requirements.txt
pip install -r requirements-dev.txt

# Copy environment template and configure values
cp .env.example .env
```

Generate a Fernet encryption key and JWT secret for `.env`:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
python -c "import secrets; print(secrets.token_hex(64))"
```

Apply database migrations and optionally seed demo data:

```bash
python scripts/apply_migrations.py
python scripts/seed_demo.py
```

Run the API server and RQ background worker in **two terminals**:

**Terminal A — FastAPI Server:**
```bash
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```
API docs: `http://127.0.0.1:8000/docs`

**Terminal B — RQ Background Worker:**
```bash
python -m app.worker
```

---

### Step 3: Start the Frontend (`apps/web`)

In a third terminal:

```bash
cd apps/web
npm install
npm run dev
```

Open **`http://localhost:5173`** in your browser.

---

## Key Environment Variables & Feature Flags

See `services/schema-ingestion/.env.example` and `services/schema-ingestion/app/config.py` for the full list.

| Variable | Default (`config.py`) | Purpose |
| :--- | :--- | :--- |
| `METADATA_DB_URL` | `postgresql+psycopg://...` | Platform metadata PostgreSQL connection |
| `REDIS_URL` | `redis://localhost:6379/0` | Redis URL for RQ queue and caches (Docker host port: `6380`) |
| `LLM_PROVIDER` | `ollama` | `gemini`, `ollama`, `huggingface`, `mock`, or `none` |
| `CHROMA_MODE` | `cloud` | `local`, `cloud` (Chroma Cloud), or `ephemeral` |
| `RAG_PIPELINE_V2` | `false` | Enables Hybrid RAG v2 (dense + Postgres FTS + RRF + FlashRank) |
| `DOMAIN_USE_DOCLING` | `true` | Uses Docling for structured document parsing |
| `DOMAIN_DOCLING_OCR` | `false` | Enables OCR for scanned image-only PDFs |
| `ENABLE_DOCUMENT_ENTITY_EXTRACTION` | `true` | Enables Phase 1 spaCy entity extraction on document uploads |
| `ENABLE_ENTITY_LINKING` | `true` | Enables Phase 2 fuzzy linking from document entities to DB rows |
| `ENABLE_UNIFIED_GRAPH` | `true` | Enables Phase 2 Neo4j unified document-to-DB graph sync |
| `ENABLE_AGENTIC_RAG` | `true` | Registers `/agentic-rag/cross-domain-query` LangGraph workflow |
| `NEO4J_URI` | `bolt://...` | Neo4j Bolt URI for Code Intelligence and Unified Graph |
| `SECRET_BACKEND` | `env` | `env` (Fernet `ENCRYPTION_KEY`) or `vault` (HashiCorp Vault) |
| `OIDC_ENABLED` | `false` | Enables enterprise OIDC/SSO authentication |
| `DATABASE_ALLOW_LOOPBACK` | `false` | Allows loopback DB hosts (development only) |

---

## Testing

### Backend (`services/schema-ingestion`)
```bash
pytest
```

### Frontend (`apps/web`)
```bash
npm test
npm run build
npm run lint
```

---

## Repository Structure

```text
analytics-platform/
├── apps/web/                              # React 19 + TypeScript + Vite + ECharts frontend
│   └── src/
│       ├── app/                           # App entry & routing
│       ├── components/chat/               # SQL accordion, follow-ups, answer cards
│       ├── components/graph/              # ERD & relationship graph UI
│       ├── components/visualizations/     # ChartRenderer, InstantFilterTable
│       ├── contexts/                      # Auth & app state contexts
│       ├── pages/admin/                   # DataSources, SchemaExplorer, SemanticLayer, Benchmarks, Jobs, Users, Enterprises, ReliabilityDashboard
│       ├── pages/auth/                    # Login
│       ├── pages/business/                # ChatInterface, ChatHistoryPage, Dashboards, Domains, DomainDetail
│       └── services/                      # API client & auth refresh
└── services/schema-ingestion/             # FastAPI backend, ingestion & ML pipelines
    ├── app/
    │   ├── agents/                        # Phase 3 LangGraph Agentic RAG (workflow, query_parser, document_retriever, entity_linker, schema_reasoner, sql_generator, data_fusion)
    │   ├── api/                           # API routers & deps (auth, sources, jobs, metadata, semantic, semantic_review, deterministic_semantic, engine, dashboards, domains, chat_sql, code_repos, agentic_rag, users, tenants, api_keys, oidc, eval, schema, deps)
    │   ├── chat_sql/                      # ChatService, PromptBuilder, LLMProvider, SQLValidator, SQLExecutor, AnswerSynthesizer, ChatRecommender, SchemaProvider
    │   ├── code_intel/                    # Git client, AST parser, code chunker, Neo4j graph writer, Chroma vector writer, GraphRAG query engine
    │   ├── connectors/                    # Read-only DB engine factory, registry & SSRF network guard
    │   ├── context_layer/                 # Context assembly, governance, rules engine, semantic resolver, feedback loop
    │   ├── document_ingestion/            # Phase 1 spaCy EntityExtractor & Phase 2 RapidFuzz EntityLinker
    │   ├── embeddings/                    # SentenceTransformers provider, ChromaStore & feedback/embedding jobs
    │   ├── engine/                        # ResultInspector, ChartRecommender, planner/compiler/executor, dashboard & semantic caches
    │   ├── graph/                         # Neo4j UnifiedKnowledgeGraph & schema_sync
    │   ├── ingestion/                     # 5-stage schema introspection, profiling, PII masking, Excel ingestor & relationship detection
    │   ├── llm/                           # LLM provider registry utilities
    │   ├── rag/                           # Hybrid RAG v2 (chunkers, query_rewriter, sparse_store, hybrid RRF, FlashRank reranker, grounding)
    │   ├── security/                      # JWT/bcrypt auth, Fernet/Vault crypto, RLS & column security
    │   ├── semantic/                      # Semantic models, glossary, synonyms & graph validation
    │   ├── semantic_engine/               # Deterministic semantic generator
    │   ├── services/                      # Docling parser, domain term extractor, dashboard summary, dynamic schema service
    │   └── tasks/                         # RQ background chat tasks
    ├── migrations/                        # SQL schema migrations (001 through 023)
    ├── scripts/                           # Migration runners, seed demo, benchmarks, verification & rollback scripts
    └── tests/                             # engine, integration, semantic & unit test suites
```

---

## Production Security Best Practices

- **Read-Only Source Credentials**: Grant only `SELECT` privileges to connected database accounts; avoid high-privilege Snowflake roles (`ACCOUNTADMIN`/`SECURITYADMIN`) and enforce read-only custom roles.
- **Keep `.env` Private**: Never commit `.env`, API keys, JWT secrets, or Fernet encryption keys; use `SECRET_BACKEND=vault` with HashiCorp Vault in production.
- **Outbound Network Guards**: Keep `DATABASE_ALLOW_LOOPBACK=false` and configure `DATABASE_ALLOWED_PRIVATE_CIDRS` strictly in production deployments.
- **Least-Privilege RBAC**: Assign `USER` / `VIEWER` / `ANALYST` roles and per-source, per-table, and per-domain access lists rather than sharing `ADMIN` accounts.
- **Domain & Source Pairing**: Always pair a query with the Domain belonging to the same `source_id`, and run explicit schema migrations rather than relying solely on startup DDL checks.
