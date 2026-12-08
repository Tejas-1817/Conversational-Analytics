# Conversational Analytics Platform & Code Intelligence

An enterprise-grade, multi-tenant **AI Conversational Analytics & Code Intelligence Platform** that transforms natural-language business questions into validated read-only SQL queries, interactive visualizations, live dashboards, domain-document insights, and deep Git repository architecture analysis.

Built with a **hybrid local-first & cloud-ready** architecture featuring **Hybrid RAG v2** (ChromaDB + PostgreSQL Full-Text Search + FlashRank), **Docling** document ingestion, **Neo4j GraphRAG** for Code Intelligence, and multi-provider LLM support (**Gemini**, **Ollama**, and **HuggingFace**).

---

## Key Features

### 1. Conversational Analytics & Multi-Turn Text-to-SQL (`app/chat_sql/`)
- **Context-Aware Multi-Turn Conversations**: Persists user questions, assistant responses, `generated_sql`, and structured `result_data` per conversation (`conversations` and `conversation_messages` tables). Supports `[Turn N]` and `[LATEST NON-EMPTY RESULT]` anchoring so follow-up questions (e.g., *"From these, show only..."*, *"Sort them by..."*, *"From the original top 10..."*) preserve prior entity subsets and CTE filters across SQL generation, `review_sql`, `refine_sql`, `plan_multi_queries`, and `AnswerSynthesizer`.
- **Intent Classification & Multi-Query Planning**: Classifies questions into `data`, `strategy`, `hybrid`, or `schema_analytics_overview`, decomposing complex strategic questions into multiple focused SQL sub-queries (`plan_multi_queries`).
- **Offline AST Validation & Self-Correction Loop**: Validates generated SQL with `sqlglot` against the connected dialect and authorized table catalog (`SQLValidator`), runs semantic SQL review (`review_sql`), preflights queries, and performs bounded correction retries (`refine_sql`).
- **Domain Document Fallback**: When a question is `UNANSWERABLE` from database tables alone, falls back to retrieved Domain Knowledge Base documents to synthesize grounded answers with document citations.
- **Multi-Tenant Redis Cache**: Caches standalone non-empty root query results per `(tenant_id, source_id, domain_id, question)` while bypassing cache for follow-up turns.
- **Copilot Chat UI**: Features streaming SSE responses, collapsible **Show Generated SQL Query** and **View Raw Data Grid** accordions, suggested follow-ups, feedback thumbs up/down, and a unified source switcher across databases, Excel workbooks, domains, and Git repositories.

---

### 2. Hybrid RAG v2 & Domain Knowledge Base (`app/rag/`, `app/api/domains_router.py`)
- **Hybrid Retrieval Pipeline (`rag_pipeline_v2`)**: Combines LLM query rewriting (`query_rewriter.py`), dense vector retrieval in ChromaDB (`v2` collections), PostgreSQL full-text sparse search (`rag_chunks` table, `018_rag_chunks.sql`), Reciprocal Rank Fusion (`hybrid.py`), and FlashRank cross-encoder reranking (`ms-marco-MiniLM-L-12-v2`).
- **Docling Document Parsing (`app/services/domain_parser.py`)**: Ingests PDF, DOCX, XLSX, CSV, Markdown, HTML, PPTX, and TXT files into Domains, extracting structured sections, parent-child chunks, and LLM-extracted business glossary terms (`DomainTerm`).
- **On-Device & Cloud Vector Storage (`app/embeddings/`)**: Supports local SentenceTransformers (`all-MiniLM-L6-v2`) embeddings with ChromaDB in `local`, `cloud` (Chroma Cloud), or `ephemeral` mode, plus approved feedback learning loops.

---

### 3. Enterprise Visualization Pipeline & Live Dashboards (`app/engine/`, `ChartRenderer.tsx`)
- **Result Inspection & Deterministic Recommendation (`ResultInspector` + `ChartRecommender`)**: Profiles columns into `NUMERIC`, `PERCENTAGE`, `TIME_SERIES`, and `CATEGORICAL` using token-boundary rules and strict numeric value verification so non-numeric/text results safely render as interactive tables (`InstantFilterTable`) rather than blank charts.
- **Supported Visuals (ECharts + React)**:
  - **KPI Card**, **Multi-KPI Cards**, **Entity Detail Card**
  - **Bar Chart**, **Horizontal Leaderboard**, **Line Chart**, **Area Chart**, **Pie / Donut Chart**
  - **Dual-Axis Combo Chart** (`schema_version: 1`), **Scatter**, **Pareto (80/20)**, **Funnel**, **Heatmap**, **Treemap**, **Gantt**, and **Geo Map**
  - **Interactive Data Grid (`InstantFilterTable`)** with per-column value checklists, search, sorting, column hiding, `(Blank)` filtering, 10,000-row cap alerts, PNG image download, and CSV export
