import React from "react";
import {
  CheckCircle2,
  ShieldAlert,
  Ban,
  Zap,
  GitBranch,
  Minus,
  AlertTriangle,
} from "lucide-react";

const STATUS_STYLE = {
  passed: {
    border: "border-emeraldSig/40 bg-emeraldWash/60",
    text: "text-emeraldSig",
    tag: "PASS",
    Icon: CheckCircle2,
  },
  hit: {
    border: "border-cobalt/40 bg-cobaltWash/70",
    text: "text-cobalt",
    tag: "CACHE HIT",
    Icon: Zap,
  },
  miss: {
    border: "border-rule bg-parchment/60",
    text: "text-slateInk",
    tag: "MISS",
    Icon: Minus,
  },
  fallback: {
    border: "border-ochre/40 bg-ochreWash/70",
    text: "text-ochre",
    tag: "FALLBACK",
    Icon: GitBranch,
  },
  blocked: {
    border: "border-vermilion/50 bg-vermilionWash/80",
    text: "text-vermilion",
    tag: "BLOCKED",
    Icon: Ban,
  },
  denied: {
    border: "border-vermilion/50 bg-vermilionWash/80",
    text: "text-vermilion",
    tag: "DENIED",
    Icon: ShieldAlert,
  },
  error: {
    border: "border-vermilion/50 bg-vermilionWash/80",
    text: "text-vermilion",
    tag: "ERROR",
    Icon: AlertTriangle,
  },
  skipped: {
    border: "border-rule/70 bg-paper/70 opacity-65",
    text: "text-mutedInk",
    tag: "SKIP",
    Icon: Minus,
  },
};

export default function PipelineRail({ stages = [] }) {
  if (!stages.length) return null;

  return (
    <div className="border border-rule bg-sheet rounded-sm p-3.5">
      <div className="flex items-center justify-between mb-2.5">
        <span className="font-mono text-[11px] uppercase tracking-[0.08em] text-slateInk font-medium">
          Deterministic Pipeline Execution Rail
        </span>
        <span className="font-mono text-[11px] text-mutedInk tabular-nums">
          {stages.length} gates inspected
        </span>
      </div>
      <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-8 gap-2">
        {stages.map((st, idx) => {
          const style = STATUS_STYLE[st.status] || STATUS_STYLE.skipped;
          const Icon = style.Icon;
          return (
            <div
              key={`${st.id}-${idx}`}
              title={st.detail || st.status}
              className={`border rounded-sm px-2.5 py-2 flex flex-col justify-between min-h-[68px] ${style.border}`}
            >
              <div className="flex items-center justify-between gap-1">
                <span className="font-mono text-[10px] text-mutedInk tabular-nums">
                  0{idx + 1}
                </span>
                <span className={`inline-flex items-center gap-1 font-mono text-[10px] font-semibold ${style.text}`}>
                  <Icon className="w-3 h-3" />
                  {style.tag}
                </span>
              </div>
              <div className="mt-1.5">
                <div className="text-[12px] font-semibold text-ink leading-tight">
                  {st.label}
                </div>
                {st.detail && (
                  <div className="text-[11px] text-slateInk truncate mt-0.5 font-mono" title={st.detail}>
                    {st.detail}
                  </div>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
