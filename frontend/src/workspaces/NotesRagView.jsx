import React, { useEffect, useState } from "react";
import {
  Search,
  GitFork,
  AlertCircle,
  Database,
  Sparkles,
  RefreshCw,
} from "lucide-react";
import { api } from "../api/client.js";

const ROUTER_PRESETS = [
  "What's our total revenue by product category?",
  "What are customers saying about SSO or onboarding?",
  "Why are our top accounts complaining about latency, and what do they pay us?",
  "Show me recent churn risk tickets",
];

export default function NotesRagView({ onSendToWorkbench }) {
  // Router debugger
  const [routerQ, setRouterQ] = useState(ROUTER_PRESETS[2]);
  const [routerOut, setRouterOut] = useState(null);

  // Notes search & corpus
  const [searchQ, setSearchQ] = useState("customers complaining about API latency");
  const [topK, setTopK] = useState(5);
  const [searchOut, setSearchOut] = useState(null);
  const [searching, setSearching] = useState(false);

  // Corpus browser
  const [notesData, setNotesData] = useState(null);
  const [catFilter, setCatFilter] = useState("all");
  const [textFilter, setTextFilter] = useState("");
  const [ingestStatus, setIngestStatus] = useState(null);

  const runRouter = async (q = routerQ) => {
    if (!q.trim()) return;
    const res = await api.classifyQuestion(q);
    setRouterOut(res);
  };

  const runSearch = async () => {
    if (!searchQ.trim()) return;
    setSearching(true);
    try {
      const res = await api.searchNotes(searchQ, Number(topK) || 5);
      setSearchOut(res);
    } finally {
      setSearching(false);
    }
  };

  const loadCorpus = async (cat = catFilter, q = textFilter) => {
    const res = await api.getNotes({ category: cat, q, limit: 180 });
    setNotesData(res);
  };

  const refreshIngest = async () => {
    const st = await api.getIngestStatus();
    setIngestStatus(st);
  };

  useEffect(() => {
    runRouter(ROUTER_PRESETS[2]);
    runSearch();
    loadCorpus("all", "");
    refreshIngest();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (ingestStatus?.status !== "running") return;
    const id = setInterval(() => {
      api.getIngestStatus().then((st) => {
        setIngestStatus(st);
        if (st.status !== "running") loadCorpus();
      });
    }, 3000);
    return () => clearInterval(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ingestStatus?.status]);

  const handleIngest = async () => {
    try {
      const st = await api.triggerIngest();
      setIngestStatus(st);
    } catch (err) {
      setIngestStatus({ status: "failed", message: err.message });
    }
  };

  const routeBadge =
    routerOut?.route === "stack"
      ? "bg-cobaltWash text-cobalt border-cobalt/30"
      : routerOut?.route === "unstructured"
      ? "bg-ochreWash text-ochre border-ochre/30"
      : "bg-emeraldWash text-emeraldSig border-emeraldSig/30";

  return (
    <div className="space-y-6">
      <div className="border-b border-rule pb-4">
        <div className="font-mono text-[11px] uppercase tracking-[0.1em] text-mutedInk">
          Workspace 04 · Layer 5 Routing & Unstructured Retrieval
        </div>
        <h2 className="font-serif text-3xl font-semibold text-ink mt-1">
          Notes RAG & Router Lab
        </h2>
        <p className="text-[13.5px] text-slateInk mt-1 max-w-2xl">
          Inspect the deterministic rule-based classifier (<code className="font-mono">src/router.py</code>)
          and search the 180 synthetic support notes backing hybrid{" "}
          <code className="font-mono">stack</code> queries.
        </p>
      </div>

      {/* Router Debugger */}
      <div className="border border-rule bg-sheet rounded-sm p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-rule pb-2.5">
          <div className="flex items-center gap-2 font-mono text-[11px] uppercase tracking-[0.08em] font-semibold text-ink">
            <GitFork className="w-4 h-4" />
            Rule-Based Router Debugger (Zero LLM Cost)
          </div>
          {routerOut && (
            <span className={`px-2.5 py-0.5 font-mono text-xs font-semibold border rounded-sm ${routeBadge}`}>
              route = {routerOut.route}
            </span>
          )}
        </div>

        <div className="flex flex-wrap gap-1.5">
          {ROUTER_PRESETS.map((p) => (
            <button
              key={p}
              type="button"
              onClick={() => {
                setRouterQ(p);
                runRouter(p);
              }}
              className="px-2.5 py-1 text-[11.5px] bg-paper border border-rule rounded-sm hover:border-ink text-ink"
            >
              {p}
            </button>
          ))}
        </div>

        <div className="flex gap-2">
          <input
            type="text"
            value={routerQ}
            onChange={(e) => {
              setRouterQ(e.target.value);
              runRouter(e.target.value);
            }}
            placeholder="Type any question to trace regex signals..."
            className="flex-1 px-3 py-2 text-[13px] bg-paper border border-ruleStrong rounded-sm focus:outline-none focus:border-ink"
          />
          {onSendToWorkbench && (
            <button
              type="button"
              onClick={() => onSendToWorkbench(routerQ)}
              className="px-3.5 py-2 bg-ink text-white font-mono text-[11.5px] rounded-sm hover:bg-[#272B31] shrink-0"
            >
              Run in Workbench
            </button>
          )}
        </div>

        {routerOut && (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-[12px]">
            <div className="p-3 bg-paper border border-rule rounded-sm">
              <div className="font-mono text-[10.5px] uppercase text-emeraldSig font-semibold mb-1.5">
                Structured Signals Matched ({routerOut.structured_hits.length})
              </div>
              {routerOut.structured_hits.length === 0 ? (
                <span className="text-mutedInk font-mono text-[11.5px]">None</span>
              ) : (
                <div className="flex flex-wrap gap-1.5">
                  {routerOut.structured_hits.map((h, i) => (
                    <span
                      key={i}
                      className="px-2 py-0.5 bg-emeraldWash text-emeraldSig border border-emeraldSig/30 font-mono text-[11px] rounded-sm"
                      title={h.pattern}
                    >
                      &quot;{h.match}&quot;
                    </span>
                  ))}
                </div>
              )}
            </div>

            <div className="p-3 bg-paper border border-rule rounded-sm">
              <div className="font-mono text-[10.5px] uppercase text-cobalt font-semibold mb-1.5">
                Unstructured Signals Matched ({routerOut.unstructured_hits.length})
              </div>
              {routerOut.unstructured_hits.length === 0 ? (
                <span className="text-mutedInk font-mono text-[11.5px]">None</span>
              ) : (
                <div className="flex flex-wrap gap-1.5">
                  {routerOut.unstructured_hits.map((h, i) => (
                    <span
                      key={i}
                      className="px-2 py-0.5 bg-cobaltWash text-cobalt border border-cobalt/30 font-mono text-[11px] rounded-sm"
                      title={h.pattern}
                    >
                      &quot;{h.match}&quot;
                    </span>
                  ))}
                </div>
              )}
            </div>
          </div>
        )}
      </div>

      {/* Synthetic Data Disclosure + LanceDB Index Status */}
      <div className="border border-ochre/40 bg-ochreWash/50 px-4 py-3 rounded-sm flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-start gap-2.5 text-[12.5px] text-ink max-w-2xl">
          <AlertCircle className="w-4 h-4 text-ochre shrink-0 mt-0.5" />
          <div>
            <span className="font-semibold">Synthetic Notes Corpus: </span>
            {notesData?.header?.disclosure ||
              "180 template-generated support notes (seed=20260101) joined to thelook_ecommerce.users by user_id."}
          </div>
        </div>
        <div className="flex items-center gap-2">
          <span
            className={`px-2 py-1 font-mono text-[11px] rounded-sm border ${
              ingestStatus?.lancedb_ready || notesData?.lancedb_ready
                ? "bg-emeraldWash text-emeraldSig border-emeraldSig/30"
                : "bg-sheet text-ochre border-ochre/40"
            }`}
          >
            <Database className="w-3 h-3 inline mr-1" />
            {ingestStatus?.lancedb_ready || notesData?.lancedb_ready
              ? "LanceDB Vector Index Ready"
              : "LanceDB Not Built"}
          </span>
          <button
            type="button"
            disabled={ingestStatus?.status === "running"}
            onClick={handleIngest}
            className="px-3 py-1 bg-ink text-white font-mono text-[11px] rounded-sm hover:bg-[#272B31] disabled:opacity-50 inline-flex items-center gap-1.5"
          >
            <RefreshCw className={`w-3 h-3 ${ingestStatus?.status === "running" ? "animate-spin" : ""}`} />
            {ingestStatus?.status === "running" ? "Ingesting (~65s)..." : "Build / Rebuild LanceDB"}
          </button>
        </div>
      </div>

      {ingestStatus?.message && ingestStatus.status !== "idle" && (
        <div className="px-3.5 py-2 border border-rule bg-sheet rounded-sm font-mono text-[11.5px] text-slateInk">
          Ingest status ({ingestStatus.status}): {ingestStatus.message}
        </div>
      )}

      {/* Semantic Retrieval Tester */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        <div className="lg:col-span-5 border border-rule bg-sheet rounded-sm p-4 space-y-3 h-fit">
          <div className="flex items-center justify-between border-b border-rule pb-2">
            <span className="font-mono text-[11px] uppercase tracking-[0.08em] font-semibold text-ink flex items-center gap-1.5">
              <Sparkles className="w-3.5 h-3.5" />
              Semantic Note Retrieval
            </span>
            {searchOut && (
              <span className="font-mono text-[10.5px] px-1.5 py-0.5 bg-paper border border-rule rounded-sm text-slateInk">
                {searchOut.mode}
              </span>
            )}
          </div>

          <div className="flex gap-2">
            <input
              type="text"
              value={searchQ}
              onChange={(e) => setSearchQ(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && runSearch()}
              className="flex-1 px-2.5 py-1.5 text-[12.5px] bg-paper border border-ruleStrong rounded-sm"
            />
            <input
              type="number"
              min={1}
              max={20}
              value={topK}
              onChange={(e) => setTopK(e.target.value)}
              className="w-16 px-2 py-1.5 text-[12.5px] font-mono bg-paper border border-ruleStrong rounded-sm tabular-nums"
              title="top_k"
            />
            <button
              type="button"
              onClick={runSearch}
              disabled={searching}
              className="px-3 py-1.5 bg-ink text-white font-mono text-[11.5px] rounded-sm"
            >
              <Search className="w-3.5 h-3.5" />
            </button>
          </div>

          {searchOut?.notice && (
            <div className="text-[11px] text-slateInk bg-paper border border-rule p-2 rounded-sm">
              {searchOut.notice}
            </div>
          )}

          <div className="space-y-2 max-h-[420px] overflow-y-auto">
            {searchOut?.results?.map((r) => (
              <div key={r.note_id} className="p-3 bg-paper border border-rule rounded-sm space-y-1">
                <div className="flex items-center justify-between font-mono text-[11px]">
                  <span className="font-semibold text-cobalt">{r.note_id}</span>
                  <span className="text-slateInk tabular-nums">
                    user {r.user_id} · dist {Number(r.distance).toFixed(3)}
                  </span>
                </div>
                <div className="text-[10.5px] font-mono text-mutedInk">
                  {r.category} · {r.created_at}
                </div>
                <p className="text-[12.5px] text-ink leading-snug">{r.text}</p>
              </div>
            ))}
          </div>
        </div>

        {/* Full Corpus Browser */}
        <div className="lg:col-span-7 border border-rule bg-sheet rounded-sm overflow-hidden">
          <div className="px-4 py-2.5 bg-parchment/70 border-b border-rule flex flex-wrap items-center justify-between gap-2">
            <span className="font-mono text-[11px] uppercase font-semibold text-ink">
              Support Notes Ledger ({notesData?.filtered_count ?? 0} / {notesData?.total_count ?? 0})
            </span>
            <div className="flex items-center gap-2">
              <select
                value={catFilter}
                onChange={(e) => {
                  setCatFilter(e.target.value);
                  loadCorpus(e.target.value, textFilter);
                }}
                className="px-2 py-1 text-[11.5px] font-mono bg-sheet border border-rule rounded-sm"
              >
                <option value="all">all categories</option>
                {Object.entries(notesData?.categories || {}).map(([cat, cnt]) => (
                  <option key={cat} value={cat}>
                    {cat} ({cnt})
                  </option>
                ))}
              </select>
              <input
                type="text"
                value={textFilter}
                onChange={(e) => {
                  setTextFilter(e.target.value);
                  loadCorpus(catFilter, e.target.value);
                }}
                placeholder="Filter text or user_id..."
                className="px-2.5 py-1 text-[11.5px] bg-sheet border border-rule rounded-sm"
              />
            </div>
          </div>

          <div className="divide-y divide-rule/60 max-h-[500px] overflow-y-auto">
            {notesData?.notes?.map((n) => (
              <div key={n.note_id} className="px-4 py-2.5 hover:bg-paper/60">
                <div className="flex flex-wrap items-center justify-between gap-2 font-mono text-[11px] text-slateInk">
                  <div className="flex items-center gap-2">
                    <span className="font-semibold text-ink">{n.note_id}</span>
                    <span className="px-1.5 py-0.2 bg-parchment border border-rule rounded-sm text-[10px]">
                      {n.category}
                    </span>
                  </div>
                  <span>
                    user_id: {n.user_id} · {n.created_at}
                  </span>
                </div>
                <p className="text-[12.5px] text-ink mt-1">{n.text}</p>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
