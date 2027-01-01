# DataPilot

**Governed, offline-capable AI Data Analyst & Insights Studio.**

DataPilot turns plain-English questions into verified, **read-only** queries, automated statistical insights, and interactive charts—across local files, SQL & NoSQL databases, cloud warehouses, and **MCP (Model Context Protocol)** servers. It ships with a multi-provider **LLM failover chain** (Gemini, Groq, NVIDIA NIM, OpenRouter, Mistral) and a **100% offline, zero-LLM** query & profiling engine.

---

## Key Features

- **Drop-In File Analytics:** Upload `.csv`, `.tsv`, multi-sheet `.xlsx` / `.xlsm`, `.json` / `.jsonl`, `.sql` dumps, and SQLite `.db` / `.sqlite` / `.sqlite3` files. Each upload is converted into an isolated, read-only SQLite database with automatic schema introspection.
- **SQL, NoSQL & Cloud Database Support:**
  - **NoSQL:** MongoDB (`mongodb://` & `mongodb+srv://` Atlas) with sampled schema discovery and read-only aggregation pipelines.
  - **Relational SQL:** SQL Server (T-SQL), MySQL, MariaDB, PostgreSQL, Oracle, CockroachDB, and SQLite.
  - **Analytical / Cloud:** DuckDB (native read-only), BigQuery, Snowflake, ClickHouse, Amazon Redshift, plus custom SQLAlchemy URLs (Trino, Presto, Spark, etc.).
- **MCP Server & Client Bridge:**
  - Connect external `stdio` or `HTTP/SSE` MCP servers to analyze massive datasets without loading raw tables locally.
  - Built-in read-only MCP bridge (`mcp_server/data_mcp.py`) exposing `list_data_sources`, `describe_source_schema`, `execute_read_only_sql`, and `get_table_insights`.
  - Governed semantic MCP server (`mcp_server/server.py`) exposing `semantic://metrics_glossary` and `query_semantic_metric`.
- **100% Offline Mode (No LLM Required):**
  - Deterministic NL-to-SQL and MongoDB pipeline compiler (`src/offline_analyst.py`) supporting schema metadata (`columns`, `tables`, distinct `data types`), even/odd columns & rows, missing/null checks, duplicates, distinct values, percentage shares, multi-metric & `HAVING` aggregations, date/year grouping, text patterns (`starts with`, `ends with`, `contains`), `IN (...)`, negations, value-comparison auto-grouping (e.g., `"how many males and females"`), and key-based multi-table joins.
  - TTL-cached categorical value sampling across SQL dialects (skipping PII/secret columns like `password`, `email`, `token`).
  - Local semantic matcher (`src/offline_semantic.py`) powered by `fastembed` (`BAAI/bge-small-en-v1.5` ONNX on CPU) for intent, column, and value matching with strict margin guards, plus an instant pure-NumPy TF-IDF + character 3-gram + synonym & `rapidfuzz` fallback.
  - Per-source user-approved domain aliases (`src/offline_aliases.py` + `GET/PUT /api/offline/aliases/{source_id}`), ambiguity clarifications (`kind: "clarification"`), calibrated confidence scoring, **`Parsed as:`** interpretation receipts, and honest refusal (`kind: "unsupported"`) instead of guessing.
  - Push-down **Auto Insights** computing row counts, numeric stats (`MIN`/`AVG`/`MAX`/`SUM`), and top-K breakdowns inside the database engine.
