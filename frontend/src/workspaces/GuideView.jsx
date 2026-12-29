import React, { useState } from "react";
import { motion } from "framer-motion";
import {
  ArrowRight,
  ChevronDown,
  ChevronUp,
  Database,
  FileSpreadsheet,
  Layers,
  Plug,
  ShieldCheck,
  Sparkles,
  WifiOff,
  BarChart3,
  Keyboard,
  HelpCircle,
  CheckCircle2,
  BookOpen,
} from "lucide-react";

const ARCHITECTURE_STAGES = [
  {
    step: "01",
    title: "Connect & Introspect",
    desc: "DataPilot reads table names, columns, and types lazily from your file, SQL database, MongoDB collections, or MCP server—without loading massive tables into RAM.",
    accent: "border-ink bg-sheet",
    badge: "Schema Only",
  },
  {
    step: "02",
    title: "Translate Intent",
    desc: "In Auto mode, the LLM failover chain (Gemini → Groq → NVIDIA NIM → OpenRouter → Mistral) drafts the query. In Offline mode—or if every LLM is exhausted—the local rule engine takes over.",
    accent: "border-cobalt/40 bg-cobaltWash/40",
    badge: "LLM / Offline",
  },
  {
    step: "03",
    title: "AST & Pipeline Guardrails",
    desc: "Before anything executes, sqlglot inspects the syntax tree: single SELECT statement only, allowlisted tables/columns, explicit row cap (≤ 500), and zero writes ($out/$merge blocked for MongoDB).",
    accent: "border-emeraldSig/40 bg-emeraldWash/50",
    badge: "Read-Only Gate",
  },
  {
    step: "04",
    title: "Push-Down Execution",
    desc: "The query runs directly inside the target engine (SQLite read-only URI, SQL Server, MySQL, Postgres, DuckDB, MongoDB, BigQuery, or MCP tool) so large datasets stay fast.",
    accent: "border-ochre/40 bg-ochreWash/45",
    badge: "Engine Push-Down",
  },
  {
    step: "05",
    title: "Explain & Visualize",
    desc: "Results appear with a plain-English summary, sortable & searchable data grid, record inspector modal, Bar / Ranking / Line charts, and CSV / Markdown exports.",
    accent: "border-ruleStrong bg-paper",
    badge: "Insights + Audit",
  },
];

const CAPABILITIES = [
  {
    Icon: FileSpreadsheet,
    title: "Drop-In File Analytics",
    body: "Upload CSV, TSV, multi-sheet Excel (.xlsx/.xlsm), JSON/JSONL, .sql dumps, or SQLite .db/.sqlite files. Each file becomes an isolated, read-only SQLite workspace automatically.",
  },
  {
    Icon: Database,
    title: "SQL, NoSQL & OLAP Warehouses",
    body: "Connect directly to MongoDB, SQL Server (TSQL), MySQL, MariaDB, PostgreSQL, Oracle, DuckDB, Snowflake, ClickHouse, Amazon Redshift, CockroachDB, BigQuery, or any custom SQLAlchemy URL.",
  },
  {
    Icon: Plug,
    title: "MCP Server Bridge",
    body: "Connect approved HTTP/SSE MCP servers to query massive enterprise databases safely, or enable the built-in DataPilot MCP bridge to expose your loaded sources to external AI tools.",
  },
  {
    Icon: WifiOff,
    title: "True Offline & Zero-LLM Mode",
    body: "Run the entire app with no internet or API keys. The deterministic NL-to-SQL parser, MongoDB aggregation generator, and SQL push-down Auto Insights profiler require zero LLM calls.",
  },
  {
    Icon: Layers,
    title: "Multi-Provider LLM Failover",
    body: "Configure keys from Gemini, Groq, NVIDIA NIM, OpenRouter, and Mistral in .env. When one provider hits 429 rate limits, 402 credit exhaustion, or outages, requests cool it down and fail over automatically.",
  },
  {
    Icon: ShieldCheck,
    title: "Verified Read-Only Safety",
    body: "No destructive query can slip through. Prompts are never trusted as a security boundary—every SQL query is parsed with sqlglot and every MongoDB pipeline is inspected for write stages ($out, $merge).",
  },
];

