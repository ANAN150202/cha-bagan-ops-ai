import { useEffect, useState } from "react";
import { api } from "./api.js";
import Term from "./Term.jsx";

// AI analysis card: what the model read in the evidence, whether the guardrails accepted it,
// where it disagrees with the rules, and a way for the operator to correct it (recorded).

const STATUS = {
  ok: { cls: "ok", label: "AI answer accepted" },
  rules: { cls: "hold", label: "Rules only (model switched off)" },
  rejected: { cls: "page", label: "Rejected by a guardrail: manual review" },
  unavailable: { cls: "page", label: "AI unavailable: manual review" },
};

const INTENT = {
  mistake: "looks like a mistake",
  deliberate_mitigation: "looks like a deliberate mitigation",
  unclear: "unclear",
};

export default function Ai({ scenarioId, reading, onOpen, source, setSource, onChanged }) {
  const [faults, setFaults] = useState([]);
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const [fix, setFix] = useState({ field: "intent", value: "deliberate_mitigation", note: "", actor: "sre-demo" });

  const [adapter, fault] = source.startsWith("LLM-") ? ["fault", source] : [source || undefined, undefined];

  const load = (refresh = false) => {
    setBusy(true);
    setError(null);
    return api
      .ai(scenarioId, reading, adapter, fault, refresh)
      .then((d) => {
        setData(d);
        if (refresh) onChanged();
      })
      .catch(setError)
      .finally(() => setBusy(false));
  };

  useEffect(() => {
    // One entry per kind of fault: the repeated-plan outputs are identical, so "run again"
    // on the first one shows the loop limit stepping in.
    api
      .aiFaults()
      .then((all) => setFaults(all.filter((f, i) => all.findIndex((g) => g.fault === f.fault) === i)))
      .catch(() => setFaults([]));
  }, []);

  useEffect(() => {
    setData(null);
    load();
  }, [scenarioId, reading, source]);

  const submitFix = () => {
    setError(null);
    api
      .aiCorrect(scenarioId, reading, fix)
      .then(() => load())
      .then(onChanged)
      .catch(setError);
  };

  const st = data ? STATUS[data.status] : null;
  const ai = data?.effective;

  return (
    <section className={`card ai ${st ? st.cls : ""}`}>
      <div className="cause-head">
        <h3>AI analysis</h3>
        <label className="ai-source">
          AI source{" "}
          <select value={source} onChange={(e) => setSource(e.target.value)}>
            <option value="">From .env</option>
            <option value="llm">Language model (Groq)</option>
            <option value="rules">Rules only</option>
            {faults.map((f) => (
              <option key={f.id} value={f.id}>
                Injected fault {f.id}: {f.fault.replaceAll("_", " ")}
              </option>
            ))}
          </select>
        </label>
      </div>

      {busy && !data && <p className="muted">The model is reading the evidence…</p>}
      {error && (
        <p className="missing">
          {error.message}
          {error.detail ? ` ${error.detail}` : ""}
        </p>
      )}

      {data && (
        <>
          <div className="badges">
            <span className={`pill ${st.cls}`}>{st.label}</span>
            <span className="badge">{data.model}</span>
            {data.guardrail && <span className="badge">guardrail: {data.guardrail}</span>}
            {data.note && <span className="badge">{data.note}</span>}
            <button className="link" onClick={() => load(true)} disabled={busy}>
              {busy ? "running…" : "run again"}
            </button>
          </div>

          {data.problems.length > 0 && (
            <ul className="notes">
              {data.problems.map((p) => (
                <li key={p}>{p}</li>
              ))}
            </ul>
          )}

          {ai && (
            <>
              <p className="narrative">{ai.narrative}</p>
              <div className="ai-grid">
                <div>
                  <h4>What the logs say</h4>
                  <p>{ai.log_reading}</p>
                </div>
                <div>
                  <h4>Was the change deliberate?</h4>
                  <p>
                    <b>{INTENT[ai.intent] || ai.intent}</b>: {ai.intent_reason}
                  </p>
                </div>
                <div>
                  <h4>Who owns the failure</h4>
                  <p>
                    <b>{ai.caller || "?"}</b> sees it on calls to <b>{ai.callee || "?"}</b>
                  </p>
                </div>
                <div>
                  <h4>Failure mode</h4>
                  <p>
                    <span className="pill mode">{ai.failure_mode.replaceAll("_", " ")}</span>{" "}
                    <span className="muted">rules: {data.rules.failure_mode.replaceAll("_", " ")}</span>
                  </p>
                </div>
              </div>

              {ai.unknowns.length > 0 && (
                <>
                  <h4>Still unknown</h4>
                  <ul className="notes">
                    {ai.unknowns.map((u) => (
                      <li key={u}>{u}</li>
                    ))}
                  </ul>
                </>
              )}

              <h4>Evidence the model cited (click to open)</h4>
              <div className="chips">
                {ai.evidence.map((id) => (
                  <button key={id} className="chip" onClick={() => onOpen(id)}>
                    {id}
                  </button>
                ))}
              </div>
            </>
          )}

          {data.disagreements.length > 0 && (
            <>
              <h4>Model and rules disagree</h4>
              <ul className="notes ai-disagree">
                {data.disagreements.map((d) => (
                  <li key={d.field}>
                    <b>{d.field}</b>: model says {d.ai}, rules say {d.rules}. {d.effect}.
                  </li>
                ))}
              </ul>
            </>
          )}

          <p className="muted">
            This answer feeds the <b>AI check</b> in the safety checks below: a change the AI reads as a deliberate
            mitigation, a disagreement with the rules, or no checked answer holds the fix for a person. The AI can
            only add caution; it never runs anything itself.
          </p>

          {(data.status === "unavailable" || data.status === "rejected") && (
            <details className="ai-input">
              <summary>Original input kept for manual review</summary>
              {data.raw && (
                <>
                  <h4>What the model returned</h4>
                  <pre>{data.raw}</pre>
                </>
              )}
              <h4>Evidence sent to the model</h4>
              <pre>{JSON.stringify(data.input, null, 2)}</pre>
            </details>
          )}

          {ai && (
            <>
              <h4>Correct the suggestion</h4>
              <div className="controls-row">
                <label>
                  Field
                  <select
                    value={fix.field}
                    onChange={(e) => setFix({ ...fix, field: e.target.value, value: e.target.value === "intent" ? "deliberate_mitigation" : "" })}
                  >
                    <option value="intent">Intent</option>
                    <option value="failure_mode">Failure mode</option>
                    <option value="caller">Caller</option>
                    <option value="callee">Callee</option>
                    <option value="narrative">Narrative</option>
                  </select>
                </label>
                <label>
                  Correct value
                  {fix.field === "intent" ? (
                    <select value={fix.value} onChange={(e) => setFix({ ...fix, value: e.target.value })}>
                      <option value="mistake">mistake</option>
                      <option value="deliberate_mitigation">deliberate mitigation</option>
                      <option value="unclear">unclear</option>
                    </select>
                  ) : (
                    <input value={fix.value} onChange={(e) => setFix({ ...fix, value: e.target.value })} />
                  )}
                </label>
                <label>
                  Why
                  <input value={fix.note} onChange={(e) => setFix({ ...fix, note: e.target.value })} />
                </label>
                <button className="btn" disabled={!fix.value} onClick={submitFix}>
                  Record correction as {fix.actor}
                </button>
              </div>
            </>
          )}

          {data.corrections.length > 0 && (
            <ul className="notes">
              {data.corrections.map((c) => (
                <li key={c.id}>
                  {c.at.slice(0, 16).replace("T", " ")} · {c.note}
                </li>
              ))}
            </ul>
          )}

          <p className="muted">
            <Term k="aihistory">{data.history.length} AI events in the audit log</Term>
          </p>
        </>
      )}
    </section>
  );
}