- **Multi-Provider LLM Failover:** Configure keys for **Gemini**, **Groq**, **NVIDIA NIM**, **OpenRouter**, and **Mistral**. On `429` rate limits, `402` exhausted credits, auth errors, timeouts, or `5xx` outages, providers enter temporary cooldown and requests fail over automatically in `LLM_PROVIDER_ORDER`—falling back to the offline engine when all LLM providers are exhausted in `Auto` mode.
- **Read-Only Safety & Semantic Execution Gateway:**
  - `sqlglot` AST checks enforce single `SELECT` statements, table/column allowlists, and explicit row caps (`LIMIT`, `TOP`, `FETCH FIRST <= 500`), blocking DML/DDL even inside CTEs.
  - MongoDB read-only checks block `$out` and `$merge` write stages and enforce `$limit`.
  - BigQuery dry-run cost ceiling (`MAX_BYTES_BILLED`, default `1 GB`).
  - Certified metric layer (`semantic_model.yaml`) with compile-time AST row-level security (`AMER` / `EMEA` / `APAC`), SQLite WAL semantic caching, synthetic note RAG (`data/synthetic_notes.jsonl`), and `AuditEnvelope` proof receipts.
- **Interactive React Frontend (`frontend/`):**
  - Editorial ledger aesthetic with `Ctrl+K` / `⌘K` Command Palette (`cmdk`), `@tanstack/react-table` data grid (search, sort, pagination, Record Inspector modal, CSV & Markdown export), Recharts visualizations (Bar, Ranking, Trend), `framer-motion` transitions, `sonner` toasts, and an in-app **Project Guide**.
- **Encrypted Connection Registry & Opt-In Source Policies:**
  - Fernet encryption for saved database credentials (`DATAPILOT_REGISTRY_KEY`) and file-locked atomic registry updates.
  - Optional per-source LLM allowlist (`DATAPILOT_SOURCE_PROVIDERS`) — unlisted sources use `LLM_PROVIDER_ORDER` by default; map a source to `[]` to enforce strict offline-only mode.

---

## Architecture Overview

```text
User Question / Direct Query / Auto Insights
                 │
                 ▼
   ┌────────────────────────────────┐
   │  Data Source & Schema Layer    │  Local Files (SQLite) · MongoDB · SQL DBs
   │  (Metadata Only — Push-Down)   │  BigQuery · DuckDB · MCP Servers
   └───────────────┬────────────────┘
                   ▼
   ┌────────────────────────────────┐
   │  Planner / Translator          │  Auto: Gemini → Groq → NVIDIA → OpenRouter → Mistral
   │  (LLM Failover or Offline)     │  Offline: Rule Engine + Value Linking + fastembed/TF-IDF
   └───────────────┬────────────────┘
                   ▼
   ┌────────────────────────────────┐
   │  Read-Only Guardrails          │  sqlglot AST SELECT-only · Table/Col Allowlist
   │  & Cost / Policy Enforcement   │  Row Cap (≤ 500) · Mongo no $out/$merge · BQ 1 GB cap
   └───────────────┬────────────────┘
                   ▼
   ┌────────────────────────────────┐
   │  Engine Execution & Synthesis  │  Read-only URI / Transaction / MCP Tool Call
   │  + Audit Envelope Receipt      │  Summary · Charts · Sortable Grid · Confidence Score
   └────────────────────────────────┘
```

---

## Project Structure

