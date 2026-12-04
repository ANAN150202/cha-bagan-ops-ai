// Calls to the Python API. Errors come back as {error, message, detail}.

async function get(path, params = {}) {
  const query = new URLSearchParams(
    Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== ""),
  );
  const res = await fetch(`/api${path}${query.size ? `?${query}` : ""}`);
  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = new Error(body.message || `Request failed (${res.status})`);
    err.detail = body.detail;
    throw err;
  }
  return body;
}

export const api = {
  scenarios: (reading, objective) => get("/scenarios", { reading, objective }),
  indicator: (id, reading, objective) => get(`/scenarios/${id}/indicator`, { reading, objective }),
  incident: (id, reading, autonomy, approvedBy) =>
    get(`/scenarios/${id}/incident`, { reading, autonomy, approved_by: approvedBy }),
  record: (id, recordId, reading) => get(`/scenarios/${id}/records/${recordId}`, { reading }),
};
