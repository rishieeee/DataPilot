import React, { useState } from "react";
import { FileCheck2, ChevronDown, ChevronUp, GitMerge, StickyNote } from "lucide-react";
import SqlWell from "./SqlWell.jsx";

export default function AuditReceipt({ audit, onOpenNote }) {
  const [showRaw, setShowRaw] = useState(false);
  if (!audit) return null;

  const routeBadge =
    audit.route_taken === "compiled"
      ? "bg-emeraldWash text-emeraldSig border-emeraldSig/30"
      : audit.route_taken === "fallback" || audit.route_taken === "legacy"
      ? "bg-ochreWash text-ochre border-ochre/30"
      : "bg-cobaltWash text-cobalt border-cobalt/30";

  return (
    <div className="border border-rule bg-sheet rounded-sm overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-2.5 bg-parchment/70 border-b border-rule">
        <div className="flex items-center gap-2.5">
          <FileCheck2 className="w-4 h-4 text-ink" />
          <span className="font-mono text-[11px] font-semibold uppercase tracking-[0.08em] text-ink">
            Audit Envelope · Proof Receipt
          </span>
          <span className={`px-2 py-0.5 text-[11px] font-mono border rounded-sm ${routeBadge}`}>
            route: {audit.route_taken}
          </span>
        </div>
        <div className="flex items-center gap-3 font-mono text-[11px] text-slateInk tabular-nums">
          <span>{Math.round(audit.latency_ms)} ms</span>
          <span className="text-ruleStrong">|</span>
          <span>id: {audit.audit_id.slice(0, 8)}</span>
          <button
            type="button"
            onClick={() => setShowRaw((v) => !v)}
            className="inline-flex items-center gap-1 px-2 py-0.5 border border-ruleStrong rounded-sm bg-sheet hover:bg-paper text-ink"
          >
            {showRaw ? <ChevronUp className="w-3 h-3" /> : <ChevronDown className="w-3 h-3" />}
            JSON
          </button>
        </div>
      </div>

      <div className="p-4 grid grid-cols-2 md:grid-cols-4 gap-4 text-[12.5px]">
        <div>
          <div className="font-mono text-[10px] uppercase tracking-wider text-mutedInk">
            Model Version
          </div>
          <div className="font-mono text-ink mt-0.5">{audit.model_version}</div>
        </div>
        <div>
          <div className="font-mono text-[10px] uppercase tracking-wider text-mutedInk">
            Semantic Model
          </div>
          <div className="font-mono text-ink mt-0.5">
            {audit.semantic_model_version ?? "n/a (non-compiled)"}
          </div>
        </div>
        <div>
          <div className="font-mono text-[10px] uppercase tracking-wider text-mutedInk">
            Layer 4 Cache Hit
          </div>
          <div className="font-mono text-ink mt-0.5">
            {audit.cache_hit === null || audit.cache_hit === undefined
              ? "n/a"
              : audit.cache_hit
              ? "true (SQLite WAL hit)"
              : "false (cold execution)"}
          </div>
        </div>
        <div>
          <div className="font-mono text-[10px] uppercase tracking-wider text-mutedInk">
            Full Audit UUID
          </div>
          <div className="font-mono text-[11px] text-slateInk truncate mt-0.5" title={audit.audit_id}>
            {audit.audit_id}
          </div>
        </div>
      </div>

      {(audit.proven_join_path !== null || audit.retrieved_note_ids !== null) && (
        <div className="px-4 pb-4 pt-1 flex flex-col gap-2.5 border-t border-rule/60 bg-paper/40">
          {audit.proven_join_path !== null && (
            <div className="flex flex-wrap items-center gap-2 pt-2">
              <span className="inline-flex items-center gap-1 font-mono text-[10px] uppercase tracking-wider text-mutedInk">
                <GitMerge className="w-3 h-3" /> Proven Join Path:
              </span>
              {audit.proven_join_path.length === 0 ? (
                <span className="font-mono text-[11px] text-slateInk">
                  Single base entity (no joins required)
                </span>
              ) : (
                audit.proven_join_path.map((edge, idx) => (
                  <span
                    key={idx}
                    className="px-2 py-0.5 bg-sheet border border-rule rounded-sm font-mono text-[11px] text-ink"
                  >
                    {edge}
                  </span>
                ))
              )}
            </div>
          )}

          {audit.retrieved_note_ids !== null && (
            <div className="flex flex-wrap items-center gap-1.5 pt-1">
              <span className="inline-flex items-center gap-1 font-mono text-[10px] uppercase tracking-wider text-mutedInk mr-1">
                <StickyNote className="w-3 h-3" /> Cited Support Notes:
              </span>
              {audit.retrieved_note_ids.length === 0 ? (
                <span className="font-mono text-[11px] text-slateInk">
                  Retrieval ran — 0 matching notes
                </span>
              ) : (
                audit.retrieved_note_ids.map((nid) => (
                  <button
                    key={nid}
                    type="button"
                    onClick={() => onOpenNote?.(nid)}
                    className="px-2 py-0.5 bg-cobaltWash border border-cobalt/30 rounded-sm font-mono text-[11px] text-cobalt hover:bg-cobalt hover:text-white transition-colors"
                  >
                    {nid}
                  </button>
                ))
              )}
            </div>
          )}
        </div>
      )}

      {showRaw && (
        <div className="p-3 border-t border-rule bg-parchment/40">
          <SqlWell
            code={JSON.stringify(audit, null, 2)}
            label="AUDIT ENVELOPE JSON"
            language="json"
            maxHeight="max-h-64"
          />
        </div>
      )}
    </div>
  );
}