```text
DataPilot/
├── frontend/                   # React + Vite (.jsx) UI (Tailwind, Framer Motion, TanStack Table, cmdk)
│   ├── index.html
│   ├── package.json
│   ├── vite.config.js
│   └── src/
│       ├── App.jsx
│       ├── api/client.js       # Typed API client
│       ├── components/         # LayoutShell, CommandPalette, ResultVisualizer, SqlWell, etc.
│       └── workspaces/         # AskInsightsView, DataSourcesView, SettingsView, GuideView
├── src/                        # FastAPI backend & query engines
│   ├── api.py                  # Core FastAPI app (/health, /ask, SPA static serving)
│   ├── api_frontend.py         # /api/* routes (uploads, DBs, MCP, insights, offline/LLM ask)
│   ├── access.py               # Workspace bearer-token authentication & principal scoping
│   ├── config.py               # Pydantic settings (.env loader)
│   ├── db_connectors.py        # MongoDB, DuckDB, SQL Server, MySQL, Postgres, Oracle, etc.
│   ├── local_datasets.py       # CSV/TSV/XLSX/JSON/SQL/SQLite ingestion & read-only guardrails
│   ├── llm_fallback.py         # Multi-provider LLM failover & cooldown manager
│   ├── mcp_client_manager.py   # External stdio/HTTP/SSE MCP client manager
│   ├── offline_aliases.py      # Validated per-source domain alias dictionary (zero LLM)
│   ├── offline_analyst.py      # Deterministic NL-to-SQL, MongoDB pipelines & push-down insights
│   ├── offline_semantic.py     # fastembed ONNX + NumPy TF-IDF + rapidfuzz matcher
│   ├── registry.py             # File-locked atomic JSON registry writes
│   ├── source_analysis.py      # Shared query planning, execution & summaries
│   ├── graph.py                # Legacy guardrailed LangGraph agent
│   ├── graph_semantic.py       # Semantic Execution Gateway LangGraph agent
│   ├── guardrails.py           # BigQuery sqlglot AST safety checks
│   ├── cost_guard.py           # BigQuery dry-run byte ceiling
│   ├── router.py               # Rule-based structured/unstructured/stack router
│   ├── stacking.py             # Hybrid notes RAG + compiled SQL orchestrator
│   ├── synthesis.py            # Citation-locked template synthesis
│   ├── tracing.py              # Optional OpenTelemetry → Langfuse export
│   ├── cache/                  # SQLite WAL semantic cache & intent hashing
│   ├── compiler/               # Deterministic intent compiler & AST row-level security
│   └── semantic/               # semantic_model.yaml loader & intent schema
├── mcp_server/
│   ├── server.py               # Governed semantic MCP server (query_semantic_metric)
│   └── data_mcp.py             # Read-only MCP bridge over uploaded datasets & DBs
├── data/
│   └── synthetic_notes.jsonl   # Committed synthetic support-notes corpus (180 notes)
├── docs/                       # Architecture diagrams & gateway documentation
├── evals/                      # Golden sets & runners (including offline_cases.json)
├── tests/                      # Unit & integration test suite
├── tools/                      # Note generation, ingestion & retrieval helpers
├── semantic_model.yaml         # Certified BigQuery metrics, dimensions, joins & policies
├── requirements.txt            # Python runtime dependencies
├── requirements-dev.txt        # Dev/test/eval dependencies
├── .env.example                # Environment variable template (no secrets)
├── Procfile                    # Production server start command
└── railway.json                # Railway deployment config
```

---

## Setup & Installation

### Prerequisites
- **Python 3.11+**
- **Node.js 18+** and **npm**
- *(Optional)* ODBC Driver 17 or 18 for SQL Server (only if connecting to MSSQL)
- *(Optional)* Google Cloud service-account JSON & API keys (not required for Offline Mode)

### 1. Clone the repository
```bash
git clone https://github.com/rishieeee/DataPilot.git
cd DataPilot
```

### 2. Create a Python virtual environment & install dependencies
```bash
# Windows (PowerShell)
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pip install -r requirements-dev.txt

# macOS / Linux
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pip install -r requirements-dev.txt
```

### 3. Configure environment variables
Copy `.env.example` to `.env` and fill in only the values you need:
```bash
# Windows (PowerShell)
Copy-Item .env.example .env

# macOS / Linux
cp .env.example .env
```