const WALKTHROUGH_STEPS = [
  {
    id: "upload",
    label: "1. Upload Files",
    title: "Analyze local spreadsheets & database dumps",
    targetTab: "sources",
    cta: "Open Data, DBs & MCP",
    steps: [
      "Open Data, DBs & MCP from the left sidebar and stay on the Files tab.",
      "Drag & drop a .csv, .tsv, .xlsx (all sheets become separate tables), .json/.jsonl, .sql dump, or .db/.sqlite file (up to 50 MB).",
      "Optionally enter a clean label before dropping the file so it is easy to spot in the source picker.",
      "Click any table chip on the dataset card to preview its first rows, or click Ask Questions to jump straight into Ask & Insights.",
    ],
    tip: "Excel workbooks with multiple sheets automatically create one queryable table per sheet, with sanitized column names.",
  },
  {
    id: "databases",
    label: "2. Connect Databases",
    title: "Query MongoDB, SQL Server, MySQL, Postgres & more",
    targetTab: "sources",
    cta: "Connect a Database",
    steps: [
      "In Data, DBs & MCP, switch to the Databases tab and click an engine tile (MongoDB, SQL Server, MySQL, MariaDB, PostgreSQL, Oracle, DuckDB, Snowflake, ClickHouse, Redshift, SQLite, or Custom URL).",
      "Fill in host, port (auto-filled per engine), database name, and credentials—or paste a full URI/SQLAlchemy URL (e.g., mongodb+srv://user:pass@cluster.mongodb.net/mydb).",
      "Click Test first to verify connectivity and inspect how many tables or collections were discovered.",
      "Click Connect & Introspect to save the source (passwords are excluded from API responses and local JSON configs are gitignored).",
    ],
    tip: "For SQL Server, ensure the matching ODBC Driver (e.g., ODBC Driver 17 or 18 for SQL Server) is installed on your machine.",
  },
  {
    id: "mcp",
    label: "3. Connect MCP Servers",
    title: "Bridge massive datasets through Model Context Protocol",
    targetTab: "sources",
    cta: "Configure MCP Servers",
    steps: [
      "In Data, DBs & MCP, switch to the MCP Servers tab.",
      "Click + Built-in DB Bridge to instantly expose your uploaded datasets and connected SQL/MongoDB databases over MCP—or register an approved HTTP / SSE MCP server.",
      "Pick the target Database Dialect (MongoDB, TSQL, MySQL, Postgres, Oracle, DuckDB, Snowflake, ClickHouse, BigQuery, Redshift, Trino, Spark, SQLite) and query argument name (e.g., sql or query).",
      "Click any discovered tool pill to test-invoke it with JSON arguments, or click Ask via MCP to run natural-language queries through the server.",
    ],
    tip: "Because MCP tools execute inside the database host, DataPilot can analyze multi-million or billion-row datasets without pulling raw tables locally.",
  },
  {
    id: "ask",
    label: "4. Ask & Auto Insights",
    title: "Ask questions, inspect SQL, and explore charts",
    targetTab: "ask",
    cta: "Go to Ask & Insights",
    steps: [
      "In Ask & Insights, choose your active source from the Source dropdown (or press Ctrl+K anywhere to switch quickly).",
      "Click Auto Insights (No LLM) to run lightweight push-down aggregations (row count, min/avg/max/sum, and top-K category charts) directly inside your database.",
      "Type a plain-English question (or click any Try suggestion pill, or click Columns to insert exact field names into your prompt).",
      "Toggle Table vs Chart (Bar, Horizontal Ranking, or Trend Line), click any table row to open the Record Inspector, copy as Markdown, or export CSV. Click Inspect Query to view the exact read-only SQL or MongoDB pipeline that ran.",
    ],
    tip: "Need full manual control? Click Write SQL Directly (or Write Mongo Query for MongoDB) to execute custom read-only queries protected by the same AST guardrails.",
  },
  {
    id: "offline",
    label: "5. Offline & LLM Failover",
    title: "Stay productive with or without API keys",
    targetTab: "settings",
    cta: "Open Safety & Setup",
    steps: [
      "Open .env in the project root and add whichever keys you have: GOOGLE_API_KEY, GROQ_API_KEY, NVIDIA_API_KEY, OPENROUTER_API_KEY, and/or MISTRAL_API_KEY.",
      "Adjust LLM_PROVIDER_ORDER (default: gemini,groq,nvidia,openrouter,mistral) to set your preferred priority.",
      "Restart uvicorn and open Safety & Setup to confirm each provider shows ready (or cooldown after a rate limit/quota error).",
      "To disable all external LLM API calls entirely, toggle Offline Only (No LLM) in either the top right of Ask & Insights or Safety & Setup.",
    ],
    tip: "In Auto mode, if every configured LLM provider is exhausted or unreachable, DataPilot automatically falls back to its local rule-based NL-to-SQL engine instead of crashing.",
  },
];

