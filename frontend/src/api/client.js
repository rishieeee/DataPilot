let ownerKey = "";

export function setOwnerKey(key) {
  ownerKey = key.trim();
}

async function request(url, options = {}) {
  const res = await fetch(url, {
    ...options,
    headers: {
      ...(options.body && !(options.body instanceof FormData) ? { "Content-Type": "application/json" } : {}),
      ...(ownerKey ? { Authorization: "Bearer " + ownerKey } : {}),
    },
  });
  const text = await res.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = { detail: text };
  }
  if (!res.ok) {
    if (res.status === 401) window.dispatchEvent(new Event("datapilot-locked"));
    const msg = data?.detail || `HTTP ${res.status}`;
    throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  return data;
}

export const api = {
  getHealth: () => request("/health"),
  getConfig: () => request("/api/config"),
  getModel: () => request("/api/model"),

  // Ask & Direct SQL & Offline Insights
  ask: (payload) =>
    request("/api/ask", { method: "POST", body: JSON.stringify(payload) }),
  computeInsights: (payload) =>
    request("/api/insights", { method: "POST", body: JSON.stringify(payload) }),
  runDirectSql: (payload) =>
    request("/api/sql/run", { method: "POST", body: JSON.stringify(payload) }),

  // Uploaded Files
  getDatasets: () => request("/api/datasets"),
  uploadDataset: async (file, name = "") => {
    const fd = new FormData();
    fd.append("file", file);
    if (name.trim()) fd.append("name", name.trim());
    return request("/api/datasets/upload", { method: "POST", body: fd });
  },
  previewDataset: (datasetId, table = "") => {
    const qs = table ? `?table=${encodeURIComponent(table)}` : "";
    return request(`/api/datasets/${encodeURIComponent(datasetId)}/preview${qs}`);
  },
  deleteDataset: (datasetId) =>
    request(`/api/datasets/${encodeURIComponent(datasetId)}`, { method: "DELETE" }),

  // External Databases (SQL Server, MySQL, Postgres, SQLite)
  getDatabases: () => request("/api/databases"),
  connectDatabase: (payload) =>
    request("/api/databases", { method: "POST", body: JSON.stringify(payload) }),
  refreshDatabase: (connId) =>
    request(`/api/databases/${encodeURIComponent(connId)}/refresh`, { method: "POST" }),
  deleteDatabase: (connId) =>
    request(`/api/databases/${encodeURIComponent(connId)}`, { method: "DELETE" }),

  // MCP Servers
  getMcpServers: () => request("/api/mcp"),
  registerMcpServer: (payload) =>
    request("/api/mcp", { method: "POST", body: JSON.stringify(payload) }),
  addBuiltinMcpBridge: () =>
    request("/api/mcp/builtin", { method: "POST" }),
  callMcpTool: (serverId, toolName, toolArgs) =>
    request(`/api/mcp/${encodeURIComponent(serverId)}/call`, {
      method: "POST",
      body: JSON.stringify({ tool_name: toolName, arguments: toolArgs }),
    }),
  deleteMcpServer: (serverId) =>
    request(`/api/mcp/${encodeURIComponent(serverId)}`, { method: "DELETE" }),
};
