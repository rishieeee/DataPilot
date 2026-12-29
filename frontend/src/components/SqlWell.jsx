import React, { useState } from "react";
import { Check, Copy } from "lucide-react";

const SQL_KEYWORDS = new Set([
  "SELECT", "FROM", "WHERE", "JOIN", "INNER", "LEFT", "RIGHT", "ON",
  "GROUP", "BY", "ORDER", "ASC", "DESC", "LIMIT", "HAVING", "AND", "OR",
  "NOT", "IN", "BETWEEN", "IS", "NULL", "AS", "WITH", "COUNT", "COUNTIF",
  "SUM", "AVG", "MAX", "MIN", "ROUND", "SAFE_DIVIDE", "NULLIF",
  "TIMESTAMP_DIFF", "FORMAT_TIMESTAMP", "DELETE", "DROP", "INSERT",
  "UPDATE", "CREATE", "RETURNING", "TRUE", "FALSE",
]);

function highlightSqlLine(line) {
  const tokens = line.split(/(\s+|,|'[^']*'|`[^`]*`|\(|\))/g);
  return tokens.map((tok, i) => {
    if (!tok) return null;
    if (tok.startsWith("'") && tok.endsWith("'")) {
      return (
        <span key={i} className="text-amber-300">
          {tok}
        </span>
      );
    }
    if (tok.startsWith("`") && tok.endsWith("`")) {
      return (
        <span key={i} className="text-emerald-300">
          {tok}
        </span>
      );
    }
    if (SQL_KEYWORDS.has(tok.toUpperCase())) {
      return (
        <span key={i} className="text-sky-300 font-medium">
          {tok}
        </span>
      );
    }
    if (/^\d+(\.\d+)?$/.test(tok)) {
      return (
        <span key={i} className="text-orange-300">
          {tok}
        </span>
      );
    }
    return <span key={i}>{tok}</span>;
  });
}

export default function SqlWell({
  code,
  label = "BIGQUERY STANDARD SQL",
  language = "sql",
  badge = null,
  maxHeight = "max-h-80",
}) {
  const [copied, setCopied] = useState(false);

  if (!code) return null;

  const lines = String(code).split("\n");

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(code);
      setCopied(true);
      setTimeout(() => setCopied(false), 1600);
    } catch {
      // Clipboard may be restricted in headless contexts
    }
  };

  return (
    <div className="rounded-sm border border-[#2B303B] bg-codeWell text-codeInk overflow-hidden">
      <div className="flex items-center justify-between px-3.5 py-2 border-b border-[#2B303B] bg-[#13151A]">
        <div className="flex items-center gap-2.5">
          <span className="font-mono text-[11px] tracking-[0.08em] uppercase text-[#9AA2B1]">
            {label}
          </span>
          {badge}
        </div>
        <button
          type="button"
          onClick={handleCopy}
          className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-sm border border-[#343A46] text-[11px] font-mono text-[#C7CCD6] hover:bg-[#242832] transition-colors"
        >
          {copied ? <Check className="w-3 h-3 text-emerald-400" /> : <Copy className="w-3 h-3" />}
          {copied ? "Copied" : "Copy"}
        </button>
      </div>
      <div className={`overflow-auto code-well-scroll p-3.5 font-mono text-[12.5px] leading-relaxed ${maxHeight}`}>
        <table className="w-full border-collapse">
          <tbody>
            {lines.map((line, idx) => (
              <tr key={idx} className="align-top">
                <td className="select-none pr-4 text-right text-[#555C6B] w-7 tabular-nums">
                  {idx + 1}
                </td>
                <td className="whitespace-pre text-codeInk">
                  {language === "sql" ? highlightSqlLine(line) : line}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