const SUPPORTED_MATRIX = [
  { group: "Local Files", items: "CSV, TSV, XLSX / XLSM (multi-sheet), JSON, JSONL, .sql dumps, .db, .sqlite, .sqlite3", mode: "Read-Only SQLite Engine" },
  { group: "NoSQL", items: "MongoDB (mongodb:// & mongodb+srv:// Atlas)", mode: "Sampled Schema + Read-Only Aggregation Pipelines" },
  { group: "Relational SQL", items: "SQL Server (TSQL), MySQL, MariaDB, PostgreSQL, Oracle, CockroachDB, SQLite", mode: "SQLAlchemy + Dialect-Aware AST Guardrails" },
  { group: "Analytical / Cloud", items: "DuckDB (native read-only), BigQuery, Snowflake, ClickHouse, Amazon Redshift", mode: "Push-Down Queries + Row/Byte Ceilings" },
  { group: "Custom & MCP", items: "Any SQLAlchemy URL (Trino, Presto, Spark, etc.) & an approved HTTP/SSE MCP Server", mode: "Tool Discovery + Read-Only Boundary" },
];

const SHORTCUTS = [
  { keys: "Ctrl + K / ⌘K", action: "Open Command Palette to jump tabs, switch sources, or toggle offline mode" },
  { keys: "Enter", action: "Run the current question in Ask & Insights (Shift+Enter for newline)" },
  { keys: "Click Table Row", action: "Open the Record Inspector modal (great for wide SQL rows & MongoDB JSON)" },
  { keys: "Click Column Pill", action: "Insert exact column/field name straight into your question or query editor" },
  { keys: "ESC", action: "Close Command Palette or Record Inspector modal" },
];

const FAQS = [
  {
    q: "Can DataPilot modify or delete data in my database?",
    a: "No. Every SQL query is parsed into an AST via sqlglot and rejected unless it is a single SELECT statement referencing allowlisted tables with an explicit row cap (LIMIT, TOP, or FETCH FIRST <= 500). SQLite and DuckDB are opened in read-only mode, PostgreSQL/Redshift use read-only transactions, and MongoDB rejects $out and $merge write stages.",
  },
  {
    q: "What happens if my Gemini API key runs out of quota?",
    a: "DataPilot places Gemini on a short cooldown (60s for 429 rate limits, 300s for 401/402/403 billing or auth errors) and automatically retries the same request against the next configured provider in LLM_PROVIDER_ORDER (Groq → NVIDIA NIM → OpenRouter → Mistral). If all providers fail in Auto mode, it falls back cleanly to the offline NL-to-SQL engine.",
  },
  {
    q: "Does DataPilot work with massive multi-million row databases?",
    a: "Yes. DataPilot never loads entire tables or collections into memory. It introspects only metadata (and samples 25 docs for MongoDB), pushes aggregations directly into the database or MCP server, and strictly caps returned rows (default 500) and BigQuery scan bytes (default 1.0 GB).",
  },
  {
    q: "What kinds of questions work best in Offline Only (No LLM) mode?",
    a: "Structured analytics questions work great offline: 'total sales by region', 'top 5 products by revenue', 'average price by category', 'count of orders by status', 'show first 10 rows from customers', and simple filters like 'revenue by region where status = Returned'. For complex multi-table joins or free-form questions, switch to Auto mode.",
  },
  {
    q: "Where are my uploaded files and database connections stored?",
    a: "Uploaded files are converted into local SQLite files under data/user_datasets/. Saved DB and MCP configs live in data/db_connections.json and data/mcp_connections.json—all three paths are gitignored. Passwords and raw connection URLs are masked in API responses.",
  },
];

