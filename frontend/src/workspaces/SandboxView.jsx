import React, { useEffect, useState } from "react";
import { ShieldCheck, ShieldAlert, Play, Gauge, MinusCircle } from "lucide-react";
import { api } from "../api/client.js";
import SqlWell from "../components/SqlWell.jsx";

const CHECK_LABELS = {
  single_statement_select_only: {
    title: "1. Single Statement & SELECT-Only AST",
    desc: "Parses via sqlglot AST; blocks stacked queries and DML/DDL hidden in CTEs or subqueries.",
  },
  table_allowlist: {
    title: "2. Dataset & Table Allowlist",
    desc: "Verifies every referenced table is inside allowed_datasets and blocks INFORMATION_SCHEMA.",
  },
  column_validation: {
    title: "3. Strict Column Validation",
    desc: "Rejects hallucinated or ambiguous columns against the introspected BigQuery schema.",
  },
  row_limit: {
    title: "4. Explicit LIMIT Enforcement",
    desc: "Requires an explicit LIMIT clause (never silently rewrites aggregate semantics).",
  },
};

export default function SandboxView() {
  const [examples, setExamples] = useState([]);
  const [selectedId, setSelectedId] = useState("");
  const [sql, setSql] = useState(
    "SELECT p.category, SUM(oi.sale_price) AS revenue\nFROM `bigquery-public-data.thelook_ecommerce.order_items` oi\nJOIN `bigquery-public-data.thelook_ecommerce.products` p ON p.id = oi.product_id\nGROUP BY p.category ORDER BY revenue DESC LIMIT 5"
  );
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    api
      .getSandboxExamples()
      .then((d) => {
        setExamples(d.examples || []);
        if (d.examples?.length) {
          setSelectedId(d.examples[0].id);
          setSql(d.examples[0].sql);
        }
      })
      .catch(() => {});
  }, []);

  const runCheck = async (targetSql = sql) => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.checkSandbox(targetSql);
      setResult(res);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  const ceiling = result?.cost?.ceiling_bytes || 1_000_000_000;
  const scanned = result?.cost?.estimated_bytes_scanned;

  return (
    <div className="space-y-6">
      <div className="border-b border-rule pb-4">
        <div className="font-mono text-[11px] uppercase tracking-[0.1em] text-mutedInk">
          Workspace 02 · Zero-LLM Deterministic Safety
        </div>
        <h2 className="font-serif text-3xl font-semibold text-ink mt-1">
          Guardrail & Cost Sandbox
        </h2>
        <p className="text-[13.5px] text-slateInk mt-1 max-w-2xl">
          Every check below inspects raw SQL text with <code className="font-mono">sqlglot</code>{" "}
          and BigQuery&apos;s dry-run API. No LLM or API quota is spent — these
          rules hold whether SQL came from a model, a user, or a bug.
        </p>
      </div>

      {/* Canonical Examples Strip */}
      <div className="border border-rule bg-sheet rounded-sm p-4 space-y-3">
        <div className="font-mono text-[10.5px] uppercase tracking-wider text-mutedInk">
          Canonical Test Cases (from Guardrail Spec)
        </div>
        <div className="flex flex-wrap gap-2">
          {examples.map((ex) => {
            const active = selectedId === ex.id;
            const badgeColor =
              ex.category === "pass"
                ? "text-emeraldSig bg-emeraldWash border-emeraldSig/30"
                : ex.category === "cost"
                ? "text-ochre bg-ochreWash border-ochre/30"
                : "text-vermilion bg-vermilionWash border-vermilion/30";
            return (
              <button
                key={ex.id}
                type="button"
                onClick={() => {
                  setSelectedId(ex.id);
                  setSql(ex.sql);
                  setResult(null);
                }}
                className={`px-3 py-1.5 rounded-sm border text-left text-[12px] transition-colors flex items-center gap-2 ${
                  active
                    ? "bg-ink text-white border-ink"
                    : "bg-paper text-ink border-rule hover:border-ink"
                }`}
              >
                <span
                  className={`px-1.5 py-0.2 font-mono text-[10px] uppercase rounded-sm border ${
                    active ? "bg-white/15 text-white border-white/30" : badgeColor
                  }`}
                >
                  {ex.category}
                </span>
                <span>{ex.label}</span>
              </button>
            );
          })}
        </div>

        <div className="pt-2 space-y-2">
          <div className="flex items-center justify-between">
            <label className="font-mono text-[11px] uppercase tracking-wider text-slateInk">
              Candidate SQL Input
            </label>
            <button
              type="button"
              onClick={() => runCheck()}
              disabled={loading || !sql.trim()}
              className="inline-flex items-center gap-2 px-4 py-1.5 bg-ink text-white font-mono text-[12px] rounded-sm hover:bg-[#272B31] disabled:opacity-50"
            >
              <Play className="w-3.5 h-3.5" />
              {loading ? "Inspecting AST & Dry-Run..." : "Run 4+1 Guardrails"}
            </button>
          </div>
          <textarea
            rows={6}
            value={sql}
            onChange={(e) => setSql(e.target.value)}
            spellCheck={false}
            className="w-full p-3.5 font-mono text-[13px] bg-codeWell text-codeInk border border-[#2B303B] rounded-sm focus:outline-none focus:border-slateInk"
          />
        </div>
      </div>

      {error && (
        <div className="border border-vermilion bg-vermilionWash px-4 py-3 rounded-sm text-[13px] text-vermilion">
          {error}
        </div>
      )}

      {result && (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
          {/* 4 Static AST Checks */}
          <div className="lg:col-span-2 border border-rule bg-sheet rounded-sm overflow-hidden">
            <div className="px-4 py-3 bg-parchment/60 border-b border-rule flex items-center justify-between">
              <span className="font-mono text-[11px] uppercase tracking-[0.08em] font-semibold text-ink">
                Static AST Checks (sqlglot)
              </span>
              <span
                className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-sm font-mono text-[11px] font-semibold border ${
                  result.passed
                    ? "bg-emeraldWash text-emeraldSig border-emeraldSig/30"
                    : "bg-vermilionWash text-vermilion border-vermilion/30"
                }`}
              >
                {result.passed ? (
                  <ShieldCheck className="w-3.5 h-3.5" />
                ) : (
                  <ShieldAlert className="w-3.5 h-3.5" />
                )}
                {result.passed ? "ALL CHECKS PASSED" : "BLOCKED"}
              </span>
            </div>

            <div className="divide-y divide-rule/70">
              {result.checks_matrix.map((chk) => {
                const meta = CHECK_LABELS[chk.name] || { title: chk.name, desc: "" };
                const statusBadge =
                  chk.status === "passed"
                    ? "bg-emeraldWash text-emeraldSig border-emeraldSig/30"
                    : chk.status === "failed"
                    ? "bg-vermilionWash text-vermilion border-vermilion/30"
                    : "bg-paper text-mutedInk border-rule";
                return (
                  <div key={chk.name} className="p-4 flex items-start justify-between gap-4">
                    <div>
                      <div className="text-[13.5px] font-semibold text-ink">
                        {meta.title}
                      </div>
                      <div className="text-[12px] text-slateInk mt-0.5">
                        {meta.desc}
                      </div>
                      {chk.messages?.length > 0 && (
                        <ul className="mt-2 space-y-1">
                          {chk.messages.map((m, idx) => (
                            <li
                              key={idx}
                              className={`text-[12px] font-mono px-2.5 py-1 rounded-sm border ${
                                chk.status === "failed"
                                  ? "bg-vermilionWash/60 text-vermilion border-vermilion/30"
                                  : "bg-paper text-mutedInk border-rule"
                              }`}
                            >
                              {m}
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                    <span
                      className={`px-2 py-0.5 font-mono text-[10.5px] uppercase border rounded-sm shrink-0 ${statusBadge}`}
                    >
                      {chk.status}
                    </span>
                  </div>
                );
              })}
            </div>
          </div>

          {/* Cost Ceiling Card */}
          <div className="border border-rule bg-sheet rounded-sm p-4 space-y-4 h-fit">
            <div className="flex items-center justify-between border-b border-rule pb-2.5">
              <span className="font-mono text-[11px] uppercase tracking-[0.08em] font-semibold text-ink">
                5. BigQuery Dry-Run Ceiling
              </span>
              <Gauge className="w-4 h-4 text-slateInk" />
            </div>

            {result.cost.status === "skipped" ? (
              <div className="p-3 bg-paper border border-rule rounded-sm text-[12.5px] text-slateInk flex items-start gap-2">
                <MinusCircle className="w-4 h-4 shrink-0 mt-0.5 text-mutedInk" />
                <span>
                  Skipped because static AST guardrails rejected this SQL before
                  spending a BigQuery dry-run API call.
                </span>
              </div>
            ) : result.cost.status === "error" ? (
              <div className="p-3 bg-ochreWash border border-ochre/30 rounded-sm text-[12.5px] text-ochre space-y-1">
                <div className="font-mono text-[11px] font-semibold uppercase">
                  Dry-Run Raised Exception
                </div>
                <div className="font-mono text-[11.5px] break-all">
                  {result.cost.error}
                </div>
              </div>
            ) : (
              <div className="space-y-3">
                <div className="grid grid-cols-2 gap-3">
                  <div className="p-3 bg-paper border border-rule rounded-sm">
                    <div className="font-mono text-[10px] uppercase text-mutedInk">
                      Would Scan
                    </div>
                    <div className="font-mono text-xl font-semibold text-ink tabular-nums mt-0.5">
                      {(scanned / 1e9).toFixed(3)} GB
                    </div>
                    <div className="font-mono text-[10.5px] text-slateInk tabular-nums">
                      {scanned.toLocaleString()} B
                    </div>
                  </div>
                  <div className="p-3 bg-paper border border-rule rounded-sm">
                    <div className="font-mono text-[10px] uppercase text-mutedInk">
                      Ceiling
                    </div>
                    <div className="font-mono text-xl font-semibold text-ink tabular-nums mt-0.5">
                      {(ceiling / 1e9).toFixed(2)} GB
                    </div>
                    <div className="font-mono text-[10.5px] text-slateInk">
                      max_bytes_billed
                    </div>
                  </div>
                </div>

                <div className="h-2.5 bg-parchment border border-rule rounded-sm overflow-hidden">
                  <div
                    className={`h-full ${
                      result.cost.status === "ok" ? "bg-emeraldSig" : "bg-vermilion"
                    }`}
                    style={{
                      width: `${Math.min(100, Math.max(2, (scanned / ceiling) * 100))}%`,
                    }}
                  />
                </div>

                <div
                  className={`px-3 py-2 rounded-sm border font-mono text-[12px] font-medium ${
                    result.cost.status === "ok"
                      ? "bg-emeraldWash text-emeraldSig border-emeraldSig/30"
                      : "bg-vermilionWash text-vermilion border-vermilion/30"
                  }`}
                >
                  {result.cost.status === "ok"
                    ? "UNDER CEILING — ALLOWED TO EXECUTE"
                    : "OVER CEILING — BLOCKED"}
                </div>

                {result.cost.retry_hint && (
                  <p className="text-[12px] text-slateInk bg-paper p-2.5 border border-rule rounded-sm">
                    <span className="font-mono font-semibold text-ink">Retry hint: </span>
                    {result.cost.retry_hint}
                  </p>
                )}
              </div>
            )}

            <SqlWell
              code={JSON.stringify(result.report, null, 2)}
              label="RAW GUARDRAIL REPORT"
              language="json"
              maxHeight="max-h-48"
            />
          </div>
        </div>
      )}
    </div>
  );
}