- **Live Dashboards & Tabs (`app/api/dashboards.py`)**:
  - Multi-answer bulk save from chat (`POST /dashboards/bulk-save`), drag-and-drop grid layouts (`react-grid-layout`), named multi-tab dashboards (`?tab=<id>`), narrative Markdown text widgets, and collapsible overview summaries.
  - Permission-fingerprinted live query cache (`dashcache:{tenant}:{user}:{perm_hash}:{insight}:{sql_hash}`) with one-click refresh, read-only execution (`POST /dashboards/insights/{id}/run`), `private` / `published` scoping, and locked widget placeholders when table RBAC denies access.

---

### 4. Multi-Source Connectors & Semantic Layer (`app/connectors/`, `app/ingestion/`, `app/semantic/`)
- **Supported Data Sources (`app/connectors/registry.py`)**:
  - **PostgreSQL** (`postgres`)
  - **MySQL** (`mysql`)
  - **Microsoft SQL Server / T-SQL** (`mssql`)
  - **Amazon Redshift** (`redshift`)
  - **Excel Workbooks** (`.xlsx`, materialized into read-only SQLite `?mode=ro`)
- **Automated 5-Stage Ingestion**: Catalog introspection -> PII-masked sampled profiling -> FK/naming/value-overlap/LLM relationship detection -> column role classification -> copy-on-write versioned semantic layer generation (`metrics`, `dimensions`, `synonyms`, `business_glossary`).

---

### 5. GraphRAG Code Intelligence (`app/code_intel/`)
- **Git Repository Ingestion**: Clones public or private Git repositories and tracks branch updates via background RQ workers.
- **Multi-Language AST Parsing & Neo4j Knowledge Graph**: Parses Python, TypeScript, JavaScript, Go, Rust, and Java into `Repository`, `File`, `Class`, `Function`, and `Import` nodes connected by `DEFINES`, `DEFINES_METHOD`, `CALLS`, `INHERITS`, and `IMPORTS` relationships.
- **Hybrid Code Retrieval UI**: Combines Neo4j Cypher graph traversal with ChromaDB AST-chunk vectors, displaying retrieved code snippets, graph architecture relationships, and referenced symbols.

---

### 6. Enterprise Security, RBAC & Multi-Tenancy (`app/api/deps.py`, `app/main.py`)
- **Strict Read-Only Connections**: External database registration rejects credentials with write/DDL privileges and enforces read-only sessions + statement timeouts (`statement_timeout_ms`).
- **Outbound Network Policy (`app/connectors/network_policy.py`)**: Guards customer DB connections against SSRF/loopback access (`DATABASE_ALLOW_LOOPBACK`, `DATABASE_ALLOWED_PRIVATE_CIDRS`).
- **AST SQL Safety**: `sqlglot` rejects non-`SELECT`/`WITH` statements, mutations (`INSERT`, `UPDATE`, `DELETE`, `DROP`, `ALTER`, `CREATE`, `TRUNCATE`), and unauthorized tables.
- **Auth & Access Control**: JWT access + refresh tokens, optional OIDC/SSO (`OIDC_ENABLED`), scoped API keys, RBAC roles (`ADMIN`, `ANALYST`, `USER`, `VIEWER`), granular per-source/per-table/per-domain ACLs, and tenant isolation across Postgres, ChromaDB, Redis, and Neo4j.
- **Credential Encryption & Hardening**: Fernet symmetric encryption or HashiCorp Vault (`SECRET_BACKEND=vault`), OWASP security headers middleware, CORS allowlists, request size limits, and `slowapi` rate limiting.

---

## Architecture & Tech Stack

