import React, { useEffect, useMemo, useState } from "react";
import { motion } from "framer-motion";
import {
  Play,
  Sparkles,
  Database,
  Plus,
  Code2,
  ChevronDown,
  ChevronUp,
  AlertOctagon,
  WifiOff,
  BarChart2,
  Clock,
  Columns3,
  RotateCcw,
  BookmarkPlus,
  RefreshCw,
  Trash2,
} from "lucide-react";
import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
} from "recharts";
import { toast } from "sonner";
import { api } from "../api/client.js";
import ResultVisualizer from "../components/ResultVisualizer.jsx";
import SqlWell from "../components/SqlWell.jsx";

export default function AskInsightsView({
  datasets = [],
  databases = [],
  mcpServers = [],
  selectedSource,
  onSelectSource,
  aiMode,
  onChangeAiMode,
  onGoToSources,
}) {
  const [question, setQuestion] = useState("");
  const [directSqlMode, setDirectSqlMode] = useState(false);
  const [sqlInput, setSqlInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [result, setResult] = useState(null);
  const [history, setHistory] = useState([]);
  const [showSql, setShowSql] = useState(false);
  const [showColumns, setShowColumns] = useState(false);
  const [pins, setPins] = useState([]);
  const [pinResults, setPinResults] = useState({});
  const [pinBusy, setPinBusy] = useState({});
  const [followUpCtx, setFollowUpCtx] = useState(null);

  // Automated Insights (zero LLM)
  const [insights, setInsights] = useState(null);
  const [loadingInsights, setLoadingInsights] = useState(false);
  const [selectedTable, setSelectedTable] = useState("");
  const [bridgeSourceId, setBridgeSourceId] = useState("");

  const allSources = useMemo(() => {
    const list = [];
    for (const d of datasets) {
      list.push({
        key: `dataset:${d.dataset_id}`,
        source_type: "dataset",
        source_id: d.dataset_id,
        label: `File: ${d.name} (${d.tables.length} tbl · ${d.total_rows.toLocaleString()} rows)`,
        tables: d.tables || [],
        dialect: "sqlite",
      });
    }
    for (const db of databases) {
      list.push({
        key: `database:${db.conn_id}`,
        source_type: "database",
        source_id: db.conn_id,
        label: `${db.db_type.toUpperCase()}: ${db.name} (${(db.tables || []).length} tables)`,
        tables: db.tables || [],
        dialect: db.dialect || db.db_type,
      });
    }
    for (const m of mcpServers) {
      list.push({
        key: `mcp:${m.server_id}`,
        source_type: "mcp",
        source_id: m.server_id,
        bridge: m.tools?.some((t) => t.name === "list_data_sources") && m.tools?.some((t) => t.name === "execute_read_only_sql"),
        label: `MCP: ${m.name} (${(m.tools || []).length} tools)`,
        tables: [],
        dialect: m.dialect || "sqlite",
      });
    }
    list.push({
      key: "bigquery:default",
      source_type: "bigquery",
      source_id: null,
      label: "BigQuery Public Corpus (thelook_ecommerce + Google Analytics)",
      tables: [
        { name: "order_items", columns: [] },
        { name: "orders", columns: [] },
        { name: "users", columns: [] },
        { name: "products", columns: [] },
        { name: "events", columns: [] },
      ],
      dialect: "bigquery",
    });
    return list;
  }, [datasets, databases, mcpServers]);

  const activeSource =
    allSources.find((s) => s.key === selectedSource) || allSources[0];

  const activeTableMeta = useMemo(
    () => activeSource?.tables?.find((t) => t.name === selectedTable) || null,
    [activeSource, selectedTable]
  );

  useEffect(() => {
    if (!activeSource) return;
    if (activeSource.key !== selectedSource) {
      onSelectSource?.(activeSource.key);
    }
    const firstTbl = activeSource.tables?.[0]?.name || "";
    setSelectedTable(firstTbl);
    setInsights(null);
    setResult(null);
    setError(null);
    if (firstTbl) {
      if (activeSource.dialect === "mongodb") {
        setSqlInput(JSON.stringify({ collection: firstTbl, filter: {}, limit: 25 }, null, 2));
      } else {
        const ref =
          activeSource.source_type === "bigquery"
            ? `\`bigquery-public-data.thelook_ecommerce.${firstTbl}\``
            : activeSource.dialect === "tsql"
            ? `[${firstTbl}]`
            : `"${firstTbl}"`;
        setSqlInput(
          activeSource.dialect === "tsql"
            ? `SELECT TOP 25 * FROM ${ref}`
            : activeSource.dialect === "oracle"
            ? `SELECT * FROM ${ref} FETCH FIRST 25 ROWS ONLY`
            : `SELECT * FROM ${ref} LIMIT 25`
        );
      }
      setQuestion(`Summarize key totals and top 5 rows from ${firstTbl}`);
    } else {
      setQuestion("List top metrics and recent rows");
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeSource?.key]);

  const runAsk = async (overrideQ = null) => {
    const q = (overrideQ ?? question).trim();
    if (q.length < 3) return;
    setLoading(true);
    setError(null);
    try {
      const res = await api.ask({
        question: q,
        ai_mode: aiMode,
        bridge_source_id: activeSource.bridge ? bridgeSourceId || null : null,
        source_type: activeSource.source_type,
        source_id: activeSource.source_id,
        previous_question: followUpCtx?.question || null,
        previous_sql: followUpCtx?.sql || null,
      });
      setResult(res);
      if (res.sql && res.guardrails?.passed) {
        setFollowUpCtx({ question: q, sql: res.sql });
      }
      setHistory((prev) => [
        { id: Date.now(), question: q, result: res },
        ...prev.slice(0, 9),
      ]);
      if (res.error_detail) {
        toast.error("Query blocked by safety guardrails");
      }
    } catch (err) {
      setError(err.message);
      toast.error(err.message);
    } finally {
      setLoading(false);
    }
  };

  const refreshPins = async () => {
    try {
      const res = await api.getPins(activeSource?.source_id || "");
      setPins(res.pins || []);
    } catch {
      setPins([]);
    }
  };

  useEffect(() => {
    setFollowUpCtx(null);
    if (activeSource?.source_type === "dataset" || activeSource?.source_type === "database") {
      refreshPins();
    } else {
      setPins([]);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeSource?.source_id, activeSource?.source_type]);

  const handlePinCurrent = async () => {
    if (!result?.sql || !activeSource?.source_id) return;
    try {
      await api.createPin({
        title: result.question,
        question: result.question,
        sql: result.sql,
        source_type: activeSource.source_type,
        source_id: activeSource.source_id,
        source_name: activeSource.label,
        dialect: activeSource.dialect || "sqlite",
      });
      toast.success("Pinned to dashboard");
      await refreshPins();
    } catch (err) {
      toast.error(err.message);
    }
  };

  const handleRunPin = async (pinId) => {
    setPinBusy((prev) => ({ ...prev, [pinId]: true }));
    try {
      const res = await api.runPin(pinId);
      setPinResults((prev) => ({ ...prev, [pinId]: res }));
    } catch (err) {
      toast.error(err.message);
    } finally {
      setPinBusy((prev) => ({ ...prev, [pinId]: false }));
    }
  };

  const handleDeletePin = async (pinId) => {
    try {
      await api.deletePin(pinId);
      setPins((prev) => prev.filter((p) => p.pin_id !== pinId));
      setPinResults((prev) => {
        const next = { ...prev };
        delete next[pinId];
        return next;
      });
      toast.success("Removed pinned insight");
    } catch (err) {
      toast.error(err.message);
    }
  };

  const runDirectSql = async () => {
    if (!sqlInput.trim() || activeSource.source_type === "mcp") return;
    setLoading(true);
    setError(null);
    try {
      const res = await api.runDirectSql({
        source_type: activeSource.source_type,
        source_id: activeSource.source_id,
        sql: sqlInput,
      });
      const wrapped = {
        question: "Direct Query",
        route_taken: "direct_sql",
        sql: sqlInput,
        rows: res.rows,
        guardrails: res.guardrails,
        explanation: res.passed
          ? `Executed safely. Returned ${(res.rows || []).length} rows.`
          : null,
        error_detail: res.passed
          ? null
          : res.guardrails?.violations?.join("; "),
      };
      setResult(wrapped);
    } catch (err) {
      setError(err.message);
      toast.error(err.message);
    } finally {
      setLoading(false);
    }
  };

  const generateInsights = async (tbl = selectedTable) => {
    if (!activeSource || activeSource.source_type === "mcp") return;
    setLoadingInsights(true);
    setError(null);
    try {
      const res = await api.computeInsights({
        source_type: activeSource.source_type,
        source_id: activeSource.source_id,
        table_name: tbl || null,
      });
      setInsights(res);
      toast.success(`Generated insights for ${res.table}`);
    } catch (err) {
      setError(err.message);
      toast.error(err.message);
    } finally {
      setLoadingInsights(false);
    }
  };

  const suggestedQuestions = useMemo(() => {
    if (insights?.suggested_questions?.length) return insights.suggested_questions;
    if (activeSource.source_type === "bigquery") {
      return [
        "Total sale_price by category",
        "Count of orders by status",
        "Average age by gender in users",
        "Show first 10 rows from products",
      ];
    }
    return (activeSource.tables || [])
      .slice(0, 4)
      .map((t) => `Count and summary breakdown of ${t.name}`);
  }, [insights, activeSource]);

  const insertToken = (tok) => {
    if (directSqlMode) {
      setSqlInput((s) => `${s} ${tok}`);
    } else {
      setQuestion((q) => (q.trim() ? `${q.trim()} ${tok}` : tok));
    }
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="border-b border-rule pb-4 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 className="font-serif text-3xl font-semibold text-ink">
            Ask &amp; Find Insights
          </h2>
          <p className="text-[13.5px] text-slateInk mt-1">
            Query uploaded files, SQL Server, MySQL, PostgreSQL, MongoDB, or MCP
            servers — online with LLM failover or 100% offline.
          </p>
        </div>

        {/* AI / Offline Mode Pill */}
        <div className="flex items-center gap-1 bg-sheet border border-rule rounded-sm p-1">
          {[
            { id: "auto", label: "Auto (LLM + Offline)" },
            { id: "offline", label: "Offline Only (No LLM)" },
          ].map((m) => (
            <button
              key={m.id}
              type="button"
              onClick={() => {
                onChangeAiMode(m.id);
                toast.message(
                  m.id === "offline"
                    ? "Switched to Offline Only mode (zero LLM calls)"
                    : "Switched to Auto mode (LLM chain + offline fallback)"
                );
              }}
              className={`px-2.5 py-1 font-mono text-[11px] rounded-sm transition-colors ${
                aiMode === m.id
                  ? "bg-ink text-white"
                  : "text-slateInk hover:text-ink"
              }`}
            >
              {m.id === "offline" && <WifiOff className="w-3 h-3 inline mr-1" />}
              {m.label}
            </button>
          ))}
        </div>
      </div>

      {/* Composer Card */}
      <div className="border border-rule bg-sheet rounded-sm p-5 space-y-4 shadow-[0_1px_2px_rgba(20,22,25,0.04)]">
        {/* Source Bar */}
        <div className="flex flex-wrap items-center justify-between gap-3 pb-3 border-b border-rule/70">
          <div className="flex flex-wrap items-center gap-2 flex-1 min-w-[260px]">
            <span className="inline-flex items-center gap-1.5 font-mono text-[11px] uppercase tracking-wider text-mutedInk">
              <Database className="w-3.5 h-3.5" /> Source:
            </span>
            <select
              value={activeSource?.key || ""}
              onChange={(e) => onSelectSource?.(e.target.value)}
              className="flex-1 max-w-xl px-3 py-1.5 text-[12.5px] font-mono bg-paper border border-ruleStrong rounded-sm text-ink"
            >
              {allSources.map((s) => (
                <option key={s.key} value={s.key}>
                  {s.label}
                </option>
              ))}
            </select>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {activeSource.source_type !== "mcp" && (
              <button
                type="button"
                disabled={loadingInsights}
                onClick={() => generateInsights()}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 font-mono text-[11.5px] bg-emeraldWash text-emeraldSig border border-emeraldSig/30 rounded-sm hover:bg-emeraldSig hover:text-white transition-colors"
              >
                <BarChart2 className="w-3.5 h-3.5" />
                {loadingInsights ? "Profiling..." : "Auto Insights (No LLM)"}
              </button>
            )}
            <button
              type="button"
              onClick={onGoToSources}
              className="inline-flex items-center gap-1 px-3 py-1.5 font-mono text-[11.5px] bg-paper border border-rule rounded-sm hover:border-ink text-ink transition-colors"
            >
              <Plus className="w-3.5 h-3.5" /> Add Data / DB / MCP
            </button>
          </div>
        </div>

        {activeSource.bridge && (
          <label className="block text-sm">Bridge data source
            <select value={bridgeSourceId} onChange={(event) => {
              setBridgeSourceId(event.target.value);
              setHistory([]);
              setResult(null);
            }} disabled={loading} className="ml-2 border border-rule p-2">
              <option value="">Select a dataset or database</option>
              {allSources.filter(s => ["database", "dataset"].includes(s.source_type)).map(s =>
                <option key={s.key} value={s.source_id}>{s.label}</option>
              )}
            </select>
          </label>
        )}

        {/* Table Picker + Columns Toggle + Direct Query Toggle */}
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-1.5">
            {activeSource.tables?.length > 0 && (
              <>
                <span className="font-mono text-[10.5px] uppercase text-mutedInk mr-1">
                  Tables:
                </span>
                {activeSource.tables.slice(0, 10).map((t) => (
                  <button
                    key={t.name}
                    type="button"
                    onClick={() => {
                      setSelectedTable(t.name);
                      if (directSqlMode) {
                        if (activeSource.dialect === "mongodb") {
                          setSqlInput(
                            JSON.stringify({ collection: t.name, filter: {}, limit: 25 }, null, 2)
                          );
                        } else {
                          setSqlInput(
                            activeSource.source_type === "bigquery"
                              ? "SELECT * FROM `bigquery-public-data.thelook_ecommerce." + t.name + "` LIMIT 25"
                              : activeSource.dialect === "tsql"
                              ? `SELECT TOP 25 * FROM [${t.name}]`
                              : activeSource.dialect === "oracle"
                              ? `SELECT * FROM "${t.name}" FETCH FIRST 25 ROWS ONLY`
                              : `SELECT * FROM "${t.name}" LIMIT 25`
                          );
                        }
                      }
                    }}
                    className={`px-2 py-0.5 font-mono text-[11px] rounded-sm border transition-colors ${
                      selectedTable === t.name
                        ? "bg-ink text-white border-ink"
                        : "bg-paper text-slateInk border-rule hover:border-ink"
                    }`}
                  >
                    {t.name}
                  </button>
                ))}
              </>
            )}
          </div>

          <div className="flex items-center gap-1.5">
            {activeTableMeta?.columns?.length > 0 && (
              <button
                type="button"
                onClick={() => setShowColumns((v) => !v)}
                className={`inline-flex items-center gap-1 px-2.5 py-1 font-mono text-[11px] rounded-sm border ${
                  showColumns
                    ? "bg-parchment text-ink border-ink"
                    : "bg-paper text-slateInk border-rule hover:border-ink"
                }`}
              >
                <Columns3 className="w-3.5 h-3.5" />
                Columns ({activeTableMeta.columns.length})
              </button>
            )}
            {activeSource.source_type !== "mcp" && (
              <button
                type="button"
                onClick={() => setDirectSqlMode((v) => !v)}
                className={`inline-flex items-center gap-1 px-2.5 py-1 font-mono text-[11px] rounded-sm border ${
                  directSqlMode
                    ? "bg-ink text-white border-ink"
                    : "bg-paper text-slateInk border-rule hover:border-ink"
                }`}
              >
                <Code2 className="w-3.5 h-3.5" />
                {directSqlMode
                  ? "Back to Plain English"
                  : activeSource.dialect === "mongodb"
                  ? "Write Mongo Query"
                  : "Write SQL Directly"}
              </button>
            )}
          </div>
        </div>

        {/* Click-to-insert Columns Strip */}
        {showColumns && activeTableMeta?.columns?.length > 0 && (
          <div className="p-2.5 bg-paper border border-rule rounded-sm flex flex-wrap items-center gap-1.5">
            <span className="font-mono text-[10px] uppercase text-mutedInk mr-1">
              Click column to insert:
            </span>
            {activeTableMeta.columns.map((c) => (
              <button
                key={c.name}
                type="button"
                onClick={() => insertToken(c.name)}
                className="px-2 py-0.5 bg-sheet border border-rule rounded-sm font-mono text-[11px] text-ink hover:border-ink transition-colors"
              >
                {c.name}{" "}
                <span className="text-[9.5px] text-mutedInk">{c.type}</span>
              </button>
            ))}
          </div>
        )}

        {/* Input */}
        {!directSqlMode ? (
          <>
            {suggestedQuestions.length > 0 && (
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="font-mono text-[10.5px] uppercase text-mutedInk mr-1">
                  Try:
                </span>
                {suggestedQuestions.map((sq) => (
                  <button
                    key={sq}
                    type="button"
                    onClick={() => {
                      setQuestion(sq);
                      runAsk(sq);
                    }}
                    className="px-2.5 py-1 text-[11.5px] bg-paper border border-rule rounded-sm hover:border-ink text-ink transition-colors"
                  >
                    {sq}
                  </button>
                ))}
              </div>
            )}

            {followUpCtx && (
              <div className="flex items-center justify-between gap-2 px-2.5 py-1 bg-cobaltWash/60 border border-cobalt/25 rounded-sm font-mono text-[11px] text-cobalt">
                <span className="truncate">
                  Follow-up context: &ldquo;{followUpCtx.question}&rdquo; (try &ldquo;only females&rdquo;, &ldquo;top 3&rdquo;, &ldquo;sort asc&rdquo;)
                </span>
                <button
                  type="button"
                  onClick={() => setFollowUpCtx(null)}
                  className="shrink-0 underline hover:text-ink"
                >
                  Reset
                </button>
              </div>
            )}

            <div className="flex flex-col sm:flex-row gap-3">
              <textarea
                rows={2}
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    runAsk();
                  }
                }}
                placeholder="Ask a question about your data (press Enter to run, Ctrl+K to switch sources)..."
                className="flex-1 px-3.5 py-2.5 text-[14px] bg-paper border border-ruleStrong rounded-sm focus:outline-none focus:border-ink resize-none"
              />
              <button
                type="button"
                disabled={loading || question.trim().length < 3}
                onClick={() => runAsk()}
                className="px-6 py-2.5 bg-ink text-white font-mono text-[12.5px] font-medium rounded-sm hover:bg-[#272B31] disabled:opacity-50 inline-flex items-center justify-center gap-2 shrink-0 transition-colors"
              >
                <Sparkles className="w-3.5 h-3.5" />
                {loading ? "Analyzing..." : "Ask Question"}
              </button>
            </div>
          </>
        ) : (
          <div className="space-y-2">
            <textarea
              rows={4}
              value={sqlInput}
              onChange={(e) => setSqlInput(e.target.value)}
              spellCheck={false}
              className="w-full p-3 font-mono text-[12.5px] bg-codeWell text-codeInk border border-[#2B303B] rounded-sm focus:outline-none"
            />
            <div className="flex justify-end">
              <button
                type="button"
                disabled={loading || !sqlInput.trim()}
                onClick={runDirectSql}
                className="inline-flex items-center gap-1.5 px-4 py-2 bg-ink text-white font-mono text-[12px] rounded-sm hover:bg-[#272B31]"
              >
                <Play className="w-3.5 h-3.5" />
                {loading ? "Running..." : "Run Read-Only Query"}
              </button>
            </div>
          </div>
        )}
      </div>

      {error && (
        <div className="border border-vermilion bg-vermilionWash px-4 py-3 rounded-sm text-[13px] text-vermilion flex items-start gap-2">
          <AlertOctagon className="w-4 h-4 shrink-0 mt-0.5" />
          <span>{error}</span>
        </div>
      )}

      {/* Automated Push-Down Insights */}
      {insights && (
        <motion.div
          initial={{ opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          className="border border-rule bg-sheet rounded-sm p-5 space-y-4 shadow-[0_1px_2px_rgba(20,22,25,0.04)]"
        >
          <div className="flex items-center justify-between border-b border-rule pb-2.5">
            <span className="font-mono text-[11px] uppercase tracking-wider font-semibold text-emeraldSig">
              Automated Insights · {insights.table} (Push-Down · Zero LLM)
            </span>
            <span className="font-mono text-[11px] text-slateInk">
              dialect: {insights.dialect}
            </span>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
            {insights.insights.map((ins, idx) => (
              <motion.div
                key={idx}
                initial={{ opacity: 0, y: 6 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ delay: idx * 0.04 }}
                className="p-3 bg-paper border border-rule rounded-sm"
              >
                <div className="font-mono text-[10.5px] uppercase text-mutedInk truncate">
                  {ins.title}
                </div>
                <div className="font-mono text-lg font-semibold text-ink mt-0.5 tabular-nums">
                  {ins.value}
                </div>
                <div className="text-[11.5px] text-slateInk mt-0.5">{ins.detail}</div>
              </motion.div>
            ))}
          </div>

          {insights.charts?.length > 0 && (
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 pt-2">
              {insights.charts.map((ch, idx) => {
                const keys = ch.rows?.[0] ? Object.keys(ch.rows[0]) : [];
                if (keys.length < 2) return null;
                return (
                  <div key={idx} className="border border-rule bg-paper/50 p-3.5 rounded-sm">
                    <div className="font-mono text-[11px] font-semibold text-ink mb-2">
                      {ch.title}
                    </div>
                    <div className="h-52">
                      <ResponsiveContainer width="100%" height="100%">
                        <BarChart data={ch.rows} margin={{ top: 5, right: 10, left: 0, bottom: 20 }}>
                          <CartesianGrid strokeDasharray="2 2" stroke="#E5E0D5" vertical={false} />
                          <XAxis dataKey={keys[0]} tick={{ fontSize: 10.5, fill: "#525866" }} interval={0} />
                          <YAxis tick={{ fontSize: 10.5, fill: "#525866", fontFamily: "JetBrains Mono" }} />
                          <Tooltip
                            contentStyle={{
                              backgroundColor: "#181A1F",
                              border: "1px solid #2B303B",
                              color: "#F3EFE6",
                              fontFamily: "JetBrains Mono",
                              fontSize: "11px",
                            }}
                          />
                          <Bar dataKey={keys[1]} fill="#0E7C5B" radius={[2, 2, 0, 0]} />
                        </BarChart>
                      </ResponsiveContainer>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </motion.div>
      )}

      {/* Active Result */}
      {result && (
        <motion.div
          initial={{ opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          className="space-y-4"
        >
          {result.error_detail && (
            <div className="border border-vermilion bg-vermilionWash px-4 py-3 rounded-sm text-[13px] text-vermilion">
              <strong className="font-mono uppercase text-xs">Blocked / Error: </strong>
              {result.error_detail}
            </div>
          )}

          <div className="border border-rule bg-sheet rounded-sm p-5 space-y-3 shadow-[0_1px_2px_rgba(20,22,25,0.04)]">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-mono text-[10.5px] uppercase tracking-wider text-mutedInk">
                  Answer · {result.route_taken}
                </span>
                {result.audit?.model_version && (
                  <span className="px-2 py-0.5 bg-paper border border-rule rounded-sm font-mono text-[10.5px] text-slateInk">
                    {result.audit.model_version}
                  </span>
                )}
                {result.offline_confidence !== null && result.offline_confidence !== undefined && (
                  <span
                    className={`px-2 py-0.5 border rounded-sm font-mono text-[10.5px] tabular-nums ${
                      result.offline_confidence >= 0.8
                        ? "bg-emeraldWash text-emeraldSig border-emeraldSig/30"
                        : "bg-ochreWash text-ochre border-ochre/30"
                    }`}
                  >
                    {Math.round(result.offline_confidence * 100)}% match
                  </span>
                )}
                {result.semantic_backend && (
                  <span className="px-2 py-0.5 bg-cobaltWash text-cobalt border border-cobalt/30 rounded-sm font-mono text-[10.5px]">
                    {result.semantic_backend}
                  </span>
                )}
                {result.audit?.latency_ms !== undefined && (
                  <span className="inline-flex items-center gap-1 font-mono text-[10.5px] text-mutedInk tabular-nums">
                    <Clock className="w-3 h-3" />
                    {Math.round(result.audit.latency_ms)} ms
                  </span>
                )}
              </div>

              {result.sql && (
                <div className="flex items-center gap-1.5">
                  {(activeSource.source_type === "dataset" || activeSource.source_type === "database") && result.guardrails?.passed && (
                    <button
                      type="button"
                      onClick={handlePinCurrent}
                      className="inline-flex items-center gap-1 px-2.5 py-1 font-mono text-[11px] border border-rule rounded-sm bg-paper hover:bg-parchment text-ink"
                      title="Pin this insight to your dashboard"
                    >
                      <BookmarkPlus className="w-3 h-3" />
                      Pin
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => setShowSql((v) => !v)}
                    className="inline-flex items-center gap-1 px-2.5 py-1 font-mono text-[11px] border border-rule rounded-sm bg-paper hover:bg-parchment text-ink"
                  >
                    {showSql ? <ChevronUp className="w-3 h-3" /> : <ChevronDown className="w-3 h-3" />}
                    {showSql ? "Hide Query" : "Inspect Query"}
                  </button>
                </div>
              )}
            </div>
            {result.stages?.find((s) => s.id === "sqlgen" && s.status === "fallback")?.detail && (
              <div className="px-3 py-2 bg-ochreWash/70 border border-ochre/35 rounded-sm text-[12px] text-ochre font-mono">
                Fallback reason: {result.stages.find((s) => s.id === "sqlgen" && s.status === "fallback").detail}
              </div>
            )}
            {result.offline_receipt && (
              <div className="flex flex-wrap items-center gap-1.5 px-3 py-1.5 bg-paper border border-rule rounded-sm font-mono text-[11px] text-slateInk">
                <span className="uppercase tracking-wider text-mutedInk mr-1">Parsed as:</span>
                <span>table={result.offline_receipt.table}</span>
                <span>· op={result.offline_receipt.operation}</span>
                {result.offline_receipt.filters?.length > 0 && (
                  <span>· filter={result.offline_receipt.filters.join(" AND ")}</span>
                )}
                <span>
                  · unmatched={result.offline_receipt.unmatched?.length ? result.offline_receipt.unmatched.join(", ") : "none"}
                </span>
              </div>
            )}
            {result.offline_warning && (
              <div className="px-3 py-2 bg-ochreWash/70 border border-ochre/35 rounded-sm text-[12px] text-ochre font-mono">
                {result.offline_warning}
              </div>
            )}
            <p className="text-[15px] leading-relaxed text-ink">
              {result.explanation || (result.error_detail ? "Query did not execute due to the error above." : "Query completed.")}
            </p>
            {showSql && result.sql && (
              <div className="pt-2">
                <SqlWell
                  code={result.sql}
                  label={activeSource.dialect === "mongodb" ? "MONGODB READ-ONLY PIPELINE" : "EXECUTED READ-ONLY SQL"}
                  language={activeSource.dialect === "mongodb" ? "json" : "sql"}
                />
              </div>
            )}
          </div>

          {result.rows && <ResultVisualizer rows={result.rows} />}
        </motion.div>
      )}

      {/* Saved / Pinned Insights Dashboard */}
      {pins.length > 0 && (
        <div className="border border-rule bg-sheet rounded-sm overflow-hidden">
          <div className="px-4 py-2.5 bg-parchment/60 border-b border-rule flex items-center justify-between gap-2">
            <span className="font-mono text-[11px] uppercase font-semibold text-ink">
              Pinned Insights Dashboard ({pins.length})
            </span>
            <button
              type="button"
              onClick={() => pins.forEach((p) => handleRunPin(p.pin_id))}
              className="inline-flex items-center gap-1 px-2.5 py-1 font-mono text-[11px] border border-rule rounded-sm bg-paper hover:bg-ink hover:text-white"
            >
              <RefreshCw className="w-3 h-3" /> Refresh All
            </button>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3 p-4">
            {pins.map((pin) => {
              const pr = pinResults[pin.pin_id];
              const busy = Boolean(pinBusy[pin.pin_id]);
              return (
                <div key={pin.pin_id} className="border border-rule bg-paper rounded-sm p-3.5 space-y-2">
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="text-[13px] font-medium text-ink truncate">{pin.title}</div>
                      <div className="font-mono text-[10.5px] text-mutedInk truncate">{pin.sql}</div>
                    </div>
                    <div className="flex items-center gap-1 shrink-0">
                      <button
                        type="button"
                        onClick={() => handleRunPin(pin.pin_id)}
                        disabled={busy}
                        className="p-1 text-slateInk hover:text-ink"
                        title="Refresh live"
                      >
                        <RefreshCw className={`w-3.5 h-3.5 ${busy ? "animate-spin" : ""}`} />
                      </button>
                      <button
                        type="button"
                        onClick={() => handleDeletePin(pin.pin_id)}
                        className="p-1 text-mutedInk hover:text-vermilion"
                        title="Unpin"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  </div>
                  {pr ? (
                    <div className="text-[12.5px] text-ink bg-sheet border border-rule rounded-sm px-2.5 py-2 font-mono">
                      {pr.explanation}
                    </div>
                  ) : (
                    <button
                      type="button"
                      onClick={() => handleRunPin(pin.pin_id)}
                      disabled={busy}
                      className="text-[11px] font-mono text-cobalt hover:underline"
                    >
                      {busy ? "Refreshing..." : "Click Refresh to run live"}
                    </button>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Session Analysis History */}
      {history.length > 1 && (
        <div className="border border-rule bg-sheet rounded-sm overflow-hidden">
          <div className="px-4 py-2.5 bg-parchment/60 border-b border-rule flex items-center justify-between">
            <span className="font-mono text-[11px] uppercase font-semibold text-ink">
              Session History ({history.length})
            </span>
            <button
              type="button"
              onClick={() => setHistory([])}
              className="font-mono text-[11px] text-mutedInk hover:text-ink"
            >
              Clear
            </button>
          </div>
          <div className="divide-y divide-rule/60">
            {history.slice(1).map((h) => (
              <div
                key={h.id}
                className="px-4 py-2.5 flex items-center justify-between gap-3 hover:bg-paper/60"
              >
                <div className="min-w-0">
                  <div className="text-[13px] font-medium text-ink truncate">
                    {h.question}
                  </div>
                  <div className="font-mono text-[11px] text-mutedInk truncate">
                    {h.result?.explanation || h.result?.route_taken}
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => {
                    setQuestion(h.question);
                    setResult(h.result);
                  }}
                  className="inline-flex items-center gap-1 px-2.5 py-1 font-mono text-[11px] border border-rule rounded-sm bg-paper hover:bg-ink hover:text-white shrink-0"
                >
                  <RotateCcw className="w-3 h-3" /> Restore
                </button>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
