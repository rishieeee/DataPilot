import React, { Suspense, lazy, useCallback, useEffect, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { Toaster } from "sonner";
import { api } from "./api/client.js";
import LayoutShell from "./components/LayoutShell.jsx";
import CommandPalette from "./components/CommandPalette.jsx";

const AskInsightsView = lazy(() => import("./workspaces/AskInsightsView.jsx"));
const DataSourcesView = lazy(() => import("./workspaces/DataSourcesView.jsx"));
const SettingsView = lazy(() => import("./workspaces/SettingsView.jsx"));
const GuideView = lazy(() => import("./workspaces/GuideView.jsx"));

export default function App() {
  return <Workspace />;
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
            <Suspense
              fallback={
                <div className="p-8 font-mono text-[12px] text-mutedInk">
                  Loading workspace...
                </div>
              }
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
                  datasets={datasets}
                  databases={databases}
                />
              )}
              {activeTab === "guide" && (
                <GuideView onNavigate={setActiveTab} />
              )}
            </Suspense>
          </motion.div>
        </AnimatePresence>
      </LayoutShell>
    </>
  );
}