| Component | Technologies |
| :--- | :--- |
| **Frontend UI** | React 19, TypeScript, Vite 8, ECharts (`echarts`, `echarts-for-react`), `react-grid-layout`, React Router 7, Lucide Icons, `react-markdown` + `remark-gfm`, Vitest + Testing Library, Oxlint |
| **Backend API** | Python 3.10+ / 3.13, FastAPI, SQLAlchemy 2.0 ORM, Pydantic v2, Structlog, `sqlglot`, Pandas, OpenPyXL |
| **Document & RAG Pipeline** | Docling, SentenceTransformers (`all-MiniLM-L6-v2`), FlashRank (`ms-marco-MiniLM-L-12-v2`), ChromaDB (local / Chroma Cloud), PostgreSQL FTS (`rag_chunks`) |
| **Graph Database** | Neo4j (Cypher AST code knowledge graph for Code Intelligence) |
| **LLM Providers** | Gemini, Ollama (local models), HuggingFace, Mock |
| **Task Queue & Cache** | Redis + RQ (`app.worker`) for background ingestion, plus Redis query/dashboard caches |
| **Metadata DB** | PostgreSQL 16 (`migrations/001_init.sql` through `020_dashboards_phase2_tabs_and_widgets.sql`) |

---

## Quickstart & Local Deployment

### Prerequisites
- **Node.js** 18+
- **Python** 3.10+ (tested on 3.13)
- **Docker** (or local PostgreSQL 16 & Redis 7)
- *(Optional)* **Neo4j** if using Code Intelligence Git repository GraphRAG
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

---

### Step 2: Configure & Start the Backend (`services/schema-ingestion`)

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

# Copy environment template and configure METADATA_DB_URL, JWT_SECRET, ENCRYPTION_KEY, LLM_PROVIDER, etc.
cp .env.example .env
```

Generate a Fernet encryption key and JWT secret for `.env`:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
python -c "import secrets; print(secrets.token_hex(64))"
```

Apply database migrations / seed demo data if starting with a fresh database:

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
├── apps/web/                         # React 19 + TypeScript + Vite + ECharts frontend
│   └── src/
│       ├── components/visualizations/ # ChartRenderer, InstantFilterTable
│       ├── components/chat/          # SQL accordion, follow-ups, answer cards
│       ├── components/graph/         # ERD & relationship graph UI
│       ├── pages/business/           # ChatInterface, Dashboards, Domains, Data Sources
│       └── services/api.ts           # Auth refresh & API client
└── services/schema-ingestion/        # FastAPI backend & ingestion service
    ├── app/
    │   ├── api/                      # Auth, chat_sql, domains, dashboards, semantic, sources, code_repos
    │   ├── chat_sql/                 # ChatService, PromptBuilder, LLMProvider, SQLValidator, AnswerSynthesizer
    │   ├── code_intel/               # AST parser, Neo4j graph writer & GraphRAG query engine
    │   ├── connectors/               # Read-only Postgres, MySQL, MSSQL, Redshift connectors & network guard
    │   ├── context_layer/            # Context assembly & semantic resolution
    │   ├── embeddings/               # SentenceTransformers & ChromaDB local/cloud stores
    │   ├── engine/                   # ResultInspector, ChartRecommender, planner/compiler/executor
    │   ├── ingestion/                # 5-stage schema introspection, profiling & relationship pipeline
    │   ├── rag/                      # Hybrid RAG v2 (query_rewriter, sparse_store, hybrid RRF, FlashRank reranker)
    │   ├── semantic/                 # Semantic models, glossary, synonyms & graph validation
    │   └── services/                 # Docling document parser & domain term extractor
    ├── migrations/                   # SQL schema migrations (001 through 020)
    ├── scripts/                      # Seed scripts, migration helpers & evaluation suites
    └── tests/                        # Unit & integration test suites
```

---

## Production Security Best Practices

- **Read-Only Source Credentials**: Grant only `SELECT` privileges to connected database accounts; registration enforces read-only checks.
- **Keep `.env` Private**: Never commit `.env`, API keys, JWT secrets, or Fernet encryption keys; use `SECRET_BACKEND=vault` with HashiCorp Vault in production.
- **Outbound Network Guards**: Keep `DATABASE_ALLOW_LOOPBACK=false` and set `DATABASE_ALLOWED_PRIVATE_CIDRS` strictly in production deployments.
- **Least-Privilege RBAC**: Assign `VIEWER` or `ANALYST` roles and per-table/per-domain access lists rather than sharing `ADMIN` accounts.
