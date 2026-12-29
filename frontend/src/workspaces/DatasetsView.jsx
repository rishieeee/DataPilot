import React, { useEffect, useRef, useState } from "react";
import {
  UploadCloud,
  Trash2,
  ArrowUpRight,
  Play,
  Table2,
  AlertOctagon,
  CheckCircle2,
  FileSpreadsheet,
} from "lucide-react";
import { api } from "../api/client.js";
import ResultVisualizer from "../components/ResultVisualizer.jsx";

const ACCEPTED = ".csv,.tsv,.xlsx,.xlsm,.json,.jsonl,.sql,.db,.sqlite,.sqlite3";

export default function DatasetsView({
  datasets = [],
  onDatasetsChanged,
  onAskDataset,
}) {
  const fileInputRef = useRef(null);
  const [dragOver, setDragOver] = useState(false);
  const [displayName, setDisplayName] = useState("");
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState(null);

  const [selectedId, setSelectedId] = useState(datasets[0]?.dataset_id || null);
  const [selectedTable, setSelectedTable] = useState("");
  const [previewRows, setPreviewRows] = useState(null);
  const [loadingPreview, setLoadingPreview] = useState(false);

  // Direct guardrailed SQLite runner
  const [sql, setSql] = useState("");
  const [queryOut, setQueryOut] = useState(null);
  const [querying, setQuerying] = useState(false);

  const selectedDataset = datasets.find((d) => d.dataset_id === selectedId) || datasets[0] || null;

  useEffect(() => {
    if (!selectedDataset) {
      setPreviewRows(null);
      setSelectedTable("");
      return;
    }
    if (selectedDataset.dataset_id !== selectedId) {
      setSelectedId(selectedDataset.dataset_id);
    }
    const firstTable = selectedDataset.tables?.[0]?.name || "";
    const targetTable =
      selectedDataset.tables?.some((t) => t.name === selectedTable)
        ? selectedTable
        : firstTable;
    setSelectedTable(targetTable);
    if (targetTable) {
      setSql(`SELECT * FROM "${targetTable}" LIMIT 25`);
      loadPreview(selectedDataset.dataset_id, targetTable);
    }
    setQueryOut(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedDataset?.dataset_id, datasets.length]);

  const loadPreview = async (dsId, tbl) => {
    setLoadingPreview(true);
    try {
      const res = await api.previewDataset(dsId, tbl);
      setPreviewRows(res.rows || []);
    } catch {
      setPreviewRows([]);
    } finally {
      setLoadingPreview(false);
    }
  };

  const handleFile = async (file) => {
    if (!file) return;
    setUploading(true);
    setUploadError(null);
    try {
      const res = await api.uploadDataset(file, displayName);
      setDisplayName("");
      await onDatasetsChanged?.();
      if (res.dataset?.dataset_id) {
        setSelectedId(res.dataset.dataset_id);
        setSelectedTable(res.dataset.tables?.[0]?.name || "");
      }
    } catch (err) {
      setUploadError(err.message);
    } finally {
      setUploading(false);
    }
  };

  const handleDelete = async (dsId) => {
    await api.deleteDataset(dsId);
    await onDatasetsChanged?.();
  };

  const runDirectSql = async () => {
    if (!selectedDataset || !sql.trim()) return;
    setQuerying(true);
    try {
      const res = await api.queryDataset(selectedDataset.dataset_id, sql);
      setQueryOut(res);
    } finally {
      setQuerying(false);
    }
  };

  const activeTableMeta = selectedDataset?.tables?.find((t) => t.name === selectedTable);

  return (
    <div className="space-y-6">
      <div className="border-b border-rule pb-4">
        <div className="font-mono text-[11px] uppercase tracking-[0.1em] text-mutedInk">
          Workspace 02 · Local Data Ingestion
        </div>
        <h2 className="font-serif text-3xl font-semibold text-ink mt-1">
          Datasets & File Upload
        </h2>
        <p className="text-[13.5px] text-slateInk mt-1 max-w-2xl">
          Upload <code className="font-mono">.csv</code>,{" "}
          <code className="font-mono">.tsv</code>,{" "}
          <code className="font-mono">.xlsx</code> (all sheets),{" "}
          <code className="font-mono">.json</code>/{" "}
          <code className="font-mono">.jsonl</code>,{" "}
          <code className="font-mono">.sql</code> dumps, or SQLite{" "}
          <code className="font-mono">.db</code> /{" "}
          <code className="font-mono">.sqlite</code> files. Every dataset is
          introspected and guarded with AST-level{" "}
          <code className="font-mono">SELECT</code>-only checks.
        </p>
      </div>

      {/* Upload Dropzone */}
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
          dragOver
            ? "border-ink bg-parchment/80"
            : "border-ruleStrong bg-sheet hover:border-ink"
        }`}
      >
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div className="flex items-start gap-3.5">
            <div className="p-2.5 bg-paper border border-rule rounded-sm">
              <UploadCloud className="w-6 h-6 text-ink" />
            </div>
            <div>
              <div className="text-[14.5px] font-semibold text-ink">
                {uploading
                  ? "Ingesting & introspecting schema..."
                  : "Drop a data or database file here, or browse"}
              </div>
              <div className="font-mono text-[11px] text-slateInk mt-1">
                Supported: CSV · TSV · XLSX · XLSM · JSON · JSONL · SQL · DB · SQLITE (max 50 MB)
              </div>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <input
              type="text"
              value={displayName}
              onChange={(e) => setDisplayName(e.target.value)}
              placeholder="Optional label..."
              className="px-2.5 py-1.5 text-[12.5px] bg-paper border border-rule rounded-sm focus:outline-none focus:border-ink"
            />
            <input
              ref={fileInputRef}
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
              onClick={() => fileInputRef.current?.click()}
              className="px-4 py-2 bg-ink text-white font-mono text-[12px] rounded-sm hover:bg-[#272B31] disabled:opacity-50"
            >
              {uploading ? "Loading..." : "Choose File"}
            </button>
          </div>
        </div>
      </div>

      {uploadError && (
        <div className="border border-vermilion bg-vermilionWash px-4 py-3 rounded-sm text-[13px] text-vermilion flex items-start gap-2">
          <AlertOctagon className="w-4 h-4 shrink-0 mt-0.5" />
          <span>{uploadError}</span>
        </div>
      )}

      {/* Dataset List + Inspector */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        <div className="lg:col-span-4 border border-rule bg-sheet rounded-sm overflow-hidden h-fit">
          <div className="px-4 py-2.5 bg-parchment/70 border-b border-rule font-mono text-[11px] uppercase font-semibold text-ink">
            Uploaded Datasets ({datasets.length})
          </div>

          {datasets.length === 0 ? (
            <div className="p-6 text-center text-[13px] text-slateInk space-y-2">
              <FileSpreadsheet className="w-7 h-7 mx-auto text-mutedInk" />
              <div>No local files uploaded yet.</div>
            </div>
          ) : (
            <div className="divide-y divide-rule/70">
              {datasets.map((ds) => {
                const active = selectedDataset?.dataset_id === ds.dataset_id;
                return (
                  <div
                    key={ds.dataset_id}
                    onClick={() => setSelectedId(ds.dataset_id)}
                    className={`p-3.5 cursor-pointer transition-colors ${
                      active ? "bg-ink text-white" : "hover:bg-paper"
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="text-[13.5px] font-semibold truncate">
                          {ds.name}
                        </div>
                        <div
                          className={`font-mono text-[10.5px] mt-0.5 ${
                            active ? "text-[#C7CCD6]" : "text-mutedInk"
                          }`}
                        >
                          {ds.source_type.toUpperCase()} · {ds.tables.length} table(s) ·{" "}
                          {ds.total_rows.toLocaleString()} rows
                        </div>
                      </div>
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          handleDelete(ds.dataset_id);
                        }}
                        title="Delete dataset"
                        className={`p-1 rounded-sm ${
                          active
                            ? "text-[#C7CCD6] hover:text-white hover:bg-white/10"
                            : "text-vermilion hover:bg-vermilionWash"
                        }`}
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </div>
                    <div className="mt-2.5 flex justify-end">
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          onAskDataset?.(ds.dataset_id);
                        }}
                        className={`inline-flex items-center gap-1 px-2.5 py-1 font-mono text-[11px] rounded-sm border ${
                          active
                            ? "bg-white text-ink border-white"
                            : "bg-paper text-ink border-rule hover:bg-ink hover:text-white"
                        }`}
                      >
                        Ask in Workbench <ArrowUpRight className="w-3 h-3" />
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>

        <div className="lg:col-span-8 space-y-5">
          {selectedDataset ? (
            <>
              {/* Schema & Table Picker */}
              <div className="border border-rule bg-sheet rounded-sm p-4 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-rule pb-2.5">
                  <div className="flex items-center gap-2 font-mono text-[11px] uppercase font-semibold text-ink">
                    <Table2 className="w-4 h-4" />
                    Tables in {selectedDataset.name}
                  </div>
                  <button
                    type="button"
                    onClick={() => onAskDataset?.(selectedDataset.dataset_id)}
                    className="inline-flex items-center gap-1.5 px-3 py-1 bg-ink text-white font-mono text-[11.5px] rounded-sm hover:bg-[#272B31]"
                  >
                    Ask Questions on This Data <ArrowUpRight className="w-3.5 h-3.5" />
                  </button>
                </div>

                <div className="flex flex-wrap gap-1.5">
                  {selectedDataset.tables.map((t) => (
                    <button
                      key={t.name}
                      type="button"
                      onClick={() => {
                        setSelectedTable(t.name);
                        setSql(`SELECT * FROM "${t.name}" LIMIT 25`);
                        loadPreview(selectedDataset.dataset_id, t.name);
                      }}
                      className={`px-3 py-1 font-mono text-[11.5px] rounded-sm border ${
                        selectedTable === t.name
                          ? "bg-ink text-white border-ink"
                          : "bg-paper text-ink border-rule"
                      }`}
                    >
                      {t.name} ({t.row_count.toLocaleString()})
                    </button>
                  ))}
                </div>

                {activeTableMeta && (
                  <div className="flex flex-wrap gap-1.5 pt-1">
                    {activeTableMeta.columns.map((c) => (
                      <span
                        key={c.name}
                        className="px-2 py-0.5 bg-paper border border-rule rounded-sm font-mono text-[11px] text-ink"
                      >
                        {c.name}{" "}
                        <span className="text-mutedInk text-[10px]">{c.type}</span>
                      </span>
                    ))}
                  </div>
                )}
              </div>

              {/* Direct Guardrailed SQL Console */}
              <div className="border border-rule bg-sheet rounded-sm p-4 space-y-3">
                <div className="flex items-center justify-between">
                  <span className="font-mono text-[11px] uppercase tracking-wider font-semibold text-ink">
                    Direct Guardrailed SQLite Console (Read-Only)
                  </span>
                  <button
                    type="button"
                    onClick={runDirectSql}
                    disabled={querying || !sql.trim()}
                    className="inline-flex items-center gap-1.5 px-3.5 py-1.5 bg-ink text-white font-mono text-[11.5px] rounded-sm hover:bg-[#272B31] disabled:opacity-50"
                  >
                    <Play className="w-3 h-3" />
                    {querying ? "Running..." : "Execute Safe SQL"}
                  </button>
                </div>
                <textarea
                  rows={3}
                  value={sql}
                  onChange={(e) => setSql(e.target.value)}
                  spellCheck={false}
                  className="w-full p-3 font-mono text-[12.5px] bg-codeWell text-codeInk border border-[#2B303B] rounded-sm focus:outline-none"
                />
                {queryOut && (
                  <div className="space-y-3">
                    <div
                      className={`px-3 py-2 rounded-sm border font-mono text-[11.5px] flex items-center gap-2 ${
                        queryOut.passed
                          ? "bg-emeraldWash text-emeraldSig border-emeraldSig/30"
                          : "bg-vermilionWash text-vermilion border-vermilion/30"
                      }`}
                    >
                      {queryOut.passed ? (
                        <>
                          <CheckCircle2 className="w-4 h-4" />
                          Guardrails Passed · {queryOut.rows?.length ?? 0} rows returned
                        </>
                      ) : (
                        <>
                          <AlertOctagon className="w-4 h-4" />
                          Blocked: {queryOut.guardrails?.violations?.join("; ")}
                        </>
                      )}
                    </div>
                    {queryOut.rows && <ResultVisualizer rows={queryOut.rows} />}
                  </div>
                )}
              </div>

              {/* Sample Row Preview */}
              {!loadingPreview && previewRows && (
                <ResultVisualizer rows={previewRows} />
              )}
            </>
          ) : (
            <div className="border border-rule bg-sheet rounded-sm p-8 text-center text-[13.5px] text-slateInk">
              Upload a CSV, Excel workbook, SQL dump, or SQLite database to inspect
              its schema, preview rows, and query it in natural language.
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