export default function GuideView({ onNavigate }) {
  const [activeStepId, setActiveStepId] = useState(WALKTHROUGH_STEPS[0].id);
  const [openFaq, setOpenFaq] = useState(0);

  const activeStep =
    WALKTHROUGH_STEPS.find((s) => s.id === activeStepId) || WALKTHROUGH_STEPS[0];

  return (
    <div className="space-y-8">
      {/* Editorial Hero Header */}
      <div className="border-b border-rule pb-6 flex flex-col lg:flex-row lg:items-end justify-between gap-5">
        <div className="max-w-3xl">
          <div className="inline-flex items-center gap-1.5 font-mono text-[11px] uppercase tracking-[0.12em] text-mutedInk">
            <BookOpen className="w-3.5 h-3.5" /> Project Documentation · Handbook
          </div>
          <h2 className="font-serif text-4xl font-semibold text-ink mt-1.5 leading-tight">
            Welcome to DataPilot
          </h2>
          <p className="text-[15px] text-slateInk leading-relaxed mt-2.5">
            <strong>DataPilot</strong> is a governed, offline-capable{" "}
            <strong>AI Data Analyst &amp; Insights Studio</strong>. Load spreadsheets
            or database dumps, connect MongoDB, SQL Server, MySQL, PostgreSQL, or
            MCP servers, and turn plain-English questions into verified read-only
            queries, interactive charts, and concise summaries—with automatic
            multi-LLM failover and zero-LLM offline execution.
          </p>
        </div>

        <div className="flex flex-wrap gap-2 shrink-0">
          <button
            type="button"
            onClick={() => onNavigate?.("ask")}
            className="inline-flex items-center gap-1.5 px-4 py-2 bg-ink text-white font-mono text-[12px] rounded-sm hover:bg-[#272B31] transition-colors"
          >
            <Sparkles className="w-3.5 h-3.5" /> Open Ask &amp; Insights
          </button>
          <button
            type="button"
            onClick={() => onNavigate?.("sources")}
            className="inline-flex items-center gap-1.5 px-4 py-2 bg-sheet border border-ruleStrong text-ink font-mono text-[12px] rounded-sm hover:border-ink transition-colors"
          >
            <Database className="w-3.5 h-3.5" /> Load Data / DB
          </button>
        </div>
      </div>

      {/* What It Does — Capability Grid */}
      <section className="space-y-3">
        <div className="flex items-baseline justify-between">
          <h3 className="font-serif text-2xl font-semibold text-ink">
            What DataPilot Does
          </h3>
          <span className="font-mono text-[10.5px] uppercase tracking-wider text-mutedInk">
            6 Core Capabilities
          </span>
        </div>
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {CAPABILITIES.map(({ Icon, title, body }, idx) => (
            <motion.div
              key={title}
              initial={{ opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ delay: idx * 0.03 }}
              className="border border-rule bg-sheet rounded-sm p-4 space-y-2 shadow-[0_1px_2px_rgba(20,22,25,0.03)]"
            >
              <div className="inline-flex p-2 bg-paper border border-rule rounded-sm">
                <Icon className="w-4 h-4 text-ink" />
              </div>
              <h4 className="text-[14.5px] font-semibold text-ink">{title}</h4>
              <p className="text-[13px] text-slateInk leading-relaxed">{body}</p>
            </motion.div>
          ))}
        </div>
      </section>

      {/* How It Works — Visual Pipeline */}
      <section className="space-y-3">
        <div className="flex items-baseline justify-between">
          <h3 className="font-serif text-2xl font-semibold text-ink">
            How It Works Under the Hood
          </h3>
          <span className="font-mono text-[10.5px] uppercase tracking-wider text-mutedInk">
            5-Stage Read-Only Pipeline
          </span>
        </div>
        <div className="border border-rule bg-sheet rounded-sm p-5">
          <div className="grid grid-cols-1 md:grid-cols-5 gap-3">
            {ARCHITECTURE_STAGES.map((stage, idx) => (
              <div key={stage.step} className="relative flex flex-col">
                <div className={`flex-1 border rounded-sm p-3.5 space-y-2 ${stage.accent}`}>
                  <div className="flex items-center justify-between">
                    <span className="font-mono text-[10.5px] font-semibold text-mutedInk">
                      {stage.step}
                    </span>
                    <span className="px-1.5 py-0.5 font-mono text-[9.5px] uppercase bg-sheet border border-rule rounded-sm text-ink">
                      {stage.badge}
                    </span>
                  </div>
                  <div className="text-[13.5px] font-semibold text-ink leading-snug">
                    {stage.title}
                  </div>
                  <p className="text-[12px] text-slateInk leading-relaxed">
                    {stage.desc}
                  </p>
                </div>
                {idx < ARCHITECTURE_STAGES.length - 1 && (
                  <ArrowRight className="hidden md:block w-3.5 h-3.5 text-mutedInk absolute -right-[10px] top-1/2 -translate-y-1/2 z-10 bg-sheet" />
                )}
              </div>
            ))}
          </div>
          <div className="mt-4 pt-3 border-t border-rule/70 flex flex-wrap items-center gap-x-6 gap-y-2 text-[12px] text-slateInk">
            <span className="inline-flex items-center gap-1.5">
              <CheckCircle2 className="w-3.5 h-3.5 text-emeraldSig" />
              <strong>No hallucinated writes:</strong> AST parser blocks DML/DDL even inside CTEs.
            </span>
            <span className="inline-flex items-center gap-1.5">
              <CheckCircle2 className="w-3.5 h-3.5 text-emeraldSig" />
              <strong>Semantic Gateway ready:</strong> Compiled BigQuery metric layer &amp; row-level security remain built in.
            </span>
          </div>
        </div>
      </section>

      {/* Interactive Step-by-Step Guide */}
      <section className="space-y-3">
        <div className="flex items-baseline justify-between">
          <h3 className="font-serif text-2xl font-semibold text-ink">
            Step-by-Step Guide to Using DataPilot
          </h3>
          <span className="font-mono text-[10.5px] uppercase tracking-wider text-mutedInk">
            Interactive Walkthrough
          </span>
        </div>

        <div className="border border-rule bg-sheet rounded-sm overflow-hidden">
          <div className="flex flex-wrap border-b border-rule bg-parchment/60 p-1.5 gap-1">
            {WALKTHROUGH_STEPS.map((s) => {
              const active = s.id === activeStepId;
              return (
                <button
                  key={s.id}
                  type="button"
                  onClick={() => setActiveStepId(s.id)}
                  className={`px-3 py-1.5 rounded-sm font-mono text-[11.5px] transition-colors ${
                    active
                      ? "bg-ink text-white"
                      : "text-slateInk hover:bg-sheet hover:text-ink"
                  }`}
                >
                  {s.label}
                </button>
              );
            })}
          </div>

          <motion.div
            key={activeStep.id}
            initial={{ opacity: 0, y: 4 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.15 }}
            className="p-5 sm:p-6 space-y-4"
          >
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <h4 className="font-serif text-xl font-semibold text-ink">
                  {activeStep.title}
                </h4>
              </div>
              <button
                type="button"
                onClick={() => onNavigate?.(activeStep.targetTab)}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 bg-ink text-white font-mono text-[11.5px] rounded-sm hover:bg-[#272B31]"
              >
                {activeStep.cta} <ArrowRight className="w-3.5 h-3.5" />
              </button>
            </div>

            <ol className="space-y-2.5">
              {activeStep.steps.map((line, idx) => (
                <li key={idx} className="flex items-start gap-3 text-[13.5px] text-ink leading-relaxed">
                  <span className="mt-0.5 w-6 h-6 shrink-0 rounded-sm bg-paper border border-rule font-mono text-[11px] font-semibold flex items-center justify-center text-ink">
                    {idx + 1}
                  </span>
                  <span>{line}</span>
                </li>
              ))}
            </ol>

            <div className="p-3 bg-emeraldWash/60 border border-emeraldSig/30 rounded-sm text-[12.5px] text-ink">
              <strong className="font-mono text-[11px] uppercase text-emeraldSig mr-1.5">
                Tip:
              </strong>
              {activeStep.tip}
            </div>
          </motion.div>
        </div>
      </section>

      {/* Supported Sources Matrix & Shortcuts */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        <section className="lg:col-span-7 border border-rule bg-sheet rounded-sm overflow-hidden">
          <div className="px-4 py-3 bg-parchment/60 border-b border-rule flex items-center gap-2 font-mono text-[11px] uppercase font-semibold text-ink">
            <BarChart3 className="w-4 h-4" />
            Supported Files, Databases &amp; Engines
          </div>
          <div className="divide-y divide-rule/70">
            {SUPPORTED_MATRIX.map((row) => (
              <div key={row.group} className="p-3.5 grid grid-cols-1 sm:grid-cols-12 gap-2 items-start">
                <div className="sm:col-span-3 font-mono text-[11.5px] font-semibold text-ink">
                  {row.group}
                </div>
                <div className="sm:col-span-5 text-[12.5px] text-ink">
                  {row.items}
                </div>
                <div className="sm:col-span-4 font-mono text-[10.5px] text-slateInk">
                  {row.mode}
                </div>
              </div>
            ))}
          </div>
        </section>

        <section className="lg:col-span-5 border border-rule bg-sheet rounded-sm overflow-hidden h-fit">
          <div className="px-4 py-3 bg-parchment/60 border-b border-rule flex items-center gap-2 font-mono text-[11px] uppercase font-semibold text-ink">
            <Keyboard className="w-4 h-4" />
            Productivity Shortcuts
          </div>
          <div className="divide-y divide-rule/70">
            {SHORTCUTS.map((sc) => (
              <div key={sc.keys} className="p-3 flex items-start justify-between gap-3">
                <kbd className="px-2 py-0.5 bg-paper border border-ruleStrong rounded-sm font-mono text-[11px] text-ink shrink-0">
                  {sc.keys}
                </kbd>
                <span className="text-[12.5px] text-slateInk text-right leading-snug">
                  {sc.action}
                </span>
              </div>
            ))}
          </div>
        </section>
      </div>

      {/* FAQ Accordions */}
      <section className="space-y-3">
        <div className="flex items-center gap-2">
          <HelpCircle className="w-4 h-4 text-ink" />
          <h3 className="font-serif text-2xl font-semibold text-ink">
            Frequently Asked Questions
          </h3>
        </div>
        <div className="border border-rule bg-sheet rounded-sm divide-y divide-rule/70">
          {FAQS.map((item, idx) => {
            const isOpen = openFaq === idx;
            return (
              <div key={item.q}>
                <button
                  type="button"
                  onClick={() => setOpenFaq(isOpen ? -1 : idx)}
                  className="w-full px-5 py-3.5 text-left flex items-center justify-between gap-4 hover:bg-paper/60 transition-colors"
                >
                  <span className="text-[13.5px] font-semibold text-ink">
                    {item.q}
                  </span>
                  {isOpen ? (
                    <ChevronUp className="w-4 h-4 text-mutedInk shrink-0" />
                  ) : (
                    <ChevronDown className="w-4 h-4 text-mutedInk shrink-0" />
                  )}
                </button>
                {isOpen && (
                  <div className="px-5 pb-4 text-[13px] text-slateInk leading-relaxed">
                    {item.a}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </section>
    </div>
  );
}
