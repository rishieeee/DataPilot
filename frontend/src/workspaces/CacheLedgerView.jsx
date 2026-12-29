import React, { useEffect, useState } from "react";
import {
  Database,
  Trash2,
  RefreshCw,
  Fingerprint,
  Clock,
  ArrowUpRight,
} from "lucide-react";
import { api } from "../api/client.js";

const DEFAULT_INTENT_A = JSON.stringify(
  {
    measure: "total_revenue",
    dimensions: ["product_category"],
    order_by: { field: "measure", direction: "desc" },
    limit: 5,
  },
  null,
  2
);

const DEFAULT_INTENT_B = JSON.stringify(
  {
    measure: "total_revenue",
    dimensions: ["product_category"],
    order_by: { field: "measure", direction: "desc" },
    limit: 5,
  },
  null,
  2
);

export default function CacheLedgerView({ onSendToWorkbench }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(false);

  // Intent Hash Playground
  const [intentA, setIntentA] = useState(DEFAULT_INTENT_A);
  const [regionA, setRegionA] = useState("");
  const [intentB, setIntentB] = useState(DEFAULT_INTENT_B);
  const [regionB, setRegionB] = useState("APAC");
  const [hashA, setHashA] = useState(null);
  const [hashB, setHashB] = useState(null);
  const [hashErr, setHashErr] = useState(null);

  const loadCache = async () => {
    setLoading(true);
    try {
      const res = await api.getCache();
      setData(res);
    } finally {
      setLoading(false);
    }
  };

  const computeHashes = async () => {
    setHashErr(null);
    try {
      const parsedA = JSON.parse(intentA);
      const parsedB = JSON.parse(intentB);
      const [resA, resB] = await Promise.all([
        api.computeIntentHash({
          intent: parsedA,
          on_behalf_of: regionA.trim()
            ? { tenant_id: "demo", region: regionA.trim() }
            : null,
        }),
        api.computeIntentHash({
          intent: parsedB,
          on_behalf_of: regionB.trim()
            ? { tenant_id: "demo", region: regionB.trim() }
            : null,
        }),
      ]);
      setHashA(resA.cache_key);
      setHashB(resB.cache_key);
    } catch (err) {
      setHashErr(err.message);
    }
  };

  useEffect(() => {
    loadCache();
    computeHashes();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleInvalidate = async (key) => {
    await api.invalidateCacheKey(key);
    loadCache();
  };

  const handlePurge = async () => {
    await api.purgeExpiredCache();
    loadCache();
  };

  const hashesMatch = hashA && hashB && hashA === hashB;

  return (
    <div className="space-y-6">
      <div className="border-b border-rule pb-4 flex flex-wrap items-end justify-between gap-4">
        <div>
          <div className="font-mono text-[11px] uppercase tracking-[0.1em] text-mutedInk">
            Workspace 05 · Layer 4 SQLite WAL Cache & Sessions
          </div>
          <h2 className="font-serif text-3xl font-semibold text-ink mt-1">
            Semantic Cache & Session Ledger
          </h2>
          <p className="text-[13.5px] text-slateInk mt-1 max-w-2xl">
            Inspect cached query rows keyed by canonical{" "}
            <code className="font-mono">hash_intent(intent, principal)</code>,
            invalidate entries manually, and test paraphrase vs principal-isolation
            cache keys.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={handlePurge}
            className="px-3 py-1.5 bg-sheet border border-rule rounded-sm font-mono text-[11.5px] hover:bg-parchment"
          >
            Purge Expired
          </button>
          <button
            type="button"
            onClick={loadCache}
            className="px-3 py-1.5 bg-ink text-white rounded-sm font-mono text-[11.5px] inline-flex items-center gap-1.5"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
        </div>
      </div>

      {/* Metric Cache Table */}
      <div className="border border-rule bg-sheet rounded-sm overflow-hidden">
        <div className="px-4 py-2.5 bg-parchment/70 border-b border-rule flex items-center justify-between">
          <span className="font-mono text-[11px] uppercase font-semibold flex items-center gap-1.5">
            <Database className="w-3.5 h-3.5" />
            metric_cache ({data?.cache_entries?.length ?? 0} entries · TTL{" "}
            {data?.ttl_seconds ?? 300}s)
          </span>
          <span className="font-mono text-[11px] text-mutedInk truncate max-w-xs">
            {data?.db_path}
          </span>
        </div>

        {!data?.cache_entries?.length ? (
          <div className="p-6 text-center text-[13px] text-slateInk">
            No cached semantic queries yet. Run a structured query in the Analyst
            Workbench to populate <code className="font-mono">metric_cache</code>.
          </div>
        ) : (
          <div className="divide-y divide-rule/70">
            {data.cache_entries.map((entry) => (
              <div key={entry.cache_key} className="p-4 space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2 font-mono text-[12px]">
                    <span className="font-semibold text-ink">
                      {entry.metadata?.measure || "query"}
                    </span>
                    <span className="text-mutedInk">·</span>
                    <span className="text-slateInk">{entry.row_count} rows</span>
                    <span
                      className={`px-1.5 py-0.5 text-[10px] rounded-sm border tabular-nums ${
                        entry.expired
                          ? "bg-vermilionWash text-vermilion border-vermilion/30"
                          : "bg-emeraldWash text-emeraldSig border-emeraldSig/30"
                      }`}
                    >
                      <Clock className="w-2.5 h-2.5 inline mr-1" />
                      {entry.expired
                        ? "EXPIRED"
                        : `${Math.max(0, Math.round(entry.ttl_remaining_seconds))}s left`}
                    </span>
                  </div>
                  <div className="flex items-center gap-2">
                    <code className="font-mono text-[11px] text-mutedInk">
                      {entry.cache_key.slice(0, 16)}…
                    </code>
                    <button
                      type="button"
                      onClick={() => handleInvalidate(entry.cache_key)}
                      className="inline-flex items-center gap-1 px-2 py-1 text-[11px] font-mono text-vermilion border border-vermilion/30 bg-vermilionWash/50 rounded-sm hover:bg-vermilion hover:text-white transition-colors"
                    >
                      <Trash2 className="w-3 h-3" /> Invalidate
                    </button>
                  </div>
                </div>
                <pre className="p-2.5 bg-codeWell text-codeInk font-mono text-[11.5px] rounded-sm overflow-x-auto">
                  {entry.compiled_sql}
                </pre>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Intent Hash Playground */}
      <div className="border border-rule bg-sheet rounded-sm p-4 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-rule pb-2.5">
          <span className="font-mono text-[11px] uppercase tracking-[0.08em] font-semibold text-ink flex items-center gap-1.5">
            <Fingerprint className="w-4 h-4" />
            Intent Hash Key Collision & Principal Isolation Lab
          </span>
          <div className="flex items-center gap-2">
            {hashA && hashB && (
              <span
                className={`px-2.5 py-0.5 font-mono text-[11px] font-semibold border rounded-sm ${
                  hashesMatch
                    ? "bg-emeraldWash text-emeraldSig border-emeraldSig/30"
                    : "bg-cobaltWash text-cobalt border-cobalt/30"
                }`}
              >
                {hashesMatch
                  ? "SAME CACHE KEY (CACHE HIT)"
                  : "DISTINCT KEYS (PRINCIPAL / INTENT ISOLATED)"}
              </span>
            )}
            <button
              type="button"
              onClick={computeHashes}
              className="px-3 py-1 bg-ink text-white font-mono text-[11.5px] rounded-sm"
            >
              Compute Hashes
            </button>
          </div>
        </div>

        {hashErr && (
          <div className="p-2.5 bg-vermilionWash border border-vermilion text-vermilion font-mono text-[12px] rounded-sm">
            {hashErr}
          </div>
        )}

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <span className="font-mono text-[11px] uppercase text-slateInk">
                Request A · Principal Region
              </span>
              <input
                type="text"
                value={regionA}
                onChange={(e) => setRegionA(e.target.value)}
                placeholder="(none)"
                className="w-28 px-2 py-0.5 font-mono text-[11.5px] bg-paper border border-rule rounded-sm"
              />
            </div>
            <textarea
              rows={7}
              value={intentA}
              onChange={(e) => setIntentA(e.target.value)}
              className="w-full p-3 font-mono text-[12px] bg-codeWell text-codeInk rounded-sm border border-[#2B303B]"
            />
            <div className="font-mono text-[11px] text-slateInk bg-paper border border-rule px-2.5 py-1.5 rounded-sm truncate">
              SHA: {hashA || "—"}
            </div>
          </div>

          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <span className="font-mono text-[11px] uppercase text-slateInk">
                Request B · Principal Region
              </span>
              <input
                type="text"
                value={regionB}
                onChange={(e) => setRegionB(e.target.value)}
                placeholder="(none)"
                className="w-28 px-2 py-0.5 font-mono text-[11.5px] bg-paper border border-rule rounded-sm"
              />
            </div>
            <textarea
              rows={7}
              value={intentB}
              onChange={(e) => setIntentB(e.target.value)}
              className="w-full p-3 font-mono text-[12px] bg-codeWell text-codeInk rounded-sm border border-[#2B303B]"
            />
            <div className="font-mono text-[11px] text-slateInk bg-paper border border-rule px-2.5 py-1.5 rounded-sm truncate">
              SHA: {hashB || "—"}
            </div>
          </div>
        </div>
      </div>

      {/* Session Turns History */}
      <div className="border border-rule bg-sheet rounded-sm overflow-hidden">
        <div className="px-4 py-2.5 bg-parchment/70 border-b border-rule font-mono text-[11px] uppercase font-semibold">
          Recent Session Turns ({data?.turns?.length ?? 0})
        </div>
        {!data?.turns?.length ? (
          <div className="p-6 text-center text-[13px] text-slateInk">
            No session turns recorded yet.
          </div>
        ) : (
          <div className="divide-y divide-rule/60 max-h-72 overflow-y-auto">
            {data.turns.map((t) => (
              <div
                key={t.id}
                className="px-4 py-2.5 flex items-center justify-between gap-3 hover:bg-paper/60"
              >
                <div className="min-w-0">
                  <div className="text-[13px] text-ink truncate">{t.question}</div>
                  <div className="font-mono text-[11px] text-mutedInk">
                    session: {t.session_id} · route: {t.route_taken || "—"}
                  </div>
                </div>
                {onSendToWorkbench && (
                  <button
                    type="button"
                    onClick={() => onSendToWorkbench(t.question)}
                    className="inline-flex items-center gap-1 px-2.5 py-1 font-mono text-[11px] border border-rule rounded-sm bg-paper hover:bg-ink hover:text-white shrink-0"
                  >
                    Re-run <ArrowUpRight className="w-3 h-3" />
                  </button>
                )}
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
