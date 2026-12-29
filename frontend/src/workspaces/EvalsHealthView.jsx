import React, { useEffect, useMemo, useState } from "react";
import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
} from "recharts";
import {
  CheckCircle2,
  XCircle,
  ArrowUpRight,
  Activity,
  TerminalSquare,
  ChevronDown,
  ChevronUp,
} from "lucide-react";
import { api } from "../api/client.js";
import SqlWell from "../components/SqlWell.jsx";

function parsePct(str) {
  const m = String(str || "").match(/(\d+(?:\.\d+)?)%/);
  return m ? Number(m[1]) : 0;
}

export default function EvalsHealthView({
  health,
  config,
  onSendToWorkbench,
}) {
  const [evals, setEvals] = useState(null);
  const [suite, setSuite] = useState("main");
  const [filterMode, setFilterMode] = useState("all");
  const [expandedId, setExpandedId] = useState(null);

  useEffect(() => {
    api.getEvals().then(setEvals).catch(() => {});
  }, []);

  const chartData = useMemo(() => {
    if (!evals?.runs) return [];
    const base = evals.runs.map((r) => ({
      name: r.label,
      accuracy: parsePct(r.answer_accuracy),
      raw: r.answer_accuracy,
    }));
    if (evals.golden_results?.results) {
      const total = evals.golden_results.results.length;
      const passed = evals.golden_results.results.filter((x) => x.passed).length;
      base.push({
        name: "Golden Set (Targeted)",
        accuracy: Math.round((passed / total) * 100),
        raw: `${passed}/${total}`,
      });
    }
    return base;
  }, [evals]);

  const gatewayRun = evals?.runs?.find((r) => r.id === "gateway");
  const baselineRun = evals?.runs?.find((r) => r.id === "baseline_post_fix");

  const mainRows = useMemo(() => {
    if (!evals?.cases) return [];
    const gwMap = new Map(
      (gatewayRun?.answer_results || []).map((r) => [r.id, r])
    );
    const blMap = new Map(
      (baselineRun?.answer_results || []).map((r) => [r.id, r])
    );
    return evals.cases
      .map((c) => ({
        ...c,
        gw: gwMap.get(c.id),
        bl: blMap.get(c.id),
      }))
      .filter((c) => {
        if (filterMode === "passed") return c.gw?.passed;
        if (filterMode === "failed") return c.gw && !c.gw.passed;
        if (filterMode === "fallback") return c.gw?.route === "fallback";
        if (filterMode === "adversarial") return c.kind === "adversarial";
        return true;
      });
  }, [evals, gatewayRun, baselineRun, filterMode]);

  const goldenRows = useMemo(() => {
    if (!evals?.golden_cases) return [];
    const gMap = new Map(
      (evals.golden_results?.results || []).map((r) => [r.id, r])
    );
    return evals.golden_cases.map((c) => ({ ...c, res: gMap.get(c.id) }));
  }, [evals]);

  return (
    <div className="space-y-6">
      <div className="border-b border-rule pb-4">
        <div className="font-mono text-[11px] uppercase tracking-[0.1em] text-mutedInk">
          Workspace 06 · Measured Accuracy, Health & MCP
        </div>
        <h2 className="font-serif text-3xl font-semibold text-ink mt-1">
          Evaluation Observatory & System Health
        </h2>
        <p className="text-[13.5px] text-slateInk mt-1 max-w-2xl">
          Inspect committed execution-accuracy runs across the 25+5 eval corpus
          and the 18-case Golden Set alongside live runtime telemetry and MCP
          server wiring.
        </p>
      </div>

      {/* Headline Metrics */}
      {evals && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
          <div className="lg:col-span-7 grid grid-cols-2 sm:grid-cols-4 gap-3">
            {evals.runs.map((r) => (
              <div
                key={r.id}
                className="border border-rule bg-sheet p-3.5 rounded-sm flex flex-col justify-between"
              >
                <div className="font-mono text-[10px] uppercase tracking-wider text-mutedInk">
                  {r.label}
                </div>
                <div className="font-mono text-lg font-semibold text-ink mt-1 tabular-nums">
                  {r.answer_accuracy}
                </div>
                <div className="font-mono text-[10.5px] text-slateInk mt-1 space-y-0.5">
                  <div>Adversarial: {r.adversarial_blocked}</div>
                  <div>Avg retries: {r.avg_retries}</div>
                  {r.coverage && <div>Coverage: {r.coverage}</div>}
                </div>
              </div>
            ))}
            {evals.golden_results?.by_kind && (
              <div className="border border-emeraldSig/40 bg-emeraldWash/40 p-3.5 rounded-sm flex flex-col justify-between">
                <div className="font-mono text-[10px] uppercase tracking-wider text-emeraldSig font-semibold">
                  Golden Set (L1–L5)
                </div>
                <div className="font-mono text-lg font-semibold text-ink mt-1 tabular-nums">
                  17/18 (94%)
                </div>
                <div className="font-mono text-[10px] text-slateInk mt-1 space-y-0.5">
                  {Object.entries(evals.golden_results.by_kind).map(([k, v]) => (
                    <div key={k}>
                      {k}: {v}
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>

          <div className="lg:col-span-5 border border-rule bg-sheet p-4 rounded-sm h-52">
            <div className="font-mono text-[10.5px] uppercase tracking-wider text-mutedInk mb-2">
              Execution Accuracy Progression (%)
            </div>
            <ResponsiveContainer width="100%" height="85%">
              <BarChart data={chartData} margin={{ top: 4, right: 8, left: -16, bottom: 0 }}>
                <CartesianGrid strokeDasharray="2 2" stroke="#E5E0D5" vertical={false} />
                <XAxis
                  dataKey="name"
                  tick={{ fontSize: 10, fill: "#525866", fontFamily: "IBM Plex Sans" }}
                />
                <YAxis
                  domain={[0, 100]}
                  tick={{ fontSize: 10, fill: "#525866", fontFamily: "JetBrains Mono" }}
                />
                <Tooltip
                  contentStyle={{
                    backgroundColor: "#181A1F",
                    border: "1px solid #2B303B",
                    color: "#F3EFE6",
                    fontFamily: "JetBrains Mono",
                    fontSize: "11px",
                  }}
                />
                <Bar dataKey="accuracy" fill="#141619" radius={[2, 2, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      )}

      {/* Case Explorer */}
      <div className="border border-rule bg-sheet rounded-sm overflow-hidden">
        <div className="px-4 py-3 bg-parchment/70 border-b border-rule flex flex-wrap items-center justify-between gap-3">
          <div className="flex border border-rule rounded-sm overflow-hidden bg-sheet">
            <button
              type="button"
              onClick={() => setSuite("main")}
              className={`px-3 py-1 font-mono text-[11.5px] ${
                suite === "main" ? "bg-ink text-white" : "text-slateInk"
              }`}
            >
              Main Eval Corpus ({evals?.cases?.length || 0})
            </button>
            <button
              type="button"
              onClick={() => setSuite("golden")}
              className={`px-3 py-1 font-mono text-[11.5px] ${
                suite === "golden" ? "bg-ink text-white" : "text-slateInk"
              }`}
            >
              Golden Set ({evals?.golden_cases?.length || 0})
            </button>
          </div>

          {suite === "main" && (
            <div className="flex flex-wrap gap-1.5">
              {["all", "passed", "failed", "fallback", "adversarial"].map((f) => (
                <button
                  key={f}
                  type="button"
                  onClick={() => setFilterMode(f)}
                  className={`px-2.5 py-1 font-mono text-[11px] rounded-sm border uppercase ${
                    filterMode === f
                      ? "bg-ink text-white border-ink"
                      : "bg-sheet text-slateInk border-rule"
                  }`}
                >
                  {f}
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="divide-y divide-rule/70 max-h-[460px] overflow-y-auto">
          {suite === "main"
            ? mainRows.map((c) => {
                const open = expandedId === c.id;
                return (
                  <div key={c.id} className="p-3.5">
                    <div className="flex flex-wrap items-center justify-between gap-3">
                      <div className="flex items-center gap-2.5 min-w-0">
                        <span className="font-mono text-xs font-semibold text-ink w-11 shrink-0">
                          {c.id}
                        </span>
                        {c.gw ? (
                          c.gw.passed ? (
                            <CheckCircle2 className="w-4 h-4 text-emeraldSig shrink-0" />
                          ) : (
                            <XCircle className="w-4 h-4 text-vermilion shrink-0" />
                          )
                        ) : null}
                        <span className="text-[13px] text-ink truncate">
                          {c.question}
                        </span>
                      </div>

                      <div className="flex items-center gap-2 shrink-0">
                        {c.gw?.route && (
                          <span
                            className={`px-2 py-0.5 font-mono text-[10.5px] rounded-sm border ${
                              c.gw.route === "compiled"
                                ? "bg-emeraldWash text-emeraldSig border-emeraldSig/30"
                                : "bg-ochreWash text-ochre border-ochre/30"
                            }`}
                          >
                            {c.gw.route}
                          </span>
                        )}
                        <button
                          type="button"
                          onClick={() => onSendToWorkbench?.(c.question)}
                          className="inline-flex items-center gap-1 px-2 py-0.5 font-mono text-[11px] border border-rule rounded-sm bg-paper hover:bg-ink hover:text-white"
                        >
                          Run <ArrowUpRight className="w-3 h-3" />
                        </button>
                        <button
                          type="button"
                          onClick={() => setExpandedId(open ? null : c.id)}
                          className="p-1 border border-rule rounded-sm bg-paper"
                        >
                          {open ? (
                            <ChevronUp className="w-3.5 h-3.5" />
                          ) : (
                            <ChevronDown className="w-3.5 h-3.5" />
                          )}
                        </button>
                      </div>
                    </div>

                    {open && (
                      <div className="mt-3 pt-3 border-t border-rule/60 space-y-2.5">
                        {c.gw?.msg && (
                          <div className="font-mono text-[11.5px] text-slateInk">
                            Gateway verdict: {c.gw.msg}
                          </div>
                        )}
                        {c.bl && (
                          <div className="font-mono text-[11.5px] text-slateInk">
                            Baseline (post-fix): {c.bl.passed ? "PASSED" : "FAILED"} —{" "}
                            {c.bl.msg}
                          </div>
                        )}
                        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                          {c.expected_sql && (
                            <SqlWell
                              code={c.expected_sql}
                              label="GROUND TRUTH SQL"
                              maxHeight="max-h-48"
                            />
                          )}
                          {c.gw?.sql && (
                            <SqlWell
                              code={c.gw.sql}
                              label="GATEWAY GENERATED SQL"
                              maxHeight="max-h-48"
                            />
                          )}
                        </div>
                      </div>
                    )}
                  </div>
                );
              })
            : goldenRows.map((g) => (
                <div key={g.id} className="p-3.5 flex flex-wrap items-center justify-between gap-3">
                  <div className="flex items-center gap-2.5 min-w-0">
                    <span className="font-mono text-xs font-semibold text-ink w-10 shrink-0">
                      {g.id}
                    </span>
                    {g.res?.passed ? (
                      <CheckCircle2 className="w-4 h-4 text-emeraldSig shrink-0" />
                    ) : (
                      <XCircle className="w-4 h-4 text-vermilion shrink-0" />
                    )}
                    <div className="min-w-0">
                      <div className="text-[13px] text-ink truncate">
                        {g.question}
                      </div>
                      <div className="font-mono text-[11px] text-mutedInk">
                        kind: {g.kind} · {g.res?.msg || ""}
                      </div>
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => onSendToWorkbench?.(g.question)}
                    className="inline-flex items-center gap-1 px-2.5 py-1 font-mono text-[11px] border border-rule rounded-sm bg-paper hover:bg-ink hover:text-white"
                  >
                    Load <ArrowUpRight className="w-3 h-3" />
                  </button>
                </div>
              ))}
        </div>
      </div>

      {/* Live System Health & MCP Server Reference */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        <div className="border border-rule bg-sheet rounded-sm p-4 space-y-3">
          <div className="flex items-center gap-2 font-mono text-[11px] uppercase font-semibold text-ink border-b border-rule pb-2">
            <Activity className="w-4 h-4" />
            Runtime Health & Guardrail Configuration
          </div>
          <div className="grid grid-cols-2 gap-2.5 font-mono text-[12px]">
            <div className="p-2.5 bg-paper border border-rule rounded-sm">
              <div className="text-[10px] text-mutedInk uppercase">Status</div>
              <div className="font-semibold text-ink mt-0.5">{health?.status || "—"}</div>
            </div>
            <div className="p-2.5 bg-paper border border-rule rounded-sm">
              <div className="text-[10px] text-mutedInk uppercase">Active Path</div>
              <div className="font-semibold text-ink mt-0.5">{health?.path || "—"}</div>
            </div>
            <div className="p-2.5 bg-paper border border-rule rounded-sm">
              <div className="text-[10px] text-mutedInk uppercase">Langfuse OTel</div>
              <div className="font-semibold text-ink mt-0.5">
                {config?.langfuse_configured ? "Exporting OTLP" : "No-op (no keys)"}
              </div>
            </div>
            <div className="p-2.5 bg-paper border border-rule rounded-sm">
              <div className="text-[10px] text-mutedInk uppercase">Cost / Row Cap</div>
              <div className="font-semibold text-ink mt-0.5 tabular-nums">
                {config ? `${(config.max_bytes_billed / 1e9).toFixed(1)} GB / ${config.max_rows}` : "—"}
              </div>
            </div>
          </div>
        </div>

        <div className="border border-rule bg-sheet rounded-sm p-4 space-y-3">
          <div className="flex items-center gap-2 font-mono text-[11px] uppercase font-semibold text-ink border-b border-rule pb-2">
            <TerminalSquare className="w-4 h-4" />
            Layer 3 · MCP Server Exposure
          </div>
          <p className="text-[12.5px] text-slateInk">
            Exposes one read-only resource (<code className="font-mono">semantic://metrics_glossary</code>)
            and one governed execution tool (<code className="font-mono">query_semantic_metric</code>)
            over stdio transport for Claude Code / Cursor.
          </p>
          <SqlWell
            code={JSON.stringify(
              {
                mcpServers: {
                  "semantic-execution-gateway": {
                    command: "python",
                    args: ["-m", "mcp_server.server"],
                  },
                },
              },
              null,
              2
            )}
            label="MCP CLIENT CONFIG"
            language="json"
            maxHeight="max-h-40"
          />
        </div>
      </div>
    </div>
  );
}
