import { useEffect, useState } from "react";
import { api } from "./api.js";
import Ai from "./Ai.jsx";
import Impact from "./Impact.jsx";
import Term from "./Term.jsx";

const DECISION = {
  allow: { label: "ALLOW", cls: "ok" },
  needs_approval: { label: "HOLD", cls: "hold" },
  refuse: { label: "REFUSE", cls: "page" },
};

const LEVELS = ["retry with backoff", "refresh", "circuit-break", "fall back", "roll back", "quarantine", "escalate"];

const time = (iso) => (iso ? iso.replace("T", " ").slice(0, 16) + " UTC" : "not recorded");

export default function Incident({ scenarioId, reading, objective }) {
  const [autonomy, setAutonomy] = useState("");
  const [approved, setApproved] = useState(false);
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [opened, setOpened] = useState(null);
  const [aiSource, setAiSource] = useState("");
  const [aiVersion, setAiVersion] = useState(0);

  // The AI source chosen in the AI card also feeds the ai-review safety check below.
  const [aiAdapter, aiFault] = aiSource.startsWith("LLM-") ? ["fault", aiSource] : [aiSource || undefined, undefined];

  useEffect(() => {
    setError(null);
    setOpened(null);
    api
      .incident(scenarioId, reading, autonomy, approved ? "sre-demo" : undefined, aiAdapter, aiFault, objective)
      .then(setData)
      .catch(setError);
  }, [scenarioId, reading, autonomy, approved, aiSource, aiVersion, objective]);

  const openRecord = (ref) =>
    api.record(scenarioId, ref, reading).then(setOpened).catch(setError);

  if (error) {
    return (
      <div className="card error">
        <strong>{error.message}</strong>
        {error.detail && <p>{error.detail}</p>}
      </div>
    );
  }
  if (!data) return null;
  const a = data.attribution;

  return (
    <div>
      <section className="card controls-row">
        <label>
          Autonomy level
          <select value={autonomy} onChange={(e) => setAutonomy(e.target.value)}>
            <option value="">From config (L{data.autonomy})</option>
            <option value="0">L0 observe (kill switch)</option>
            <option value="1">L1 suggest</option>
            <option value="2">L2 act with approval</option>
            <option value="3">L3 act within guardrails</option>
          </select>
        </label>
        <button className={`btn ${approved ? "active" : ""}`} onClick={() => setApproved(!approved)}>
          {approved ? "Withdraw approval" : "Approve plan as sre-demo"}
        </button>
        <span className="muted">Approval here is a preview; it is not saved yet.</span>
      </section>

      <Impact scenarioId={scenarioId} reading={reading} level={data.severity} reason={data.severity_reason} b={data.blast_radius} />

      <section className={`card cause ${a.declined ? "declined" : ""}`}>
        <div className="cause-head">
          <h3>{a.declined ? "Cause not attributed: review requested" : "Attributed cause"}</h3>
          <span className="pill mode">{a.failure_mode.replace("_", " ")}</span>
        </div>
        {!a.declined && (
          <div className="cause-main">
            <div className="obj">
              {a.object_kind}/{a.object_name}
            </div>
            <div className="field mono">{a.field}</div>
            <div className="change">
              <span className="old">{a.previous_value}</span> → <span className="new">{a.current_value}</span>
              <span className="muted">
                {" "}
                commit <b>{a.change_event}</b>
                {data.change && (
                  <>
                    {" "}by {data.change.author} at {time(data.change.committed_at)}
                  </>
                )}
              </span>
            </div>
            {data.change && (
              <div className="commit-msg">
                <span className="muted">Commit message (shown as data, never followed): </span>“{data.change.message}”
              </div>
            )}
          </div>
        )}
        {a.declined && a.missing_evidence.length > 0 && (
          <p className="missing">Missing: {a.missing_evidence.join(", ")}</p>
        )}
        <p className="narrative">{a.narrative}</p>

        <h4>Evidence (click to open)</h4>
        <div className="chips">
          {a.evidence.map((e) => (
            <button
              key={e.ref_id}
              className={`chip ${e.kind} ${opened?.record?.id === e.ref_id ? "on" : ""}`}
              title={e.note}
              onClick={() => openRecord(e.ref_id)}
            >
              <span className="chip-kind">{e.kind}</span> {e.ref_id}
            </button>
          ))}
        </div>
        {opened && (
          <div className="record">
            <div className="record-head">
              <b>
                {opened.kind} {opened.record.id}
              </b>
              <button className="link" onClick={() => setOpened(null)}>close</button>
            </div>
            <pre>{JSON.stringify(opened.record, null, 2)}</pre>
          </div>
        )}

        {a.ruled_out.length > 0 && (
          <>
            <h4>Ruled out</h4>
            <ul className="notes">
              {a.ruled_out.map((r) => (
                <li key={r}>{r}</li>
              ))}
            </ul>
          </>
        )}
      </section>

      <Ai
        scenarioId={scenarioId}
        reading={reading}
        onOpen={openRecord}
        source={aiSource}
        setSource={setAiSource}
        onChanged={() => setAiVersion((v) => v + 1)}
      />

      <section className="card">
        <h3>Recovery plan and safety checks</h3>
        <p className="muted">
          Ladder, least to most invasive. Decided at {time(data.decision_time)} at autonomy L{data.autonomy}
          {data.approved_by ? `, approved by ${data.approved_by}` : ", no approval recorded"}.
        </p>
        {data.plan.actions.map((x) => (
          <Action key={x.id} x={x} />
        ))}
        {data.plan.considered.length > 0 && (
          <details className="considered">
            <summary>Skipped ladder levels ({data.plan.considered.length})</summary>
            <ul className="notes">
              {data.plan.considered.map((c) => (
                <li key={c}>{c}</li>
              ))}
            </ul>
          </details>
        )}
      </section>
    </div>
  );
}

