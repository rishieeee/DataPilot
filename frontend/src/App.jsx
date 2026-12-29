import React, { useCallback, useEffect, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { Toaster } from "sonner";
import { api, setOwnerKey } from "./api/client.js";
import LayoutShell from "./components/LayoutShell.jsx";
import CommandPalette from "./components/CommandPalette.jsx";
import AskInsightsView from "./workspaces/AskInsightsView.jsx";
import DataSourcesView from "./workspaces/DataSourcesView.jsx";
import SettingsView from "./workspaces/SettingsView.jsx";
import GuideView from "./workspaces/GuideView.jsx";

export default function App() {
  const [unlocked, setUnlocked] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    const lock = () => { setOwnerKey(""); setUnlocked(false); };
    window.addEventListener("datapilot-locked", lock);
    return () => window.removeEventListener("datapilot-locked", lock);
  }, []);

  async function unlock(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      setOwnerKey(event.currentTarget.elements.keyInput.value);
      await api.getConfig();
      setUnlocked(true);
    } catch (err) {
      setOwnerKey("");
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  if (unlocked) return <Workspace />;
  return (
    <main className="min-h-screen bg-paper grid place-items-center p-6">
      <form onSubmit={unlock} className="bg-sheet border border-rule p-8 space-y-4 w-full max-w-sm">
        <h1 className="text-2xl font-semibold">DataPilot</h1>
        <label className="block">Workspace key
          <input className="block w-full border border-rule p-2 mt-2" name="keyInput"
            required type="password" autoComplete="off" disabled={busy} />
        </label>
        {error && <p role="alert" className="text-vermilion">{error}</p>}
        <button className="bg-ink text-white px-4 py-2" disabled={busy}>
          {busy ? "Checking?" : "Unlock workspace"}
        </button>
        <p className="text-sm">Reload this tab to lock the workspace.</p>
      </form>
    </main>
  );
}

function Workspace() {
  const [activeTab, setActiveTab] = useState("ask");
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [health, setHealth] = useState(null);
  const [config, setConfig] = useState(null);
  const [datasets, setDatasets] = useState([]);
  const [databases, setDatabases] = useState([]);
  const [mcpServers, setMcpServers] = useState([]);
  const [selectedSource, setSelectedSource] = useState("");
  const [aiMode, setAiMode] = useState("auto");

  const refreshAll = useCallback(async () => {
    const [dsRes, dbRes, mcpRes] = await Promise.allSettled([
      api.getDatasets(),
      api.getDatabases(),
      api.getMcpServers(),
    ]);
    if (dsRes.status === "fulfilled") setDatasets(dsRes.value.datasets || []);
    if (dbRes.status === "fulfilled") setDatabases(dbRes.value.connections || []);
    if (mcpRes.status === "fulfilled") setMcpServers(mcpRes.value.servers || []);
  }, []);

  useEffect(() => {
    api.getHealth().then(setHealth).catch(() => setHealth({ status: "offline" }));
    api.getConfig().then(setConfig).catch(() => {});
    refreshAll();
  }, [refreshAll]);

  const handleAskSource = useCallback((sourceKey) => {
    setSelectedSource(sourceKey);
    setActiveTab("ask");
  }, []);

  const totalSources = datasets.length + databases.length + mcpServers.length + 1;

  return (
    <>
      <Toaster
        position="bottom-right"
        toastOptions={{
          style: {
            background: "#FFFFFF",
            border: "1px solid #D8D3C8",
            color: "#141619",
            borderRadius: "2px",
            fontFamily: "IBM Plex Sans, system-ui, sans-serif",
            fontSize: "13px",
          },
        }}
      />

      <CommandPalette
        open={paletteOpen}
        onOpenChange={setPaletteOpen}
        datasets={datasets}
        databases={databases}
        mcpServers={mcpServers}
        onSelectTab={setActiveTab}
        onSelectSource={setSelectedSource}
        aiMode={aiMode}
        onChangeAiMode={setAiMode}
      />

      <LayoutShell
        activeTab={activeTab}
        onSelectTab={setActiveTab}
        onOpenPalette={() => setPaletteOpen(true)}
        health={health}
        config={config}
        aiMode={aiMode}
        sourceCount={totalSources}
      >
        <AnimatePresence mode="wait">
          <motion.div
            key={activeTab}
            initial={{ opacity: 0, y: 6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -4 }}
            transition={{ duration: 0.16, ease: "easeOut" }}
          >
            {activeTab === "ask" && (
              <AskInsightsView
                key={selectedSource}
                datasets={datasets}
                databases={databases}
                mcpServers={mcpServers}
                selectedSource={selectedSource}
                onSelectSource={setSelectedSource}
                aiMode={aiMode}
                onChangeAiMode={setAiMode}
                onGoToSources={() => setActiveTab("sources")}
              />
            )}
            {activeTab === "sources" && (
              <DataSourcesView
                datasets={datasets}
                databases={databases}
                mcpServers={mcpServers}
                onRefreshAll={refreshAll}
                onAskSource={handleAskSource}
              />
            )}
            {activeTab === "settings" && (
              <SettingsView
                health={health}
                config={config}
                aiMode={aiMode}
                onChangeAiMode={setAiMode}
              />
            )}
            {activeTab === "guide" && (
              <GuideView onNavigate={setActiveTab} />
            )}
          </motion.div>
        </AnimatePresence>
      </LayoutShell>
    </>
  );
}
