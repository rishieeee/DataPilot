import React, { useEffect, useState } from "react";
import { ShieldCheck, WifiOff, TerminalSquare, Layers, BookMarked, Plus, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { api } from "../api/client.js";
import SqlWell from "../components/SqlWell.jsx";

export default function SettingsView({ health, config, aiMode, onChangeAiMode, datasets = [], databases = [] }) {
  const providers = config?.llm_providers || [];
  const aliasSources = [
    ...databases.map((d) => ({ id: d.conn_id, label: `${d.db_type.toUpperCase()}: ${d.name}` })),
    ...datasets.map((d) => ({ id: d.dataset_id, label: `File: ${d.name}` })),
  ];
  const [selectedSrcId, setSelectedSrcId] = useState(aliasSources[0]?.id || "");
  const [aliases, setAliases] = useState({});
  const [newTerm, setNewTerm] = useState("");
  const [newExpr, setNewExpr] = useState("");
  const [savingAliases, setSavingAliases] = useState(false);

  useEffect(() => {
    if (!selectedSrcId && aliasSources[0]?.id) {
      setSelectedSrcId(aliasSources[0].id);
    }
  }, [aliasSources.length, selectedSrcId]);

  useEffect(() => {
    if (!selectedSrcId) {
      setAliases({});
      return;
    }
    api.getOfflineAliases(selectedSrcId)
      .then((res) => setAliases(res.aliases || {}))
      .catch(() => setAliases({}));
  }, [selectedSrcId]);

  const persistAliases = async (nextMap) => {
    if (!selectedSrcId) return;
    setSavingAliases(true);
    try {
      const res = await api.saveOfflineAliases(selectedSrcId, nextMap);
      setAliases(res.aliases || {});
      toast.success("Offline aliases saved");
    } catch (err) {
      toast.error(err.message);
    } finally {
      setSavingAliases(false);
    }
  };

  const handleAddAlias = async (e) => {
    e.preventDefault();
    const term = newTerm.trim().toLowerCase();
    const expr = newExpr.trim();
    if (!term || !expr) return;
    await persistAliases({ ...aliases, [term]: expr });
    setNewTerm("");
    setNewExpr("");
  };

  const handleDeleteAlias = async (term) => {
    const next = { ...aliases };
    delete next[term];
    await persistAliases(next);
  };

  return (
    <div className="space-y-6">
      <div className="border-b border-rule pb-4">
        <h2 className="font-serif text-3xl font-semibold text-ink">
          Safety, Offline Mode &amp; LLM Failover
        </h2>
        <p className="text-[13.5px] text-slateInk mt-1">
          Configure offline execution, inspect multi-provider LLM failover order,
          and copy MCP server configs to query your databases from external clients.
        </p>
      </div>

      {/* LLM Failover Chain */}
      <div className="border border-rule bg-sheet rounded-sm p-5 space-y-3">
        <div className="flex items-center justify-between border-b border-rule pb-2">
          <div className="flex items-center gap-2 font-mono text-[11px] uppercase font-semibold text-ink">
            <Layers className="w-4 h-4" />
            Multi-Provider LLM Failover Chain
          </div>
          <span className="font-mono text-[11px] text-mutedInk">
            Configured in .env via LLM_PROVIDER_ORDER
          </span>
        </div>
        <p className="text-[13px] text-slateInk">
          When the active provider hits rate limits (<code className="font-mono">429</code>),
          exhausted credits (<code className="font-mono">402</code>), or outages,
          requests automatically fail over to the next configured provider in priority order:
        </p>
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-2.5">
          {providers.map((p, idx) => {
            const badge =
              p.status === "ready"
                ? "bg-emeraldWash text-emeraldSig border-emeraldSig/30"
                : p.status === "cooldown"
                ? "bg-ochreWash text-ochre border-ochre/30"
                : "bg-paper text-mutedInk border-rule";
            return (
              <div key={p.provider} className="p-3 bg-paper border border-rule rounded-sm space-y-1">
                <div className="flex items-center justify-between">
                  <span className="font-mono text-[10px] text-mutedInk">0{idx + 1}</span>
                  <span className={`px-1.5 py-0.2 font-mono text-[10px] uppercase border rounded-sm ${badge}`}>
                    {p.status}
                  </span>
                </div>
                <div className="text-[13px] font-semibold text-ink">{p.label}</div>
                <div className="font-mono text-[10.5px] text-slateInk truncate" title={p.model}>
                  {p.model}
                </div>
              </div>
            );
          })}
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
        <div className="border border-rule bg-sheet rounded-sm p-5 space-y-3">
          <div className="flex items-center gap-2 font-mono text-[11px] uppercase font-semibold text-ink border-b border-rule pb-2">
            <WifiOff className="w-4 h-4" />
            Offline &amp; LLM Mode
          </div>
          <p className="text-[13px] text-slateInk">
            In <strong>Auto</strong> mode, the app tries the LLM failover chain
            and automatically falls back to the deterministic offline NL-to-SQL
            engine if all providers are exhausted. Choose <strong>Offline Only</strong>{" "}
            to disable all external LLM API calls.
          </p>
          <div className="flex gap-2">
            {[
              { id: "auto", label: "Auto (LLM + Offline Fallback)" },
              { id: "offline", label: "Offline Only (No LLM)" },
            ].map((m) => (
              <button
                key={m.id}
                type="button"
                onClick={() => onChangeAiMode(m.id)}
                className={`px-3 py-1.5 font-mono text-[11.5px] rounded-sm border ${
                  aiMode === m.id
                    ? "bg-ink text-white border-ink"
                    : "bg-paper text-ink border-rule"
                }`}
              >
                {m.label}
              </button>
            ))}
          </div>
        </div>

        <div className="border border-rule bg-sheet rounded-sm p-5 space-y-3">
          <div className="flex items-center gap-2 font-mono text-[11px] uppercase font-semibold text-ink border-b border-rule pb-2">
            <ShieldCheck className="w-4 h-4 text-emeraldSig" />
            Enforced Read-Only Guardrails
          </div>
          <div className="grid grid-cols-2 gap-2.5 font-mono text-[12px]">
            <div className="p-2.5 bg-paper border border-rule rounded-sm">
              <div className="text-[10px] text-mutedInk uppercase">SQL Safety</div>
              <div className="font-semibold text-ink mt-0.5">SELECT-only AST</div>
            </div>
            <div className="p-2.5 bg-paper border border-rule rounded-sm">
              <div className="text-[10px] text-mutedInk uppercase">Row Cap</div>
              <div className="font-semibold text-ink mt-0.5 tabular-nums">
                {config?.max_rows ?? 500} rows
              </div>
            </div>
            <div className="p-2.5 bg-paper border border-rule rounded-sm">
              <div className="text-[10px] text-mutedInk uppercase">BigQuery Cap</div>
              <div className="font-semibold text-ink mt-0.5 tabular-nums">
                {config ? `${(config.max_bytes_billed / 1e9).toFixed(1)} GB` : "1.0 GB"}
              </div>
            </div>
            <div className="p-2.5 bg-paper border border-rule rounded-sm">
              <div className="text-[10px] text-mutedInk uppercase">LLM / BQ</div>
              <div className="font-semibold text-ink mt-0.5">
                {health?.llm || "—"} / {health?.bigquery || "—"}
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* Offline Domain Aliases */}
      <div className="border border-rule bg-sheet rounded-sm p-5 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-rule pb-2">
          <div className="flex items-center gap-2 font-mono text-[11px] uppercase font-semibold text-ink">
            <BookMarked className="w-4 h-4" />
            Offline Domain Aliases (No LLM)
          </div>
          <span className="font-mono text-[11px] text-mutedInk">
            Saved locally in data/offline_aliases.json
          </span>
        </div>
        <p className="text-[13px] text-slateInk">
          Teach Offline mode your business terms with strict, safe predicates (for example,{" "}
          <code className="font-mono">active</code> &rarr; <code className="font-mono">status = 1</code>{" "}
          or <code className="font-mono">vip</code> &rarr; <code className="font-mono">tier = &apos;Gold&apos;</code>).
        </p>
        {aliasSources.length === 0 ? (
          <p className="text-[12.5px] font-mono text-mutedInk">
            Upload a file or connect a database first to configure aliases.
          </p>
        ) : (
          <div className="space-y-3">
            <select
              value={selectedSrcId}
              onChange={(e) => setSelectedSrcId(e.target.value)}
              className="w-full sm:w-80 px-2.5 py-1.5 bg-paper border border-ruleStrong rounded-sm font-mono text-[12px] text-ink"
            >
              {aliasSources.map((s) => (
                <option key={s.id} value={s.id}>{s.label}</option>
              ))}
            </select>

            <form onSubmit={handleAddAlias} className="grid grid-cols-1 sm:grid-cols-12 gap-2">
              <input
                type="text"
                value={newTerm}
                onChange={(e) => setNewTerm(e.target.value)}
                placeholder="Term (e.g. active)"
                className="sm:col-span-4 px-2.5 py-1.5 bg-paper border border-ruleStrong rounded-sm font-mono text-[12px] text-ink"
              />
              <input
                type="text"
                value={newExpr}
                onChange={(e) => setNewExpr(e.target.value)}
                placeholder="Predicate (e.g. status = 1)"
                className="sm:col-span-6 px-2.5 py-1.5 bg-paper border border-ruleStrong rounded-sm font-mono text-[12px] text-ink"
              />
              <button
                type="submit"
                disabled={savingAliases || !newTerm.trim() || !newExpr.trim()}
                className="sm:col-span-2 inline-flex items-center justify-center gap-1 px-3 py-1.5 bg-ink text-white font-mono text-[12px] rounded-sm hover:bg-[#272B31] disabled:opacity-50"
              >
                <Plus className="w-3.5 h-3.5" /> Add
              </button>
            </form>

            {Object.keys(aliases).length > 0 && (
              <div className="divide-y divide-rule border border-rule rounded-sm bg-paper">
                {Object.entries(aliases).map(([term, expr]) => (
                  <div key={term} className="flex items-center justify-between px-3 py-2 font-mono text-[12px]">
                    <span>
                      <strong className="text-ink">{term}</strong>
                      <span className="text-mutedInk mx-2">&rarr;</span>
                      <span className="text-slateInk">{expr}</span>
                    </span>
                    <button
                      type="button"
                      onClick={() => handleDeleteAlias(term)}
                      disabled={savingAliases}
                      className="text-mutedInk hover:text-vermilion"
                      title="Delete alias"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </div>

      <div className="border border-rule bg-sheet rounded-sm p-5 space-y-3">
        <div className="flex items-center gap-2 font-mono text-[11px] uppercase font-semibold text-ink">
          <TerminalSquare className="w-4 h-4" />
          Built-In MCP Data &amp; Database Bridge Config
        </div>
        <p className="text-[13px] text-slateInk">
          Expose all your uploaded files and connected SQL Server / MySQL / PostgreSQL / MongoDB
          databases over MCP to any MCP-compatible client:
        </p>
        <SqlWell
          code={JSON.stringify(
            {
              mcpServers: {
                "data-analyst-sources-bridge": {
                  command: "python",
                  args: ["-m", "mcp_server.data_mcp"],
                },
              },
            },
            null,
            2
          )}
          label="MCP CONFIG"
          language="json"
        />
      </div>
    </div>
  );
}
