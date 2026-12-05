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
  incident: (id, reading, autonomy, approvedBy, aiAdapter, aiFault, objective) =>
    get(`/scenarios/${id}/incident`, { reading, autonomy, approved_by: approvedBy, ai_adapter: aiAdapter, ai_fault: aiFault, objective }),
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
  // operator console
  inbox: () => get("/operator/inbox"),
  opIncident: (id) => get(`/operator/incidents/${id}`),
  opDecision: (id, body) => post(`/operator/incidents/${id}/decision`, body),
  opReview: (id) => get(`/operator/incidents/${id}/review`),
  replay: (scenario, planner, secondsPerMinute) =>
    post("/operator/replay", { scenario, planner: planner || undefined, seconds_per_minute: secondsPerMinute }),
  watches: () => get("/operator/watches"),
  budget: () => get("/operator/budget"),
  calibration: (runRules) => get("/operator/calibration", { run_rules: runRules ? "true" : undefined }),
  catalog: () => get("/agent/incidents"),
  agentRun: (scenario, planner) => post("/agent/runs", { scenario, planner: planner || undefined }),
  agentGet: (runId) => get(`/agent/runs/${runId}`),
  agentAnswer: (runId, actor, answer) => post(`/agent/runs/${runId}/answer`, { actor, answer }),
  takeOver: (runId, body) => post(`/agent/runs/${runId}/takeover`, body),
  resume: (incidentId, body) => post(`/incidents/${incidentId}/resume`, body),
  agentCorrect: (runId, body) => post(`/agent/runs/${runId}/correction`, body),
  controls: () => get("/platform/controls"),
  setControls: (body) => post("/platform/controls", body),
  resetData: (body) => post("/platform/reset", body),
  evidence: (runId, recordId) => get(`/agent/runs/${runId}/evidence/${encodeURIComponent(recordId)}`),
  // dashboard
  telemetry: (minutes) => get("/operator/telemetry", { minutes }),
  activity: (limit) => get("/operator/activity", { limit }),
  services: () => get("/operator/services"),
  exclusions: () => get("/operator/exclusions"),
  // bring your own incident
  customList: () => get("/custom/incidents"),
  upload: async (text) => {
    const res = await fetch("/api/custom/upload", { method: "POST", headers: { "Content-Type": "application/json" }, body: text });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const err = new Error(data.message || `Upload failed (${res.status})`);
      err.detail = data.detail;
      throw err;
    }
    return data;
  },
  generate: (seed) => post("/custom/generate", seed === undefined ? {} : { seed }),
  customFile: (id) => get(`/custom/incidents/${id}/file`),
  grade: (id) => get(`/custom/incidents/${id}/grade`),
};
