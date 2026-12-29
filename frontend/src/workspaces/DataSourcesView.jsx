import React, { useEffect, useRef, useState } from "react";
import {
  UploadCloud,
  Database,
  Plug,
  Trash2,
  ArrowUpRight,
  CheckCircle2,
  AlertOctagon,
  RefreshCw,
  Play,
} from "lucide-react";
import { toast } from "sonner";
import { api } from "../api/client.js";
import ResultVisualizer from "../components/ResultVisualizer.jsx";

const ACCEPTED = ".csv,.tsv,.xlsx,.xlsm,.json,.jsonl,.sql,.db,.sqlite,.sqlite3";

const ENGINE_TILES = [
  { id: "mongodb", label: "MongoDB", tag: "NoSQL", port: 27017 },
  { id: "sqlserver", label: "SQL Server", tag: "TSQL", port: 1433 },
  { id: "mysql", label: "MySQL", tag: "SQL", port: 3306 },
  { id: "mariadb", label: "MariaDB", tag: "SQL", port: 3306 },
  { id: "postgres", label: "PostgreSQL", tag: "SQL", port: 5432 },
  { id: "oracle", label: "Oracle", tag: "SQL", port: 1521 },
  { id: "duckdb", label: "DuckDB", tag: "OLAP", port: "" },
  { id: "snowflake", label: "Snowflake", tag: "Cloud", port: "" },
  { id: "clickhouse", label: "ClickHouse", tag: "OLAP", port: 8123 },
  { id: "redshift", label: "Redshift", tag: "Cloud", port: 5439 },
  { id: "sqlite", label: "SQLite", tag: "File", port: "" },
  { id: "other", label: "Custom URL", tag: "Any DB", port: "" },
];