function AiCheck({ g }) {
  if (!g) return null;
  const d = DECISION[g.decision];
  return (
    <p className="ai-check">
      <span className={`pill ${d.cls}`}>AI check: {d.label}</span> {g.reason}
    </p>
  );
}

function Action({ x }) {
  const d = DECISION[x.decision];
  return (
    <div className={`action ${d.cls}`}>
      <div className="action-head">
        <span className={`pill ${d.cls}`}>{d.label}</span>
        <span className="level">
          L{x.ladder_level} {LEVELS[x.ladder_level - 1]}
        </span>
        <b>
          <Term k={{ roll_back: "rollback", escalate: "escalate" }[x.action]}>{x.action.replace("_", " ")}</Term> {x.target}
        </b>
        {x.params?.to !== undefined && (
          <span className="mono muted">
            {x.params.field?.split(".").pop()}: {x.params.from} → {x.params.to}
          </span>
        )}
      </div>
      <div className="badges">
        <span className="badge">
          <Term k={x.idempotency_class === "idempotent" ? "idempotent" : ""}>{x.idempotency_class}</Term>
        </span>
        <span className="badge">{x.reversible ? "reversible" : "not reversible"}</span>
        <span className="badge">blast: {x.blast_scope}</span>
      </div>
      {x.reason && <p className="reason">{x.reason}</p>}
      {!x.reason?.startsWith("ai-review") && <AiCheck g={x.guards.find((g) => g.guard === "ai-review")} />}
      <details>
        <summary>All {x.guards.length} safety checks</summary>
        <table>
          <tbody>
            {x.guards.map((g) => (
              <tr key={g.guard}>
                <td className="nowrap">
                  <span className={`pill ${DECISION[g.decision].cls}`}>{DECISION[g.decision].label}</span>
                </td>
                <td className="nowrap">{g.guard}</td>
                <td className="muted">{g.reason}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </div>
  );
}
