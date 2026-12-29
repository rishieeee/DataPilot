import React, { useMemo, useState } from "react";
import {
  useReactTable,
  getCoreRowModel,
  getSortedRowModel,
  getFilteredRowModel,
  getPaginationRowModel,
  flexRender,
} from "@tanstack/react-table";
import {
  BarChart,
  Bar,
  LineChart,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
} from "recharts";
import {
  ArrowUpDown,
  ArrowUp,
  ArrowDown,
  Download,
  Table2,
  BarChart3,
  TrendingUp,
  AlignLeft,
  Copy,
  X,
  ChevronLeft,
  ChevronRight,
} from "lucide-react";
import { toast } from "sonner";

function formatCell(val) {
  if (val === null || val === undefined) return "—";
  if (typeof val === "number") {
    return Number.isInteger(val)
      ? val.toLocaleString()
      : val.toLocaleString(undefined, { maximumFractionDigits: 4 });
  }
  if (typeof val === "object") return JSON.stringify(val);
  return String(val);
}

export default function ResultVisualizer({ rows }) {
  const [view, setView] = useState("table");
  const [chartType, setChartType] = useState("bar");
  const [sorting, setSorting] = useState([]);
  const [globalFilter, setGlobalFilter] = useState("");
  const [selectedMetric, setSelectedMetric] = useState("");
  const [inspectedRow, setInspectedRow] = useState(null);

  const columnKeys = useMemo(() => {
    if (!rows || rows.length === 0) return [];
    const seen = new Set();
    for (const r of rows.slice(0, 20)) {
      Object.keys(r || {}).forEach((k) => seen.add(k));
    }
    return Array.from(seen);
  }, [rows]);

  const chartMeta = useMemo(() => {
    if (!rows || rows.length < 2 || rows.length > 60 || columnKeys.length < 2) {
      return null;
    }
    const labelCol =
      columnKeys.find((c) => typeof rows[0]?.[c] === "string") || columnKeys[0];
    const numericCols = columnKeys.filter(
      (c) => c !== labelCol && typeof rows[0]?.[c] === "number"
    );
    if (numericCols.length === 0) return null;
    const metricCol =
      selectedMetric && numericCols.includes(selectedMetric)
        ? selectedMetric
        : numericCols[0];
    return { labelCol, numericCols, metricCol };
  }, [rows, columnKeys, selectedMetric]);

  const columns = useMemo(
    () =>
      columnKeys.map((key) => ({
        accessorKey: key,
        header: key,
        cell: (info) => formatCell(info.getValue()),
      })),
    [columnKeys]
  );

  const table = useReactTable({
    data: rows || [],
    columns,
    state: { sorting, globalFilter },
    onSortingChange: setSorting,
    onGlobalFilterChange: setGlobalFilter,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
    getFilteredRowModel: getFilteredRowModel(),
    getPaginationRowModel: getPaginationRowModel(),
    initialState: { pagination: { pageSize: 25 } },
  });

  if (!rows) return null;

  const downloadCsv = () => {
    const header = columnKeys.join(",");
    const body = rows
      .map((r) =>
        columnKeys
          .map((c) => `"${String(r?.[c] ?? "").replace(/"/g, '""')}"`)
          .join(",")
      )
      .join("\n");
    const blob = new Blob([`${header}\n${body}`], { type: "text/csv" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "query_results.csv";
    a.click();
    URL.revokeObjectURL(url);
    toast.success(`Exported ${rows.length} rows to CSV`);
  };

  const copyMarkdown = async () => {
    if (!rows.length) return;
    const header = `| ${columnKeys.join(" | ")} |`;
    const sep = `| ${columnKeys.map(() => "---").join(" | ")} |`;
    const body = rows
      .slice(0, 50)
      .map((r) => `| ${columnKeys.map((c) => formatCell(r?.[c])).join(" | ")} |`)
      .join("\n");
    try {
      await navigator.clipboard.writeText(`${header}\n${sep}\n${body}`);
      toast.success("Copied Markdown table to clipboard");
    } catch {
      toast.error("Clipboard blocked by browser");
    }
  };

  const chartData = table.getRowModel().rows.map((r) => r.original).slice(0, 25);

  return (
    <>
      <div className="border border-rule bg-sheet rounded-sm overflow-hidden shadow-[0_1px_2px_rgba(20,22,25,0.04)]">
        <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 border-b border-rule bg-parchment/55">
          <div className="flex items-center gap-3">
            <span className="font-mono text-[11px] uppercase tracking-[0.08em] text-ink font-semibold">
              Result Ledger
            </span>
            <span className="px-2 py-0.5 bg-sheet border border-rule rounded-sm font-mono text-[11px] text-slateInk tabular-nums">
              {table.getFilteredRowModel().rows.length} / {rows.length}{" "}
              {rows.length === 1 ? "row" : "rows"}
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {rows.length > 5 && (
              <input
                type="text"
                value={globalFilter ?? ""}
                onChange={(e) => setGlobalFilter(e.target.value)}
                placeholder="Search results..."
                className="px-2.5 py-1 text-[12px] border border-rule rounded-sm bg-sheet focus:outline-none focus:border-ink"
              />
            )}

            {chartMeta && (
              <div className="inline-flex border border-rule rounded-sm overflow-hidden bg-sheet">
                <button
                  type="button"
                  onClick={() => setView("table")}
                  className={`inline-flex items-center gap-1 px-2.5 py-1 text-[11px] font-mono ${
                    view === "table" ? "bg-ink text-white" : "text-slateInk hover:bg-paper"
                  }`}
                >
                  <Table2 className="w-3 h-3" /> Table
                </button>
                <button
                  type="button"
                  onClick={() => setView("chart")}
                  className={`inline-flex items-center gap-1 px-2.5 py-1 text-[11px] font-mono ${
                    view === "chart" ? "bg-ink text-white" : "text-slateInk hover:bg-paper"
                  }`}
                >
                  <BarChart3 className="w-3 h-3" /> Chart
                </button>
              </div>
            )}

            {rows.length > 0 && (
              <>
                <button
                  type="button"
                  onClick={copyMarkdown}
                  className="inline-flex items-center gap-1 px-2.5 py-1 text-[11px] font-mono border border-rule rounded-sm bg-sheet hover:bg-paper text-ink"
                  title="Copy as Markdown table"
                >
                  <Copy className="w-3 h-3" /> MD
                </button>
                <button
                  type="button"
                  onClick={downloadCsv}
                  className="inline-flex items-center gap-1 px-2.5 py-1 text-[11px] font-mono border border-rule rounded-sm bg-sheet hover:bg-paper text-ink"
                >
                  <Download className="w-3 h-3" /> CSV
                </button>
              </>
            )}
          </div>
        </div>

        {rows.length === 0 ? (
          <div className="p-6 text-center text-[13px] text-slateInk">
            Query executed cleanly and returned 0 rows.
          </div>
        ) : view === "chart" && chartMeta ? (
          <div className="p-4 space-y-3 bg-sheet">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-1.5">
                {[
                  { id: "bar", label: "Bar", Icon: BarChart3 },
                  { id: "horizontal", label: "Ranking", Icon: AlignLeft },
                  { id: "line", label: "Trend", Icon: TrendingUp },
                ].map(({ id, label, Icon }) => (
                  <button
                    key={id}
                    type="button"
                    onClick={() => setChartType(id)}
                    className={`inline-flex items-center gap-1 px-2.5 py-1 font-mono text-[11px] rounded-sm border ${
                      chartType === id
                        ? "bg-ink text-white border-ink"
                        : "bg-paper text-slateInk border-rule hover:border-ink"
                    }`}
                  >
                    <Icon className="w-3 h-3" /> {label}
                  </button>
                ))}
              </div>
              {chartMeta.numericCols.length > 1 && (
                <select
                  value={chartMeta.metricCol}
                  onChange={(e) => setSelectedMetric(e.target.value)}
                  className="px-2.5 py-1 font-mono text-[11px] bg-paper border border-rule rounded-sm text-ink"
                >
                  {chartMeta.numericCols.map((mc) => (
                    <option key={mc} value={mc}>
                      Metric: {mc}
                    </option>
                  ))}
                </select>
              )}
            </div>

            <div className="h-72">
              <ResponsiveContainer width="100%" height="100%">
                {chartType === "line" ? (
                  <LineChart data={chartData} margin={{ top: 10, right: 16, left: 12, bottom: 28 }}>
                    <CartesianGrid strokeDasharray="2 2" stroke="#E5E0D5" vertical={false} />
                    <XAxis
                      dataKey={chartMeta.labelCol}
                      tick={{ fontSize: 11, fill: "#525866" }}
                      interval={0}
                      angle={chartData.length > 7 ? -20 : 0}
                      textAnchor={chartData.length > 7 ? "end" : "middle"}
                      height={50}
                    />
                    <YAxis tick={{ fontSize: 11, fill: "#525866", fontFamily: "JetBrains Mono" }} width={72} />
                    <Tooltip
                      contentStyle={{
                        backgroundColor: "#181A1F",
                        border: "1px solid #2B303B",
                        color: "#F3EFE6",
                        fontFamily: "JetBrains Mono",
                        fontSize: "12px",
                      }}
                    />
                    <Line
                      type="monotone"
                      dataKey={chartMeta.metricCol}
                      stroke="#0E7C5B"
                      strokeWidth={2.2}
                      dot={{ r: 3.5, fill: "#141619" }}
                    />
                  </LineChart>
                ) : chartType === "horizontal" ? (
                  <BarChart
                    data={chartData}
                    layout="vertical"
                    margin={{ top: 8, right: 20, left: 24, bottom: 8 }}
                  >
                    <CartesianGrid strokeDasharray="2 2" stroke="#E5E0D5" horizontal={false} />
                    <XAxis type="number" tick={{ fontSize: 11, fill: "#525866", fontFamily: "JetBrains Mono" }} />
                    <YAxis
                      type="category"
                      dataKey={chartMeta.labelCol}
                      width={120}
                      tick={{ fontSize: 11, fill: "#141619" }}
                    />
                    <Tooltip
                      contentStyle={{
                        backgroundColor: "#181A1F",
                        border: "1px solid #2B303B",
                        color: "#F3EFE6",
                        fontFamily: "JetBrains Mono",
                        fontSize: "12px",
                      }}
                    />
                    <Bar dataKey={chartMeta.metricCol} fill="#2557A7" radius={[0, 2, 2, 0]} />
                  </BarChart>
                ) : (
                  <BarChart data={chartData} margin={{ top: 10, right: 16, left: 12, bottom: 28 }}>
                    <CartesianGrid strokeDasharray="2 2" stroke="#E5E0D5" vertical={false} />
                    <XAxis
                      dataKey={chartMeta.labelCol}
                      tick={{ fontSize: 11, fill: "#525866" }}
                      interval={0}
                      angle={chartData.length > 7 ? -20 : 0}
                      textAnchor={chartData.length > 7 ? "end" : "middle"}
                      height={50}
                    />
                    <YAxis tick={{ fontSize: 11, fill: "#525866", fontFamily: "JetBrains Mono" }} width={72} />
                    <Tooltip
                      contentStyle={{
                        backgroundColor: "#181A1F",
                        border: "1px solid #2B303B",
                        color: "#F3EFE6",
                        fontFamily: "JetBrains Mono",
                        fontSize: "12px",
                      }}
                    />
                    <Bar dataKey={chartMeta.metricCol} fill="#0E7C5B" radius={[2, 2, 0, 0]} />
                  </BarChart>
                )}
              </ResponsiveContainer>
            </div>
          </div>
        ) : (
          <>
            <div className="overflow-auto max-h-[420px]">
              <table className="w-full text-left border-collapse text-[12.5px]">
                <thead className="sticky top-0 bg-paper border-b border-rule z-10">
                  {table.getHeaderGroups().map((hg) => (
                    <tr key={hg.id}>
                      {hg.headers.map((header) => {
                        const sorted = header.column.getIsSorted();
                        return (
                          <th
                            key={header.id}
                            onClick={header.column.getToggleSortingHandler()}
                            className="px-3.5 py-2 font-mono text-[11px] font-semibold text-slateInk uppercase tracking-wider cursor-pointer hover:text-ink select-none whitespace-nowrap"
                          >
                            <span className="inline-flex items-center gap-1">
                              {flexRender(header.column.columnDef.header, header.getContext())}
                              {sorted === "asc" ? (
                                <ArrowUp className="w-3 h-3 text-ink" />
                              ) : sorted === "desc" ? (
                                <ArrowDown className="w-3 h-3 text-ink" />
                              ) : (
                                <ArrowUpDown className="w-3 h-3 opacity-35" />
                              )}
                            </span>
                          </th>
                        );
                      })}
                    </tr>
                  ))}
                </thead>
                <tbody className="divide-y divide-rule/60">
                  {table.getRowModel().rows.map((row) => (
                    <tr
                      key={row.id}
                      onClick={() => setInspectedRow(row.original)}
                      title="Click row to inspect full record"
                      className="hover:bg-parchment/55 transition-colors cursor-pointer"
                    >
                      {row.getVisibleCells().map((cell) => {
                        const val = cell.getValue();
                        const isNum = typeof val === "number";
                        return (
                          <td
                            key={cell.id}
                            className={`px-3.5 py-2 whitespace-nowrap max-w-xs truncate ${
                              isNum ? "font-mono tabular-nums text-ink" : "text-ink"
                            }`}
                          >
                            {flexRender(cell.column.columnDef.cell, cell.getContext())}
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {table.getPageCount() > 1 && (
              <div className="px-4 py-2 border-t border-rule bg-paper/70 flex items-center justify-between text-[11.5px] font-mono text-slateInk">
                <span>
                  Page {table.getState().pagination.pageIndex + 1} of {table.getPageCount()}
                </span>
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    disabled={!table.getCanPreviousPage()}
                    onClick={() => table.previousPage()}
                    className="p-1 border border-rule rounded-sm bg-sheet disabled:opacity-40 hover:border-ink"
                  >
                    <ChevronLeft className="w-3.5 h-3.5" />
                  </button>
                  <button
                    type="button"
                    disabled={!table.getCanNextPage()}
                    onClick={() => table.nextPage()}
                    className="p-1 border border-rule rounded-sm bg-sheet disabled:opacity-40 hover:border-ink"
                  >
                    <ChevronRight className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>
            )}
          </>
        )}
      </div>

      {/* Row / Document Inspector Modal */}
      {inspectedRow && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-ink/35 backdrop-blur-[1px]"
          onClick={() => setInspectedRow(null)}
        >
          <div
            className="w-full max-w-lg bg-sheet border border-ink rounded-sm shadow-2xl overflow-hidden"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="px-4 py-3 border-b border-rule bg-parchment/70 flex items-center justify-between">
              <span className="font-mono text-[11px] uppercase tracking-wider font-semibold text-ink">
                Record Inspector
              </span>
              <button
                type="button"
                onClick={() => setInspectedRow(null)}
                className="p-1 border border-rule rounded-sm bg-sheet hover:bg-paper"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            </div>
            <pre className="p-4 bg-codeWell text-codeInk font-mono text-[12px] max-h-96 overflow-auto">
              {JSON.stringify(inspectedRow, null, 2)}
            </pre>
          </div>
        </div>
      )}
    </>
  );
}