export default function DataSourcesView({
  datasets = [],
  databases = [],
  mcpServers = [],
  onRefreshAll,
  onAskSource,
}) {
  const [subTab, setSubTab] = useState("files");

  // Files
  const fileRef = useRef(null);
  const [dragOver, setDragOver] = useState(false);
  const [fileLabel, setFileLabel] = useState("");
  const [uploading, setUploading] = useState(false);
  const [fileError, setFileError] = useState(null);
  const [previewData, setPreviewData] = useState(null);

  // External DB
  const [dbType, setDbType] = useState("mongodb");
  const [dbName, setDbName] = useState("");
  const [host, setHost] = useState("localhost");
  const [port, setPort] = useState("27017");
  const [database, setDatabase] = useState("");
  const [schemaName, setSchemaName] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [odbcDriver, setOdbcDriver] = useState("ODBC Driver 17 for SQL Server");
  const [connUrl, setConnUrl] = useState("");
  const [dbStatus, setDbStatus] = useState(null);
  const [dbLoading, setDbLoading] = useState(false);
  const [tableFilter, setTableFilter] = useState("");

  // MCP
  const [mcpName, setMcpName] = useState("Database MCP Server");
  const [mcpTransport, setMcpTransport] = useState("http");
  const [mcpUrl, setMcpUrl] = useState("");
  const [mcpDialect, setMcpDialect] = useState("mongodb");
  const [mcpSqlArg, setMcpSqlArg] = useState("sql");
  const [mcpStatus, setMcpStatus] = useState(null);
  const [mcpLoading, setMcpLoading] = useState(false);
  const [activeMcpTool, setActiveMcpTool] = useState({ serverId: "", toolName: "", argsJson: "{}" });
  const [mcpToolOut, setMcpToolOut] = useState(null);

  useEffect(() => {
    const tile = ENGINE_TILES.find((t) => t.id === dbType);
    setPort(tile && tile.port !== "" ? String(tile.port) : "");
  }, [dbType]);

  const handleFile = async (file) => {
    if (!file) return;
    setUploading(true);
    setFileError(null);
    try {
      const res = await api.uploadDataset(file, fileLabel);
      setFileLabel("");
      await onRefreshAll?.();
      toast.success(`Loaded "${res.dataset?.name}" (${res.dataset?.total_rows?.toLocaleString()} rows)`);
      if (res.dataset) {
        const prev = await api.previewDataset(res.dataset.dataset_id);
        setPreviewData(prev);
      }
    } catch (err) {
      setFileError(err.message);
      toast.error(err.message);
    } finally {
      setUploading(false);
    }
  };

  const handleDbSubmit = async (testOnly) => {
    setDbLoading(true);
    setDbStatus(null);
    try {
      const res = await api.connectDatabase({
        name: dbName || undefined,
        db_type: dbType,
        host,
        port: port ? Number(port) : null,
        database,
        schema_name: schemaName,
        username,
        password,
        odbc_driver: odbcDriver,
        connection_url: connUrl,
        test_only: testOnly,
      });
      const msg = testOnly
        ? `Connection verified (${res.connection.tables.length} tables/collections found).`
        : `Connected "${res.connection.name}" (${res.connection.tables.length} tables/collections).`;
      setDbStatus({ ok: true, msg });
      toast.success(msg);
      if (!testOnly) await onRefreshAll?.();
    } catch (err) {
      setDbStatus({ ok: false, msg: err.message });
      toast.error(err.message);
    } finally {
      setDbLoading(false);
    }
  };

  const handleMcpSubmit = async (testOnly) => {
    setMcpLoading(true);
    setMcpStatus(null);
    try {
      const res = await api.registerMcpServer({
        name: mcpName,
        transport: mcpTransport,
        url: mcpUrl,
        dialect: mcpDialect,
        sql_arg: mcpSqlArg,
        test_only: testOnly,
      });
      const msg = `Connected! Discovered ${res.server.tools.length} tool(s).`;
      setMcpStatus({ ok: true, msg });
      toast.success(msg);
      if (!testOnly) await onRefreshAll?.();
    } catch (err) {
      setMcpStatus({ ok: false, msg: err.message });
      toast.error(err.message);
    } finally {
      setMcpLoading(false);
    }
  };

  const addBuiltinBridge = async () => {
    setMcpLoading(true);
    setMcpStatus(null);
    try {
      const res = await api.addBuiltinMcpBridge();
      const msg = `Registered built-in MCP Bridge (${res.server.tools.length} tools).`;
      setMcpStatus({ ok: true, msg });
      toast.success(msg);
      await onRefreshAll?.();
    } catch (err) {
      setMcpStatus({ ok: false, msg: err.message });
      toast.error(err.message);
    } finally {
      setMcpLoading(false);
    }
  };

  const runMcpTool = async () => {
    if (!activeMcpTool.serverId || !activeMcpTool.toolName) return;
    try {
      const parsed = JSON.parse(activeMcpTool.argsJson || "{}");
      const res = await api.callMcpTool(
        activeMcpTool.serverId,
        activeMcpTool.toolName,
        parsed
      );
      setMcpToolOut(res);
      toast.success(`Called ${activeMcpTool.toolName}`);
    } catch (err) {
      setMcpToolOut({ error: err.message });
      toast.error(err.message);
    }
  };

  return (
    <div className="space-y-6">
      <div className="border-b border-rule pb-4 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 className="font-serif text-3xl font-semibold text-ink">
            Data, Databases &amp; MCP Connections
          </h2>
          <p className="text-[13.5px] text-slateInk mt-1">
            Load local files, connect MongoDB or SQL databases, or bridge massive
            datasets through an MCP server.
          </p>
        </div>

        <div className="flex border border-rule rounded-sm overflow-hidden bg-sheet">
          {[
            { id: "files", label: `Files (${datasets.length})`, Icon: UploadCloud },
            { id: "databases", label: `Databases (${databases.length})`, Icon: Database },
            { id: "mcp", label: `MCP Servers (${mcpServers.length})`, Icon: Plug },
          ].map(({ id, label, Icon }) => (
            <button
              key={id}
              type="button"
              onClick={() => setSubTab(id)}
              className={`inline-flex items-center gap-1.5 px-3.5 py-1.5 font-mono text-[11.5px] transition-colors ${
                subTab === id ? "bg-ink text-white" : "text-slateInk hover:bg-paper"
              }`}
            >
              <Icon className="w-3.5 h-3.5" />
              {label}
            </button>
          ))}
        </div>
      </div>

      {/* TAB 1: FILES */}
      {subTab === "files" && (
        <div className="space-y-5">
          <div
            onDragOver={(e) => {
              e.preventDefault();
              setDragOver(true);
            }}
            onDragLeave={() => setDragOver(false)}
            onDrop={(e) => {
              e.preventDefault();
              setDragOver(false);
              const f = e.dataTransfer.files?.[0];
              if (f) handleFile(f);
            }}
            className={`border-2 border-dashed rounded-sm p-6 transition-colors ${
              dragOver ? "border-ink bg-parchment/80" : "border-ruleStrong bg-sheet hover:border-ink"
            }`}
          >
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
              <div>
                <div className="text-[14.5px] font-semibold text-ink">
                  {uploading
                    ? "Loading & introspecting..."
                    : "Drop CSV, Excel (.xlsx), .sql dump, or SQLite .db/.sqlite here"}
                </div>
                <div className="font-mono text-[11px] text-slateInk mt-1">
                  Supported: CSV · TSV · XLSX · XLSM · JSON · JSONL · SQL · DB · SQLITE (max 50 MB)
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <input
                  type="text"
                  value={fileLabel}
                  onChange={(e) => setFileLabel(e.target.value)}
                  placeholder="Optional label..."
                  className="px-2.5 py-1.5 text-[12.5px] bg-paper border border-rule rounded-sm"
                />
                <input
                  ref={fileRef}
                  type="file"
                  accept={ACCEPTED}
                  className="hidden"
                  onChange={(e) => {
                    const f = e.target.files?.[0];
                    if (f) handleFile(f);
                    e.target.value = "";
                  }}
                />
                <button
                  type="button"
                  disabled={uploading}
                  onClick={() => fileRef.current?.click()}
                  className="px-4 py-2 bg-ink text-white font-mono text-[12px] rounded-sm hover:bg-[#272B31]"
                >
                  Choose File
                </button>
              </div>
            </div>
          </div>

          {fileError && (
            <div className="border border-vermilion bg-vermilionWash px-4 py-3 rounded-sm text-[13px] text-vermilion">
              {fileError}
            </div>
          )}

          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            {datasets.map((ds) => (
              <div
                key={ds.dataset_id}
                className="border border-rule bg-sheet rounded-sm p-4 flex flex-col justify-between gap-3 shadow-[0_1px_2px_rgba(20,22,25,0.04)]"
              >
                <div>
                  <div className="flex items-start justify-between gap-2">
                    <div className="font-semibold text-ink truncate">{ds.name}</div>
                    <button
                      type="button"
                      onClick={async () => {
                        await api.deleteDataset(ds.dataset_id);
                        toast.message(`Deleted "${ds.name}"`);
                        onRefreshAll?.();
                      }}
                      className="p-1 text-vermilion hover:bg-vermilionWash rounded-sm"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                  <div className="font-mono text-[11px] text-mutedInk mt-0.5">
                    {ds.source_type.toUpperCase()} · {ds.tables.length} table(s) ·{" "}
                    {ds.total_rows.toLocaleString()} rows
                  </div>
                  <div className="mt-2 flex flex-wrap gap-1">
                    {ds.tables.map((t) => (
                      <button
                        key={t.name}
                        type="button"
                        onClick={async () => {
                          const p = await api.previewDataset(ds.dataset_id, t.name);
                          setPreviewData(p);
                        }}
                        className="px-2 py-0.5 font-mono text-[10.5px] bg-paper border border-rule rounded-sm hover:border-ink"
                      >
                        {t.name} ({t.row_count})
                      </button>
                    ))}
                  </div>
                </div>

                <button
                  type="button"
                  onClick={() => onAskSource?.(`dataset:${ds.dataset_id}`)}
                  className="w-full inline-flex items-center justify-center gap-1.5 px-3 py-1.5 bg-ink text-white font-mono text-[11.5px] rounded-sm hover:bg-[#272B31]"
                >
                  Ask Questions <ArrowUpRight className="w-3.5 h-3.5" />
                </button>
              </div>
            ))}
          </div>

          {previewData?.rows && (
            <div className="space-y-2">
              <div className="font-mono text-[11px] uppercase text-slateInk">
                Preview: {previewData.dataset?.name} · {previewData.table}
              </div>
              <ResultVisualizer rows={previewData.rows} />
            </div>
          )}
        </div>
      )}

      {/* TAB 2: EXTERNAL DATABASES */}
      {subTab === "databases" && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
          <div className="lg:col-span-5 border border-rule bg-sheet rounded-sm p-5 space-y-3.5">
            <div className="font-mono text-[11px] uppercase tracking-wider font-semibold text-ink border-b border-rule pb-2">
              Select Database Engine
            </div>

            {/* Tactile Engine Picker Tiles */}
            <div className="grid grid-cols-3 gap-1.5">
              {ENGINE_TILES.map((eng) => {
                const active = dbType === eng.id;
                return (
                  <button
                    key={eng.id}
                    type="button"
                    onClick={() => setDbType(eng.id)}
                    className={`px-2 py-1.5 rounded-sm border text-left transition-colors ${
                      active
                        ? "bg-ink text-white border-ink"
                        : "bg-paper text-ink border-rule hover:border-ink"
                    }`}
                  >
                    <div className="text-[12px] font-semibold leading-tight truncate">
                      {eng.label}
                    </div>
                    <div
                      className={`font-mono text-[9.5px] ${
                        active ? "text-[#C7CCD6]" : "text-mutedInk"
                      }`}
                    >
                      {eng.tag}
                    </div>
                  </button>
                );
              })}
            </div>

            <label className="block text-[11.5px] font-mono text-slateInk">
              Connection Label
              <input
                type="text"
                value={dbName}
                onChange={(e) => setDbName(e.target.value)}
                placeholder="e.g. Prod Analytics"
                className="mt-1 w-full px-2.5 py-1.5 bg-paper border border-ruleStrong rounded-sm text-ink"
              />
            </label>

            {dbType !== "sqlite" && dbType !== "duckdb" && (
              <div className="grid grid-cols-3 gap-2.5">
                <label className="col-span-2 text-[11.5px] font-mono text-slateInk">
                  Host
                  <input
                    type="text"
                    value={host}
                    onChange={(e) => setHost(e.target.value)}
                    className="mt-1 w-full px-2.5 py-1.5 bg-paper border border-ruleStrong rounded-sm text-ink"
                  />
                </label>
                <label className="text-[11.5px] font-mono text-slateInk">
                  Port
                  <input
                    type="text"
                    value={port}
                    onChange={(e) => setPort(e.target.value)}
                    className="mt-1 w-full px-2.5 py-1.5 bg-paper border border-ruleStrong rounded-sm text-ink"
                  />
                </label>
              </div>
            )}

            <div className="grid grid-cols-2 gap-2.5">
              <label className="text-[11.5px] font-mono text-slateInk">
                {dbType === "sqlite" || dbType === "duckdb" ? "File Path" : "Database Name"}
                <input
                  type="text"
                  value={database}
                  onChange={(e) => setDatabase(e.target.value)}
                  placeholder={
                    dbType === "sqlite"
                      ? "C:\\data\\warehouse.db"
                      : dbType === "duckdb"
                      ? "C:\\data\\analytics.duckdb"
                      : "analytics_db"
                  }
                  className="mt-1 w-full px-2.5 py-1.5 bg-paper border border-ruleStrong rounded-sm text-ink"
                />
              </label>
              <label className="text-[11.5px] font-mono text-slateInk">
                Schema (optional)
                <input
                  type="text"
                  value={schemaName}
                  onChange={(e) => setSchemaName(e.target.value)}
                  placeholder={dbType === "sqlserver" ? "dbo" : dbType === "mongodb" ? "(unused)" : "public"}
                  className="mt-1 w-full px-2.5 py-1.5 bg-paper border border-ruleStrong rounded-sm text-ink"
                />
              </label>
            </div>

            {dbType !== "sqlite" && dbType !== "duckdb" && (
              <div className="grid grid-cols-2 gap-2.5">
                <label className="text-[11.5px] font-mono text-slateInk">
                  Username
                  <input
                    type="text"
                    value={username}
                    onChange={(e) => setUsername(e.target.value)}
                    className="mt-1 w-full px-2.5 py-1.5 bg-paper border border-ruleStrong rounded-sm text-ink"
                  />
                </label>
                <label className="text-[11.5px] font-mono text-slateInk">
                  Password
                  <input
                    type="password"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    className="mt-1 w-full px-2.5 py-1.5 bg-paper border border-ruleStrong rounded-sm text-ink"
                  />
                </label>
              </div>
            )}

            {dbType === "sqlserver" && (
              <label className="block text-[11.5px] font-mono text-slateInk">
                ODBC Driver
                <input
                  type="text"
                  value={odbcDriver}
                  onChange={(e) => setOdbcDriver(e.target.value)}
                  className="mt-1 w-full px-2.5 py-1.5 bg-paper border border-ruleStrong rounded-sm text-ink"
                />
              </label>
            )}

            <label className="block text-[11.5px] font-mono text-slateInk">
              {dbType === "mongodb"
                ? "Or MongoDB Connection URI (overrides above)"
                : "Or Custom SQLAlchemy URL (overrides above)"}
              <input
                type="text"
                value={connUrl}
                onChange={(e) => setConnUrl(e.target.value)}
                placeholder={
                  dbType === "mongodb"
                    ? "mongodb+srv://user:pass@cluster.mongodb.net/mydb"
                    : "mssql+pyodbc://... or trino://..."
                }
                className="mt-1 w-full px-2.5 py-1.5 bg-paper border border-rule rounded-sm text-ink"
              />
            </label>

            {dbStatus && (
              <div
                className={`p-2.5 rounded-sm border text-[12px] flex items-start gap-2 ${
                  dbStatus.ok
                    ? "bg-emeraldWash text-emeraldSig border-emeraldSig/30"
                    : "bg-vermilionWash text-vermilion border-vermilion/30"
                }`}
              >
                {dbStatus.ok ? (
                  <CheckCircle2 className="w-4 h-4 shrink-0" />
                ) : (
                  <AlertOctagon className="w-4 h-4 shrink-0" />
                )}
                <span>{dbStatus.msg}</span>
              </div>
            )}

            <div className="flex gap-2 pt-1">
              <button
                type="button"
                disabled={dbLoading}
                onClick={() => handleDbSubmit(true)}
                className="px-3.5 py-2 border border-rule bg-paper font-mono text-[11.5px] rounded-sm hover:border-ink"
              >
                Test
              </button>
              <button
                type="button"
                disabled={dbLoading}
                onClick={() => handleDbSubmit(false)}
                className="flex-1 px-4 py-2 bg-ink text-white font-mono text-[12px] rounded-sm hover:bg-[#272B31]"
              >
                {dbLoading ? "Connecting..." : "Connect & Introspect"}
              </button>
            </div>
          </div>

          <div className="lg:col-span-7 space-y-3">
            {databases.length > 0 && (
              <input
                type="text"
                value={tableFilter}
                onChange={(e) => setTableFilter(e.target.value)}
                placeholder="Filter tables / collections across connections..."
                className="w-full px-3 py-2 text-[12.5px] bg-sheet border border-rule rounded-sm focus:outline-none focus:border-ink"
              />
            )}

            {databases.length === 0 ? (
              <div className="border border-rule bg-sheet rounded-sm p-8 text-center text-[13.5px] text-slateInk">
                No external databases connected yet. Pick any engine on the left
                — schemas and collections are introspected lazily so massive
                databases stay fast.
              </div>
            ) : (
              databases.map((db) => {
                const filteredTables = (db.tables || []).filter(
                  (t) =>
                    !tableFilter.trim() ||
                    t.name.toLowerCase().includes(tableFilter.toLowerCase())
                );
                return (
                  <div key={db.conn_id} className="border border-rule bg-sheet rounded-sm p-4 space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <div className="font-semibold text-ink">{db.name}</div>
                        <div className="font-mono text-[11px] text-mutedInk">
                          {db.db_type.toUpperCase()} · {db.host || db.database} ·{" "}
                          {(db.tables || []).length} table(s)/collection(s)
                        </div>
                      </div>
                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          onClick={async () => {
                            await api.refreshDatabase(db.conn_id);
                            toast.success(`Refreshed schema for ${db.name}`);
                            onRefreshAll?.();
                          }}
                          className="p-1.5 border border-rule rounded-sm bg-paper hover:bg-parchment"
                          title="Refresh Schema"
                        >
                          <RefreshCw className="w-3.5 h-3.5" />
                        </button>
                        <button
                          type="button"
                          onClick={async () => {
                            await api.deleteDatabase(db.conn_id);
                            toast.message(`Removed ${db.name}`);
                            onRefreshAll?.();
                          }}
                          className="p-1.5 border border-rule rounded-sm text-vermilion hover:bg-vermilionWash"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                        <button
                          type="button"
                          onClick={() => onAskSource?.(`database:${db.conn_id}`)}
                          className="inline-flex items-center gap-1 px-3 py-1.5 bg-ink text-white font-mono text-[11.5px] rounded-sm"
                        >
                          Ask Questions <ArrowUpRight className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    </div>
                    <div className="flex flex-wrap gap-1.5 max-h-36 overflow-y-auto">
                      {filteredTables.slice(0, 30).map((t) => (
                        <span
                          key={t.name}
                          className="px-2 py-0.5 bg-paper border border-rule rounded-sm font-mono text-[11px] text-ink"
                        >
                          {t.name} ({t.column_count} cols)
                        </span>
                      ))}
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </div>
      )}

      {/* TAB 3: MCP SERVERS */}
      {subTab === "mcp" && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
          <div className="lg:col-span-5 border border-rule bg-sheet rounded-sm p-5 space-y-3.5">
            <div className="flex items-center justify-between border-b border-rule pb-2">
              <span className="font-mono text-[11px] uppercase tracking-wider font-semibold text-ink">
                Connect MCP Server
              </span>
              <button
                type="button"
                disabled={mcpLoading}
                onClick={addBuiltinBridge}
                className="px-2.5 py-1 bg-emeraldWash text-emeraldSig border border-emeraldSig/30 font-mono text-[10.5px] rounded-sm hover:bg-emeraldSig hover:text-white"
              >
                + Built-in DB Bridge
              </button>
            </div>

            <div className="grid grid-cols-2 gap-2.5">
              <label className="text-[11.5px] font-mono text-slateInk">
                Server Name
                <input
                  type="text"
                  value={mcpName}
                  onChange={(e) => setMcpName(e.target.value)}
                  className="mt-1 w-full px-2.5 py-1.5 bg-paper border border-ruleStrong rounded-sm text-ink"
                />
              </label>
              <label className="text-[11.5px] font-mono text-slateInk">
                Transport
                <select
                  value={mcpTransport}
                  onChange={(e) => setMcpTransport(e.target.value)}
                  className="mt-1 w-full px-2.5 py-1.5 bg-paper border border-ruleStrong rounded-sm text-ink"
                >
                  <option value="http">HTTP / Streamable</option>
                  <option value="sse">SSE URL</option>
                </select>
              </label>
            </div>

              <label className="block text-[11.5px] font-mono text-slateInk">
                Approved MCP endpoint URL
                <input
                  type="text"
                  value={mcpUrl}
                  onChange={(e) => setMcpUrl(e.target.value)}
                  placeholder="http://localhost:8080/mcp"
                  className="mt-1 w-full px-2.5 py-1.5 bg-paper border border-ruleStrong rounded-sm text-ink"
                />
              </label>


            <div className="grid grid-cols-2 gap-2.5">
              <label className="text-[11.5px] font-mono text-slateInk">
                Database Dialect
                <select
                  value={mcpDialect}
                  onChange={(e) => setMcpDialect(e.target.value)}
                  className="mt-1 w-full px-2.5 py-1.5 bg-paper border border-ruleStrong rounded-sm text-ink"
                >
                  <option value="mongodb">MongoDB (NoSQL)</option>
                  <option value="tsql">SQL Server (TSQL)</option>
                  <option value="mysql">MySQL / MariaDB</option>
                  <option value="postgres">PostgreSQL</option>
                  <option value="oracle">Oracle</option>
                  <option value="duckdb">DuckDB</option>
                  <option value="snowflake">Snowflake</option>
                  <option value="clickhouse">ClickHouse</option>
                  <option value="bigquery">BigQuery</option>
                  <option value="redshift">Amazon Redshift</option>
                  <option value="trino">Trino / Presto</option>
                  <option value="spark">Spark SQL</option>
                  <option value="sqlite">SQLite</option>
                </select>
              </label>
              <label className="text-[11.5px] font-mono text-slateInk">
                Query Arg Name
                <input
                  type="text"
                  value={mcpSqlArg}
                  onChange={(e) => setMcpSqlArg(e.target.value)}
                  placeholder="sql or query"
                  className="mt-1 w-full px-2.5 py-1.5 bg-paper border border-ruleStrong rounded-sm text-ink"
                />
              </label>
            </div>

            {mcpStatus && (
              <div
                className={`p-2.5 rounded-sm border text-[12px] ${
                  mcpStatus.ok
                    ? "bg-emeraldWash text-emeraldSig border-emeraldSig/30"
                    : "bg-vermilionWash text-vermilion border-vermilion/30"
                }`}
              >
                {mcpStatus.msg}
              </div>
            )}

            <div className="flex gap-2">
              <button
                type="button"
                disabled={mcpLoading}
                onClick={() => handleMcpSubmit(true)}
                className="px-3.5 py-2 border border-rule bg-paper font-mono text-[11.5px] rounded-sm"
              >
                Test
              </button>
              <button
                type="button"
                disabled={mcpLoading}
                onClick={() => handleMcpSubmit(false)}
                className="flex-1 px-4 py-2 bg-ink text-white font-mono text-[12px] rounded-sm"
              >
                {mcpLoading ? "Discovering Tools..." : "Connect MCP Server"}
              </button>
            </div>
          </div>

          <div className="lg:col-span-7 space-y-4">
            {mcpServers.map((srv) => (
              <div key={srv.server_id} className="border border-rule bg-sheet rounded-sm p-4 space-y-3">
                <div className="flex items-center justify-between">
                  <div>
                    <div className="font-semibold text-ink">{srv.name}</div>
                    <div className="font-mono text-[11px] text-mutedInk">
                      {srv.transport.toUpperCase()} · {(srv.tools || []).length} tools · query tool: {srv.query_tool || "auto"}
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={async () => {
                        await api.deleteMcpServer(srv.server_id);
                        toast.message(`Removed ${srv.name}`);
                        onRefreshAll?.();
                      }}
                      className="p-1.5 border border-rule rounded-sm text-vermilion hover:bg-vermilionWash"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={() => onAskSource?.(`mcp:${srv.server_id}`)}
                      className="inline-flex items-center gap-1 px-3 py-1.5 bg-ink text-white font-mono text-[11.5px] rounded-sm"
                    >
                      Ask via MCP <ArrowUpRight className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </div>

                <div className="flex flex-wrap gap-1.5">
                  {(srv.tools || []).map((t) => (
                    <button
                      key={t.name}
                      type="button"
                      onClick={() =>
                        setActiveMcpTool({
                          serverId: srv.server_id,
                          toolName: t.name,
                          argsJson: "{}",
                        })
                      }
                      className="px-2 py-1 font-mono text-[11px] bg-paper border border-rule rounded-sm hover:border-ink"
                      title={t.description}
                    >
                      {t.name}
                    </button>
                  ))}
                </div>
              </div>
            ))}

            {activeMcpTool.toolName && (
              <div className="border border-rule bg-sheet rounded-sm p-4 space-y-2.5">
                <div className="flex items-center justify-between">
                  <span className="font-mono text-[11px] font-semibold text-ink">
                    Call Tool: {activeMcpTool.toolName}
                  </span>
                  <button
                    type="button"
                    onClick={runMcpTool}
                    className="inline-flex items-center gap-1 px-3 py-1 bg-ink text-white font-mono text-[11px] rounded-sm"
                  >
                    <Play className="w-3 h-3" /> Invoke
                  </button>
                </div>
                <textarea
                  rows={3}
                  value={activeMcpTool.argsJson}
                  onChange={(e) =>
                    setActiveMcpTool((s) => ({ ...s, argsJson: e.target.value }))
                  }
                  className="w-full p-2.5 font-mono text-[12px] bg-codeWell text-codeInk rounded-sm"
                />
                {mcpToolOut && (
                  <pre className="p-3 bg-paper border border-rule rounded-sm font-mono text-[11.5px] max-h-64 overflow-auto">
                    {JSON.stringify(mcpToolOut, null, 2)}
                  </pre>
                )}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