Generate a Fernet key if you plan to save external database connections (MySQL, PostgreSQL, SQL Server, MongoDB, etc.):
```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Key settings in `.env`:
| Variable | Purpose |
|---|---|
| `DATAPILOT_REGISTRY_KEY` | **Required to save external DB credentials.** Fernet key encrypting passwords on disk. |
| `DATAPILOT_SOURCE_PROVIDERS` | Optional opt-in JSON map restricting LLM providers per source ID (e.g. `{"db_123": []}` for offline-only). |
| `DATAPILOT_MCP_URLS` | Approved HTTP/S MCP endpoints (JSON array). |
| `LLM_PROVIDER_ORDER` | Priority order, e.g. `gemini,groq,nvidia,openrouter,mistral`. |
| `GOOGLE_API_KEY` / `LLM_MODEL` | Gemini API key & model (`gemini-3.1-flash-lite`). |
| `GROQ_API_KEY` / `GROQ_MODEL` | Groq API key & model (`llama-3.3-70b-versatile`). |
| `NVIDIA_API_KEY` / `NVIDIA_MODEL` | NVIDIA NIM API key & model (`meta/llama-3.3-70b-instruct`). |
| `OPENROUTER_API_KEY` / `OPENROUTER_MODEL` | OpenRouter API key & model (`openrouter/auto`). |
| `MISTRAL_API_KEY` / `MISTRAL_MODEL` | Mistral API key & model (`mistral-small-latest`). |
| `GOOGLE_CLOUD_PROJECT` / `GOOGLE_APPLICATION_CREDENTIALS` | Optional BigQuery project & path to service-account JSON. |
| `MAX_BYTES_BILLED` / `MAX_ROWS` / `MAX_RETRIES` | Guardrail caps (defaults: `1000000000` bytes, `500` rows, `2` retries). |

> **Never commit `.env`, `secrets/`, `data/user_datasets/`, `data/db_connections.json`, or `data/mcp_connections.json`.** All of these are excluded in `.gitignore`.

### 4. Build the React frontend
```bash
cd frontend
npm install
npm run build
cd ..
```

---

## Running the Project

### Single-Command Launch (FastAPI + Built React UI)
```powershell
# Windows (PowerShell)
.\.venv\Scripts\python.exe -m uvicorn src.api:app --host 127.0.0.1 --port 8000

# macOS / Linux
.venv/bin/python -m uvicorn src.api:app --host 127.0.0.1 --port 8000
```
Open:
- **App UI:** `http://127.0.0.1:8000`
- **API Docs (Swagger):** `http://127.0.0.1:8000/docs`

### Hot-Reload Frontend Dev Mode
Run in two terminals:
```powershell
# Terminal 1 — Backend
.\.venv\Scripts\python.exe -m uvicorn src.api:app --host 127.0.0.1 --port 8000 --reload

# Terminal 2 — Frontend
cd frontend
npm run dev
```
Open `http://localhost:5173`.

### Optional: Cache Local ONNX Embeddings (for Offline Semantic Matching)
DataPilot runs immediately offline with its built-in pure-NumPy TF-IDF + synonym + `rapidfuzz` matcher. To optionally download and cache the `BAAI/bge-small-en-v1.5` ONNX model once (~67 MB) under `data/local_models/`:
```powershell
.\.venv\Scripts\python.exe -c "from src.offline_semantic import match_intent_semantic; print(match_intent_semantic('which item costs the most?', allow_download=True))"
```

### Optional: Run MCP Servers Standalone
```bash
# Built-in read-only bridge over uploaded datasets & connected DBs
python -m mcp_server.data_mcp

# Governed BigQuery semantic metric server
python -m mcp_server.server
```

---

## Testing & Evaluations

```powershell
# Full unit & integration test suite
.\.venv\Scripts\python.exe -m pytest -q

# Deterministic offline NL-to-SQL benchmark (25 cases, zero LLM calls)
.\.venv\Scripts\python.exe -m evals.run_offline_evals

# Expanded multi-schema execution-accuracy suite (116 cases: SQL, MySQL, MongoDB, refusals, clarifications)
.\.venv\Scripts\python.exe -m evals.run_offline_suite
```

---

## Security Notes

- Credentials, API keys, service-account JSONs, uploaded user datasets, local SQLite caches, and saved DB/MCP connection files are all listed in `.gitignore`.
- All query paths enforce read-only AST/pipeline validation (`SELECT`-only for SQL, no `$out`/`$merge` for MongoDB, explicit row caps).
- BigQuery queries additionally run a dry-run byte-scan check before executing.

---

## License

See repository settings or add your preferred license file.
