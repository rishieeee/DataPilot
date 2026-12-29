import React, { useEffect, useMemo, useState } from "react";
import {
  Play,
  Plus,
  Trash2,
  Shield,
  ShieldAlert,
  AlertTriangle,
  Database,
} from "lucide-react";
import { api } from "../api/client.js";
import JoinGraphSvg from "../components/JoinGraphSvg.jsx";
import SqlWell from "../components/SqlWell.jsx";

const OPERATORS = ["=", "!=", ">", ">=", "<", "<=", "in", "not in", "between", "is null", "is not null"];

export default function SemanticStudioView() {
  const [model, setModel] = useState(null);
  const [subTab, setSubTab] = useState("compiler");
  const [selectedEntity, setSelectedEntity] = useState(null);

  // Intent Compiler state
  const [measure, setMeasure] = useState("total_revenue");
  const [dimensions, setDimensions] = useState(["product_category"]);
  const [filters, setFilters] = useState([]);
  const [timeStart, setTimeStart] = useState("20160801");
  const [timeEnd, setTimeEnd] = useState("20160831");
  const [useTimeRange, setUseTimeRange] = useState(false);
  const [orderDir, setOrderDir] = useState("desc");
  const [orderByMeasure, setOrderByMeasure] = useState(true);
  const [limit, setLimit] = useState(10);

  // Layer 2 RLS simulation
  const [applySecurity, setApplySecurity] = useState(true);
  const [tenantId, setTenantId] = useState("acme-apac");
  const [region, setRegion] = useState("APAC");
  const [compileOut, setCompileOut] = useState(null);
  const [compiling, setCompiling] = useState(false);

  // Schema explorer filter
  const [schemaTable, setSchemaTable] = useState("");

  useEffect(() => {
    api.getModel().then((d) => {
      setModel(d);
      if (d.schema?.tables?.length) {
        setSchemaTable(d.schema.tables[0].fqn);
      }
    });
  }, []);

  const currentMeasure = useMemo(
    () => model?.measures?.find((m) => m.name === measure),
    [model, measure]
  );

  const needsPartition = useMemo(() => {
    if (!model) return false;
    const base = currentMeasure?.base_entity;
    const dimEnts = dimensions.map(
      (dn) => model.dimensions.find((d) => d.name === dn)?.entity
    );
    const touched = new Set([base, ...dimEnts].filter(Boolean));
    return model.entities.some((e) => touched.has(e.name) && e.partition?.required);
  }, [model, currentMeasure, dimensions]);

  const runCompile = async () => {
    setCompiling(true);
    const intent = {
      measure,
      dimensions,
      filters: filters.map((f) => {
        let val = f.value;
        if (f.operator === "in" || f.operator === "not in" || f.operator === "between") {
          val = String(f.value)
            .split(",")
            .map((s) => s.trim())
            .filter(Boolean);
        }
        return {
          field: f.field,
          operator: f.operator,
          ...(f.operator === "is null" || f.operator === "is not null" ? {} : { value: val }),
        };
      }),
      ...(useTimeRange ? { time_range: { start: timeStart, end: timeEnd } } : {}),
      ...(orderByMeasure ? { order_by: { field: "measure", direction: orderDir } } : {}),
      limit: Number(limit) || 100,
    };

    try {
      const res = await api.compilePreview({
        intent,
        on_behalf_of: applySecurity ? { tenant_id: tenantId, region } : null,
      });
      setCompileOut(res);
    } finally {
      setCompiling(false);
    }
  };

  useEffect(() => {
    if (model) {
      runCompile();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [model]);

  if (!model) {
    return (
      <div className="p-8 border border-rule bg-sheet rounded-sm font-mono text-sm text-slateInk">
        Loading semantic_model.yaml & schema context...
      </div>
    );
  }

  const toggleDim = (dName) => {
    setDimensions((prev) =>
      prev.includes(dName) ? prev.filter((x) => x !== dName) : [...prev, dName]
    );
  };

  const activeSchemaTable = model.schema?.tables?.find((t) => t.fqn === schemaTable);

  return (
    <div className="space-y-6">
      <div className="border-b border-rule pb-4 flex flex-wrap items-end justify-between gap-4">
        <div>
          <div className="font-mono text-[11px] uppercase tracking-[0.1em] text-mutedInk">
            Workspace 03 · Layers 1 & 2 Deterministic Core
          </div>
          <h2 className="font-serif text-3xl font-semibold text-ink mt-1">
            Semantic Model & Compiler Studio
          </h2>
          <p className="text-[13.5px] text-slateInk mt-1 max-w-2xl">
            Inspect <code className="font-mono">semantic_model.yaml</code> (v
            {model.version}), trace BFS join resolution, and dry-compile intents
            with AST row-level security injection — zero LLM calls.
          </p>
        </div>

        <div className="flex border border-rule rounded-sm overflow-hidden bg-sheet">
          {[
            { id: "compiler", label: "Intent Compiler & RLS" },
            { id: "catalog", label: "Glossary & Policies" },
            { id: "schema", label: "Schema & 315× Compaction" },
          ].map((t) => (
            <button
              key={t.id}
              type="button"
              onClick={() => setSubTab(t.id)}
              className={`px-3.5 py-1.5 font-mono text-[11.5px] ${
                subTab === t.id
                  ? "bg-ink text-white"
                  : "text-slateInk hover:bg-paper"
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>
      </div>

      {/* Interactive SVG Join Graph (shown on Compiler and Catalog tabs) */}
      {subTab !== "schema" && (
        <div className="space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="font-mono text-[11px] uppercase tracking-[0.08em] text-slateInk font-medium">
              Certified Entity & Join Graph ({model.entities.length} entities ·{" "}
              {model.joins.length} joins)
            </span>
            <div className="flex items-center gap-3 font-mono text-[11px] text-mutedInk">
              <span className="inline-flex items-center gap-1">
                <span className="w-2.5 h-2.5 inline-block bg-cobaltWash border border-cobalt rounded-sm" />{" "}
                Row-Policy Guarded
              </span>
              <span className="inline-flex items-center gap-1">
                <span className="w-2.5 h-2.5 inline-block bg-ochreWash border border-ochre rounded-sm" />{" "}
                Partition Required
              </span>
              <span className="inline-flex items-center gap-1">
                <span className="w-4 h-0.5 inline-block bg-emeraldSig" /> Active Join Path
              </span>
            </div>
          </div>
          <JoinGraphSvg
            entities={model.entities}
            joins={model.joins}
            highlightedEdges={compileOut?.proven_join_path || []}
            selectedEntity={selectedEntity}
            onSelectEntity={(ent) =>
              setSelectedEntity((prev) => (prev === ent ? null : ent))
            }
          />
        </div>
      )}

      {subTab === "compiler" && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
          {/* Form Builder */}
          <div className="lg:col-span-5 border border-rule bg-sheet rounded-sm p-4 space-y-4">
            <div className="font-mono text-[11px] uppercase tracking-[0.08em] font-semibold text-ink border-b border-rule pb-2">
              Semantic Intent Builder
            </div>

            <div>
              <label className="block font-mono text-[11px] uppercase text-slateInk mb-1">
                Certified Measure
              </label>
              <select
                value={measure}
                onChange={(e) => setMeasure(e.target.value)}
                className="w-full px-3 py-2 text-[13px] font-mono bg-paper border border-ruleStrong rounded-sm"
              >
                {model.measures.map((m) => (
                  <option key={m.name} value={m.name}>
                    {m.name} ({m.base_entity})
                  </option>
                ))}
              </select>
              {currentMeasure?.description && (
                <p className="text-[11.5px] text-slateInk mt-1">
                  {currentMeasure.description}
                </p>
              )}
            </div>

            <div>
              <label className="block font-mono text-[11px] uppercase text-slateInk mb-1.5">
                Group-By Dimensions ({dimensions.length} selected)
              </label>
              <div className="flex flex-wrap gap-1.5 max-h-36 overflow-y-auto p-2 bg-paper border border-rule rounded-sm">
                {model.dimensions.map((d) => {
                  const active = dimensions.includes(d.name);
                  return (
                    <button
                      key={d.name}
                      type="button"
                      onClick={() => toggleDim(d.name)}
                      className={`px-2 py-0.5 font-mono text-[11px] rounded-sm border transition-colors ${
                        active
                          ? "bg-ink text-white border-ink"
                          : "bg-sheet text-slateInk border-rule hover:border-ink"
                      }`}
                    >
                      {d.name}
                    </button>
                  );
                })}
              </div>
            </div>

            {/* Filters Builder */}
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <label className="font-mono text-[11px] uppercase text-slateInk">
                  Dimension Filters
                </label>
                <button
                  type="button"
                  onClick={() =>
                    setFilters((f) => [
                      ...f,
                      {
                        field: model.dimensions[0]?.name || "product_category",
                        operator: "=",
                        value: "",
                      },
                    ])
                  }
                  className="inline-flex items-center gap-1 px-2 py-0.5 font-mono text-[11px] border border-rule rounded-sm bg-paper hover:bg-parchment"
                >
                  <Plus className="w-3 h-3" /> Add Filter
                </button>
              </div>
              {filters.map((flt, idx) => (
                <div key={idx} className="grid grid-cols-12 gap-1.5 items-center">
                  <select
                    value={flt.field}
                    onChange={(e) =>
                      setFilters((arr) =>
                        arr.map((x, i) => (i === idx ? { ...x, field: e.target.value } : x))
                      )
                    }
                    className="col-span-5 px-2 py-1 text-[11.5px] font-mono bg-paper border border-rule rounded-sm"
                  >
                    {model.dimensions.map((d) => (
                      <option key={d.name} value={d.name}>
                        {d.name}
                      </option>
                    ))}
                  </select>
                  <select
                    value={flt.operator}
                    onChange={(e) =>
                      setFilters((arr) =>
                        arr.map((x, i) =>
                          i === idx ? { ...x, operator: e.target.value } : x
                        )
                      )
                    }
                    className="col-span-3 px-1.5 py-1 text-[11.5px] font-mono bg-paper border border-rule rounded-sm"
                  >
                    {OPERATORS.map((op) => (
                      <option key={op} value={op}>
                        {op}
                      </option>
                    ))}
                  </select>
                  <input
                    type="text"
                    value={flt.value}
                    disabled={
                      flt.operator === "is null" || flt.operator === "is not null"
                    }
                    onChange={(e) =>
                      setFilters((arr) =>
                        arr.map((x, i) => (i === idx ? { ...x, value: e.target.value } : x))
                      )
                    }
                    placeholder="value (csv for in)"
                    className="col-span-3 px-2 py-1 text-[11.5px] font-mono bg-paper border border-rule rounded-sm disabled:opacity-40"
                  />
                  <button
                    type="button"
                    onClick={() =>
                      setFilters((arr) => arr.filter((_, i) => i !== idx))
                    }
                    className="col-span-1 p-1 text-vermilion hover:bg-vermilionWash rounded-sm"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              ))}
            </div>

            {/* Partition Time Range */}
            <div className="p-3 bg-paper border border-rule rounded-sm space-y-2">
              <div className="flex items-center justify-between">
                <label className="inline-flex items-center gap-2 text-[12px] font-medium text-ink">
                  <input
                    type="checkbox"
                    checked={useTimeRange}
                    onChange={(e) => setUseTimeRange(e.target.checked)}
                  />
                  Include <code className="font-mono">time_range</code> (_TABLE_SUFFIX)
                </label>
                {needsPartition && !useTimeRange && (
                  <span className="font-mono text-[10px] text-ochre bg-ochreWash px-1.5 py-0.5 border border-ochre/30 rounded-sm">
                    REQUIRED BY ga_sessions
                  </span>
                )}
              </div>
              {useTimeRange && (
                <div className="grid grid-cols-2 gap-2">
                  <input
                    type="text"
                    value={timeStart}
                    onChange={(e) => setTimeStart(e.target.value)}
                    placeholder="YYYYMMDD"
                    className="px-2.5 py-1 font-mono text-[12px] bg-sheet border border-rule rounded-sm"
                  />
                  <input
                    type="text"
                    value={timeEnd}
                    onChange={(e) => setTimeEnd(e.target.value)}
                    placeholder="YYYYMMDD"
                    className="px-2.5 py-1 font-mono text-[12px] bg-sheet border border-rule rounded-sm"
                  />
                </div>
              )}
            </div>

            {/* Order & Limit */}
            <div className="grid grid-cols-3 gap-2 items-end">
              <label className="text-[11.5px] font-mono text-slateInk">
                Order by measure
                <select
                  value={orderByMeasure ? orderDir : "none"}
                  onChange={(e) => {
                    if (e.target.value === "none") setOrderByMeasure(false);
                    else {
                      setOrderByMeasure(true);
                      setOrderDir(e.target.value);
                    }
                  }}
                  className="mt-1 w-full px-2 py-1.5 bg-paper border border-rule rounded-sm text-ink"
                >
                  <option value="desc">DESC</option>
                  <option value="asc">ASC</option>
                  <option value="none">None</option>
                </select>
              </label>
              <label className="text-[11.5px] font-mono text-slateInk">
                LIMIT
                <input
                  type="number"
                  min={1}
                  max={500}
                  value={limit}
                  onChange={(e) => setLimit(e.target.value)}
                  className="mt-1 w-full px-2 py-1.5 bg-paper border border-rule rounded-sm text-ink tabular-nums"
                />
              </label>
              <button
                type="button"
                onClick={runCompile}
                disabled={compiling}
                className="px-3 py-1.5 bg-ink text-white font-mono text-[12px] rounded-sm hover:bg-[#272B31] inline-flex items-center justify-center gap-1.5"
              >
                <Play className="w-3.5 h-3.5" />
                {compiling ? "..." : "Compile"}
              </button>
            </div>

            {/* Layer 2 RLS Identity Toggle */}
            <div className="p-3 bg-cobaltWash/40 border border-cobalt/30 rounded-sm space-y-2">
              <label className="flex items-center gap-2 text-[12px] font-semibold text-cobalt">
                <input
                  type="checkbox"
                  checked={applySecurity}
                  onChange={(e) => setApplySecurity(e.target.checked)}
                />
                <Shield className="w-3.5 h-3.5" />
                Apply Layer 2 Row-Level Security AST Rewrite
              </label>
              {applySecurity && (
                <div className="grid grid-cols-2 gap-2">
                  <input
                    type="text"
                    value={tenantId}
                    onChange={(e) => setTenantId(e.target.value)}
                    placeholder="tenant_id"
                    className="px-2 py-1 font-mono text-[11.5px] bg-sheet border border-rule rounded-sm"
                  />
                  <div className="flex gap-1">
                    <input
                      type="text"
                      value={region}
                      onChange={(e) => setRegion(e.target.value)}
                      placeholder="AMER/EMEA/APAC"
                      className="w-full px-2 py-1 font-mono text-[11.5px] bg-sheet border border-rule rounded-sm"
                    />
                  </div>
                </div>
              )}
            </div>
          </div>

          {/* Compiler & AST Security Output */}
          <div className="lg:col-span-7 space-y-4">
            {compileOut && !compileOut.compiled && !compileOut.security_denied && (
              <div className="border border-vermilion bg-vermilionWash p-4 rounded-sm space-y-1.5">
                <div className="flex items-center gap-2 font-mono text-xs font-semibold text-vermilion uppercase">
                  <AlertTriangle className="w-4 h-4" />
                  {compileOut.error_type}
                </div>
                <p className="text-[13px] text-ink font-mono">
                  {compileOut.error_message}
                </p>
              </div>
            )}

            {compileOut?.security_denied && (
              <div className="border border-vermilion bg-vermilionWash p-4 rounded-sm space-y-1.5">
                <div className="flex items-center gap-2 font-mono text-xs font-semibold text-vermilion uppercase">
                  <ShieldAlert className="w-4 h-4" />
                  Layer 2 Access Denied (SecurityContextError)
                </div>
                <p className="text-[13px] text-ink">{compileOut.security_error}</p>
              </div>
            )}

            {compileOut?.base_sql && (
              <SqlWell
                code={compileOut.base_sql}
                label="LAYER 1 · COMPILED SQL (PRE-SECURITY AST)"
                language="sql"
                badge={
                  compileOut.proven_join_path?.length > 0 ? (
                    <span className="px-1.5 py-0.5 text-[10px] font-mono bg-emeraldWash text-emeraldSig rounded-sm">
                      {compileOut.proven_join_path.length} join(s)
                    </span>
                  ) : null
                }
              />
            )}

            {compileOut?.secured_sql && (
              <SqlWell
                code={compileOut.secured_sql}
                label={
                  compileOut.security_applied
                    ? `LAYER 2 · AST WITH ROW SECURITY (region=${region})`
                    : "LAYER 2 · NO POLICY-GUARDED ENTITY IN SCOPE (UNCHANGED)"
                }
                language="sql"
                badge={
                  <span
                    className={`px-1.5 py-0.5 text-[10px] font-mono rounded-sm ${
                      compileOut.security_applied
                        ? "bg-cobaltWash text-cobalt"
                        : "bg-[#2B303B] text-[#C7CCD6]"
                    }`}
                  >
                    {compileOut.security_applied ? "AST REWRITTEN" : "PASSTHROUGH"}
                  </span>
                }
              />
            )}
          </div>
        </div>
      )}

      {subTab === "catalog" && (
        <div className="space-y-5">
          {selectedEntity && (
            <div className="px-4 py-2.5 bg-ink text-white rounded-sm flex items-center justify-between font-mono text-[12px]">
              <span>Filtering catalog by entity: {selectedEntity}</span>
              <button
                type="button"
                onClick={() => setSelectedEntity(null)}
                className="underline"
              >
                Clear filter
              </button>
            </div>
          )}

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
            {/* Certified Measures */}
            <div className="border border-rule bg-sheet rounded-sm overflow-hidden">
              <div className="px-4 py-2.5 bg-parchment/70 border-b border-rule font-mono text-[11px] uppercase font-semibold">
                Certified Measures ({model.measures.length})
              </div>
              <div className="divide-y divide-rule/70 max-h-[420px] overflow-y-auto">
                {model.measures
                  .filter((m) => !selectedEntity || m.base_entity === selectedEntity)
                  .map((m) => (
                    <div key={m.name} className="p-3.5 space-y-1">
                      <div className="flex items-center justify-between">
                        <span className="font-mono text-[13px] font-semibold text-ink">
                          {m.name}
                        </span>
                        <span className="font-mono text-[11px] px-1.5 py-0.5 bg-paper border border-rule rounded-sm">
                          {m.base_entity}
                        </span>
                      </div>
                      <div className="font-mono text-[11.5px] text-emeraldSig bg-emeraldWash/50 px-2 py-1 rounded-sm">
                        {m.formula}
                      </div>
                      {m.description && (
                        <p className="text-[12px] text-slateInk">{m.description}</p>
                      )}
                    </div>
                  ))}
              </div>
            </div>

            {/* Certified Dimensions */}
            <div className="border border-rule bg-sheet rounded-sm overflow-hidden">
              <div className="px-4 py-2.5 bg-parchment/70 border-b border-rule font-mono text-[11px] uppercase font-semibold">
                Certified Dimensions ({model.dimensions.length})
              </div>
              <div className="divide-y divide-rule/70 max-h-[420px] overflow-y-auto">
                {model.dimensions
                  .filter((d) => !selectedEntity || d.entity === selectedEntity)
                  .map((d) => (
                    <div key={d.name} className="p-3.5 space-y-1">
                      <div className="flex items-center justify-between">
                        <span className="font-mono text-[13px] font-semibold text-ink">
                          {d.name}
                        </span>
                        <span className="font-mono text-[11px] text-slateInk">
                          {d.type} · {d.source}
                        </span>
                      </div>
                      {d.expression && (
                        <div className="font-mono text-[11px] text-cobalt bg-cobaltWash/40 px-2 py-0.5 rounded-sm">
                          expr: {d.expression}
                        </div>
                      )}
                      {d.description && (
                        <p className="text-[12px] text-slateInk">{d.description}</p>
                      )}
                    </div>
                  ))}
              </div>
            </div>
          </div>

          {/* Row Policies & Region Mapping */}
          <div className="border border-rule bg-sheet rounded-sm p-4 space-y-3">
            <div className="font-mono text-[11px] uppercase tracking-wider font-semibold text-ink">
              Layer 2 Row-Level Security Policies & Region Expansion
            </div>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
              {model.regions.map((r) => (
                <div key={r.region} className="p-3 bg-paper border border-rule rounded-sm">
                  <div className="flex items-center justify-between mb-1.5">
                    <span className="font-mono text-xs font-semibold text-cobalt">
                      {r.region}
                    </span>
                    <span className="font-mono text-[11px] text-mutedInk">
                      {r.country_count} countries
                    </span>
                  </div>
                  <div className="text-[11.5px] text-slateInk leading-relaxed max-h-24 overflow-y-auto">
                    {r.countries.join(", ")}
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {subTab === "schema" && (
        <div className="space-y-5">
          {/* 315x Compaction Telemetry */}
          <div className="grid grid-cols-1 sm:grid-cols-4 gap-4">
            <div className="border border-rule bg-sheet p-4 rounded-sm">
              <div className="font-mono text-[10.5px] uppercase text-mutedInk">
                Naive GA Introspection (366 shards)
              </div>
              <div className="font-mono text-2xl font-semibold text-vermilion tabular-nums mt-1">
                1,235,616
              </div>
              <div className="text-[11.5px] text-slateInk">tokens (overflows window)</div>
            </div>
            <div className="border border-rule bg-sheet p-4 rounded-sm">
              <div className="font-mono text-[10.5px] uppercase text-mutedInk">
                Wildcard Collapsed Schema
              </div>
              <div className="font-mono text-2xl font-semibold text-emeraldSig tabular-nums mt-1">
                {model.schema.full_approx_tokens?.toLocaleString() || "3,921"}
              </div>
              <div className="text-[11.5px] text-slateInk">tokens (315× smaller)</div>
            </div>
            <div className="border border-rule bg-sheet p-4 rounded-sm">
              <div className="font-mono text-[10.5px] uppercase text-mutedInk">
                Compacted Prompt Schema
              </div>
              <div className="font-mono text-2xl font-semibold text-ink tabular-nums mt-1">
                {model.schema.compacted_approx_tokens?.toLocaleString() || "—"}
              </div>
              <div className="text-[11.5px] text-slateInk">
                strategy: {model.schema.compacted_strategy}
              </div>
            </div>
            <div className="border border-rule bg-sheet p-4 rounded-sm">
              <div className="font-mono text-[10.5px] uppercase text-mutedInk">
                Corpus Totals
              </div>
              <div className="font-mono text-2xl font-semibold text-ink tabular-nums mt-1">
                {model.schema.table_count} / {model.schema.total_columns}
              </div>
              <div className="text-[11.5px] text-slateInk">tables / columns</div>
            </div>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
            <div className="lg:col-span-5 border border-rule bg-sheet rounded-sm overflow-hidden">
              <div className="px-4 py-2.5 bg-parchment/70 border-b border-rule font-mono text-[11px] uppercase font-semibold">
                Introspected Tables
              </div>
              <div className="divide-y divide-rule/70">
                {model.schema.tables.map((t) => (
                  <button
                    key={t.fqn}
                    type="button"
                    onClick={() => setSchemaTable(t.fqn)}
                    className={`w-full text-left px-4 py-2.5 flex items-center justify-between transition-colors ${
                      schemaTable === t.fqn
                        ? "bg-ink text-white"
                        : "hover:bg-paper text-ink"
                    }`}
                  >
                    <div>
                      <div className="font-mono text-[12px] font-semibold">
                        {t.name}
                      </div>
                      <div
                        className={`font-mono text-[10.5px] ${
                          schemaTable === t.fqn ? "text-[#C7CCD6]" : "text-mutedInk"
                        }`}
                      >
                        {t.dataset}
                      </div>
                    </div>
                    <div className="text-right font-mono text-[11px] tabular-nums">
                      <div>{t.column_count} cols</div>
                      {t.num_rows !== null && (
                        <div className="opacity-70">{t.num_rows.toLocaleString()} rows</div>
                      )}
                    </div>
                  </button>
                ))}
              </div>
            </div>

            <div className="lg:col-span-7 border border-rule bg-sheet rounded-sm overflow-hidden">
              <div className="px-4 py-2.5 bg-parchment/70 border-b border-rule flex items-center justify-between">
                <span className="font-mono text-[11px] uppercase font-semibold flex items-center gap-1.5">
                  <Database className="w-3.5 h-3.5" />
                  {activeSchemaTable?.fqn || "Select a table"}
                </span>
                <span className="font-mono text-[11px] text-slateInk">
                  {activeSchemaTable?.column_count || 0} columns
                </span>
              </div>
              <div className="max-h-96 overflow-y-auto divide-y divide-rule/50">
                {activeSchemaTable?.columns.map((c) => (
                  <div
                    key={c.name}
                    className="px-4 py-1.5 flex items-center justify-between font-mono text-[12px]"
                  >
                    <span className="text-ink">{c.name}</span>
                    <span className="text-slateInk text-[11px]">
                      {c.type} {c.mode !== "NULLABLE" ? `· ${c.mode}` : ""}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
