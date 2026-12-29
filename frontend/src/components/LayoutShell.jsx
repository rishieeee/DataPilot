import React, { useState } from "react";
import { motion } from "framer-motion";
import {
  MessageSquareText,
  Database,
  SlidersHorizontal,
  BookOpen,
  Menu,
  X,
  Search,
} from "lucide-react";

const NAV_ITEMS = [
  {
    id: "ask",
    label: "Ask & Insights",
    sub: "Natural Language · SQL · Charts",
    Icon: MessageSquareText,
  },
  {
    id: "sources",
    label: "Data, DBs & MCP",
    sub: "Files · MongoDB · SQL · MCP",
    Icon: Database,
  },
  {
    id: "settings",
    label: "Safety & Setup",
    sub: "Offline · LLM Failover · MCP",
    Icon: SlidersHorizontal,
  },
  {
    id: "guide",
    label: "Project Guide",
    sub: "What · How · Steps to Use",
    Icon: BookOpen,
  },
];

function StatusDot({ ok, warn }) {
  const cls = ok ? "bg-emeraldSig" : warn ? "bg-ochre" : "bg-vermilion";
  return <span className={`inline-block w-2 h-2 rounded-full ${cls}`} />;
}

export default function LayoutShell({
  activeTab,
  onSelectTab,
  onOpenPalette,
  health,
  config,
  aiMode,
  sourceCount,
  children,
}) {
  const [mobileOpen, setMobileOpen] = useState(false);

  const railBody = (
    <div className="flex flex-col h-full bg-parchment border-r border-rule select-none">
      <div className="px-5 pt-5 pb-4 border-b border-rule">
        <div className="font-mono text-[10px] uppercase tracking-[0.14em] text-mutedInk">
          Governed Analytics
        </div>
        <h1 className="font-serif text-[23px] font-semibold text-ink leading-tight mt-0.5">
          DataPilot
        </h1>
        <button
          type="button"
          onClick={onOpenPalette}
          className="mt-3 w-full px-2.5 py-1.5 bg-sheet border border-rule rounded-sm flex items-center justify-between text-[11.5px] text-slateInk hover:border-ink transition-colors"
        >
          <span className="inline-flex items-center gap-1.5">
            <Search className="w-3.5 h-3.5 text-mutedInk" />
            Quick jump...
          </span>
          <kbd className="px-1.5 py-0.2 font-mono text-[10px] bg-paper border border-rule rounded-sm text-mutedInk">
            Ctrl+K
          </kbd>
        </button>
      </div>

      <nav className="flex-1 p-3 space-y-1.5 overflow-y-auto">
        {NAV_ITEMS.map(({ id, label, sub, Icon }) => {
          const active = activeTab === id;
          return (
            <button
              key={id}
              type="button"
              onClick={() => {
                onSelectTab(id);
                setMobileOpen(false);
              }}
              className={`relative w-full text-left px-3 py-2.5 rounded-sm border transition-colors flex items-start gap-3 ${
                active
                  ? "bg-sheet border-ink text-ink shadow-[0_1px_2px_rgba(20,22,25,0.06)]"
                  : "border-transparent text-slateInk hover:bg-paper/70 hover:text-ink"
              }`}
            >
              {active && (
                <motion.span
                  layoutId="activeNavIndicator"
                  className="absolute left-0 top-1 bottom-1 w-[3px] bg-ink rounded-r-sm"
                  transition={{ type: "spring", stiffness: 450, damping: 35 }}
                />
              )}
              <Icon
                className={`w-4 h-4 mt-0.5 shrink-0 ${
                  active ? "text-ink" : "text-mutedInk"
                }`}
              />
              <div>
                <div className={`text-[13px] leading-tight ${active ? "font-semibold" : "font-medium"}`}>
                  {label}
                </div>
                <div className="font-mono text-[10.5px] text-mutedInk mt-0.5">
                  {sub}
                </div>
              </div>
            </button>
          );
        })}
      </nav>

      <div className="p-4 border-t border-rule bg-paper/65 space-y-2 text-[11px] font-mono">
        <div className="flex items-center justify-between text-slateInk">
          <span className="uppercase tracking-wider text-[10px]">Engine Readiness</span>
          <span className="inline-flex items-center gap-1.5 text-ink font-medium">
            <StatusDot ok={aiMode === "offline" || health?.llm === "ok"} warn />
            {aiMode === "offline"
              ? "offline ready"
              : health?.llm === "ok"
              ? "llm + offline"
              : "offline fallback"}
          </span>
        </div>
        <div className="grid grid-cols-2 gap-1.5 text-[10.5px]">
          <div className="px-2 py-1 bg-sheet border border-rule rounded-sm flex items-center justify-between">
            <span className="text-mutedInk">LLM</span>
            <StatusDot ok={health?.llm === "ok"} warn />
          </div>
          <div className="px-2 py-1 bg-sheet border border-rule rounded-sm flex items-center justify-between">
            <span className="text-mutedInk">BQ</span>
            <StatusDot ok={health?.bigquery === "ok"} warn />
          </div>
        </div>
        {config && (
          <div className="pt-1 text-[10.5px] text-mutedInk flex justify-between tabular-nums">
            <span>{sourceCount} source(s)</span>
            <span>Max {config.max_rows} rows</span>
          </div>
        )}
      </div>
    </div>
  );

  return (
    <div className="min-h-screen flex flex-col lg:flex-row bg-paper text-ink">
      <div className="lg:hidden flex items-center justify-between px-4 py-3 bg-parchment border-b border-rule sticky top-0 z-30">
        <span className="font-serif text-lg font-semibold text-ink">DataPilot</span>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={onOpenPalette}
            className="px-2 py-1 font-mono text-[11px] border border-rule rounded-sm bg-sheet"
          >
            Ctrl+K
          </button>
          <button
            type="button"
            onClick={() => setMobileOpen((v) => !v)}
            className="p-1.5 border border-rule rounded-sm bg-sheet"
          >
            {mobileOpen ? <X className="w-4 h-4" /> : <Menu className="w-4 h-4" />}
          </button>
        </div>
      </div>

      {mobileOpen && (
        <div className="lg:hidden fixed inset-0 z-40 flex">
          <div className="w-64 h-full shadow-xl">{railBody}</div>
          <div className="flex-1 bg-ink/30" onClick={() => setMobileOpen(false)} />
        </div>
      )}

      <aside className="hidden lg:block w-64 shrink-0 sticky top-0 h-screen">
        {railBody}
      </aside>

      <main className="flex-1 min-w-0">
        <div className="max-w-6xl mx-auto px-4 sm:px-8 py-6 sm:py-8">
          {children}
        </div>
      </main>
    </div>
  );
}
