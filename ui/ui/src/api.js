// Calls to the Python API. Errors come back as {error, message, detail}.

async function get(path, params = {}, body = undefined) {
  const query = new URLSearchParams(
    Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== ""),
  );
  const init = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const res = await fetch(`/api${path}${query.size ? `?${query}` : ""}`, init);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = new Error(data.message || `Request failed (${res.status})`);
    err.detail = data.detail;
    throw err;
  }
  return data;
}

const post = (path, body = {}, params = {}) => get(path, params, body);

export const api = {
  scenarios: (reading, objective) => get("/scenarios", { reading, objective }),
  indicator: (id, reading, objective) => get(`/scenarios/${id}/indicator`, { reading, objective }),
  incident: (id, reading, autonomy, approvedBy, aiAdapter, aiFault) =>
    get(`/scenarios/${id}/incident`, { reading, autonomy, approved_by: approvedBy, ai_adapter: aiAdapter, ai_fault: aiFault }),
  record: (id, recordId, reading) => get(`/scenarios/${id}/records/${recordId}`, { reading }),
  summary: (id, reading) => get(`/scenarios/${id}/summary`, { reading }),
  run: (id, reading, fresh) => post(`/scenarios/${id}/runs`, {}, { reading, new: fresh ? "true" : undefined }),
  execute: (incidentId, actionId, body) => post(`/incidents/${incidentId}/actions/${actionId}/execute`, body),
  verify: (incidentId, actor) => post(`/incidents/${incidentId}/verification`, { actor }),
  close: (incidentId, actor, note) => post(`/incidents/${incidentId}/close`, { actor, note }),
  ai: (id, reading, adapter, fault, refresh) =>
    get(`/scenarios/${id}/ai`, { reading, adapter, fault, refresh: refresh ? "true" : undefined }),
  aiCorrect: (id, reading, body) => post(`/scenarios/${id}/ai/corrections`, body, { reading }),
  aiFaults: () => get("/ai/faults"),
};
