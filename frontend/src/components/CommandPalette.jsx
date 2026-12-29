import React, { useEffect } from "react";
import { Command } from "cmdk";
import {
  MessageSquareText,
  Database,
  SlidersHorizontal,
  BookOpen,
  WifiOff,
  Sparkles,
  Search,
  UploadCloud,
  Plug,
} from "lucide-react";

export default function CommandPalette({
  open,
  onOpenChange,
  datasets = [],
  databases = [],
  mcpServers = [],
  onSelectTab,
  onSelectSource,
  aiMode,
  onChangeAiMode,
}) {
  useEffect(() => {
    const down = (e) => {
      if (e.key === "k" && (e.metaKey || e.ctrlKey)) {
        e.preventDefault();
        onOpenChange(!open);
      } else if (e.key === "Escape" && open) {
        onOpenChange(false);
      }
    };
    document.addEventListener("keydown", down);
    return () => document.removeEventListener("keydown", down);
  }, [open, onOpenChange]);

  if (!open) return null;

  const run = (fn) => {
    fn();
    onOpenChange(false);
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center pt-[14vh] px-4 bg-ink/35 backdrop-blur-[2px]"
      onClick={() => onOpenChange(false)}
    >
      <div
        className="w-full max-w-xl bg-sheet border border-ink rounded-sm shadow-2xl overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        <Command label="Command Menu" className="w-full">
          <div className="flex items-center gap-2.5 px-4 py-3 border-b border-rule bg-paper">
            <Search className="w-4 h-4 text-mutedInk shrink-0" />
            <Command.Input
              autoFocus
              placeholder="Jump to workspace, data source, database, or toggle offline mode..."
              className="w-full bg-transparent text-[13.5px] text-ink placeholder:text-mutedInk focus:outline-none"
            />
            <kbd className="px-1.5 py-0.5 text-[10px] font-mono bg-sheet border border-rule rounded-sm text-mutedInk">
              ESC
            </kbd>
          </div>

          <Command.List className="max-h-80 overflow-y-auto p-2 space-y-2">
            <Command.Empty className="py-8 text-center text-[13px] text-mutedInk">
              No matching commands or data sources.
            </Command.Empty>

            <Command.Group
              heading="Workspaces & Actions"
              className="text-[10.5px] font-mono uppercase tracking-wider text-mutedInk px-2 py-1"
            >
              <Command.Item
                onSelect={() => run(() => onSelectTab("ask"))}
                className="flex items-center gap-2.5 px-2.5 py-2 rounded-sm text-[13px] text-ink cursor-pointer aria-selected:bg-parchment"
              >
                <MessageSquareText className="w-4 h-4 text-slateInk" />
                <span>Go to Ask &amp; Insights</span>
              </Command.Item>
              <Command.Item
                onSelect={() => run(() => onSelectTab("sources"))}
                className="flex items-center gap-2.5 px-2.5 py-2 rounded-sm text-[13px] text-ink cursor-pointer aria-selected:bg-parchment"
              >
                <UploadCloud className="w-4 h-4 text-slateInk" />
                <span>Upload File / Connect Database / MCP Server</span>
              </Command.Item>
              <Command.Item
                onSelect={() => run(() => onSelectTab("settings"))}
                className="flex items-center gap-2.5 px-2.5 py-2 rounded-sm text-[13px] text-ink cursor-pointer aria-selected:bg-parchment"
              >
                <SlidersHorizontal className="w-4 h-4 text-slateInk" />
                <span>Safety, Offline Mode &amp; LLM Failover Chain</span>
              </Command.Item>
              <Command.Item
                onSelect={() => run(() => onSelectTab("guide"))}
                className="flex items-center gap-2.5 px-2.5 py-2 rounded-sm text-[13px] text-ink cursor-pointer aria-selected:bg-parchment"
              >
                <BookOpen className="w-4 h-4 text-slateInk" />
                <span>Open DataPilot Project Guide</span>
              </Command.Item>
              <Command.Item
                onSelect={() =>
                  run(() =>
                    onChangeAiMode(aiMode === "offline" ? "auto" : "offline")
                  )
                }
                className="flex items-center gap-2.5 px-2.5 py-2 rounded-sm text-[13px] text-ink cursor-pointer aria-selected:bg-parchment"
              >
                {aiMode === "offline" ? (
                  <Sparkles className="w-4 h-4 text-emeraldSig" />
                ) : (
                  <WifiOff className="w-4 h-4 text-ochre" />
                )}
                <span>
                  Switch to{" "}
                  {aiMode === "offline"
                    ? "Auto Mode (LLM + Offline Fallback)"
                    : "Offline Only Mode (No LLM)"}
                </span>
              </Command.Item>
            </Command.Group>

            {(datasets.length > 0 || databases.length > 0 || mcpServers.length > 0) && (
              <Command.Group
                heading="Switch Active Data Source"
                className="text-[10.5px] font-mono uppercase tracking-wider text-mutedInk px-2 py-1"
              >
                {datasets.map((d) => (
                  <Command.Item
                    key={d.dataset_id}
                    onSelect={() =>
                      run(() => {
                        onSelectSource(`dataset:${d.dataset_id}`);
                        onSelectTab("ask");
                      })
                    }
                    className="flex items-center justify-between px-2.5 py-2 rounded-sm text-[13px] text-ink cursor-pointer aria-selected:bg-parchment"
                  >
                    <span className="flex items-center gap-2">
                      <Database className="w-3.5 h-3.5 text-emeraldSig" />
                      {d.name}
                    </span>
                    <span className="font-mono text-[10.5px] text-mutedInk">
                      {d.source_type.toUpperCase()} · {d.total_rows.toLocaleString()} rows
                    </span>
                  </Command.Item>
                ))}
                {databases.map((db) => (
                  <Command.Item
                    key={db.conn_id}
                    onSelect={() =>
                      run(() => {
                        onSelectSource(`database:${db.conn_id}`);
                        onSelectTab("ask");
                      })
                    }
                    className="flex items-center justify-between px-2.5 py-2 rounded-sm text-[13px] text-ink cursor-pointer aria-selected:bg-parchment"
                  >
                    <span className="flex items-center gap-2">
                      <Database className="w-3.5 h-3.5 text-cobalt" />
                      {db.name}
                    </span>
                    <span className="font-mono text-[10.5px] text-mutedInk">
                      {db.db_type.toUpperCase()}
                    </span>
                  </Command.Item>
                ))}
                {mcpServers.map((m) => (
                  <Command.Item
                    key={m.server_id}
                    onSelect={() =>
                      run(() => {
                        onSelectSource(`mcp:${m.server_id}`);
                        onSelectTab("ask");
                      })
                    }
                    className="flex items-center justify-between px-2.5 py-2 rounded-sm text-[13px] text-ink cursor-pointer aria-selected:bg-parchment"
                  >
                    <span className="flex items-center gap-2">
                      <Plug className="w-3.5 h-3.5 text-ochre" />
                      {m.name}
                    </span>
                    <span className="font-mono text-[10.5px] text-mutedInk">
                      MCP · {(m.tools || []).length} tools
                    </span>
                  </Command.Item>
                ))}
              </Command.Group>
            )}
          </Command.List>
        </Command>
      </div>
    </div>
  );
}
