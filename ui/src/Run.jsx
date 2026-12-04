import { useEffect, useState } from "react";
import { api } from "./api.js";
import Term from "./Term.jsx";

const STEPS = ["DETECTED", "ATTRIBUTING", "ATTRIBUTED", "PLANNING", "AWAITING_APPROVAL", "EXECUTING", "VERIFYING", "RESOLVED"];
const STATUS_CLS = { RESOLVED: "ok", ESCALATED: "page", NEEDS_REVIEW: "hold", AWAITING_APPROVAL: "hold" };
const EVENT_CLS = {
  action_refused: "page",
  incident_escalated: "page",
  approval_requested: "hold",
  action_replayed: "hold",
  action_executed: "ok",
  incident_resolved: "ok",
};
const LEVELS = ["retry with backoff", "refresh", "circuit-break", "fall back", "roll back", "quarantine", "escalate"];

const clock = (iso) => iso.slice(11, 19);

export default function Run({ scenarioId, reading }) {
  const [inc, setInc] = useState(null);
  const [plan, setPlan] = useState([]);
  const [actor, setActor] = useState("arafat (on-call)");
  const [approve, setApprove] = useState(false);
  const [message, setMessage] = useState(null);
  const [busy, setBusy] = useState(false);

  const load = (fresh = false) =>
    api
      .run(scenarioId, reading, fresh)
      .then((r) => {
        setInc(r);
        setPlan(r.plan);
        setMessage(fresh ? { cls: "ok", text: `Started ${r.id}. Earlier runs and their history are kept.` } : null);
      })
      .catch((e) => setMessage({ cls: "page", text: e.message, detail: e.detail }));

  useEffect(() => {
    setInc(null);
    load(false);
  }, [scenarioId, reading]);

  const act = async (fn, describe) => {
    setBusy(true);
    try {
      const r = await fn();
      const next = r.incident || r;
      setInc((old) => ({ ...next, plan: old?.plan }));
      setMessage(describe(r));
    } catch (e) {
      setMessage({ cls: "page", text: e.message, detail: e.detail });
      api.run(scenarioId, reading, false).then((r) => setInc(r)); // the refusal is in the history
    } finally {
      setBusy(false);
    }
  };

  const execute = (a) =>
    act(
      () => api.execute(inc.id, a.id, { actor, approved_by: approve ? actor : undefined }),
      (r) =>
        ({
          executed: { cls: "ok", text: `Executed: ${r.outcome?.effect}` },
          replayed: { cls: "hold", text: "Same request again: no second effect. The replay is recorded in the history." },
          needs_approval: { cls: "hold", text: `Held for approval: ${r.reason}` },
          refused: { cls: "page", text: `Refused and escalated: ${r.reason}` },
        })[r.result],
    );

  const verify = () =>
    act(
      () => api.verify(inc.id, actor),
      (r) => ({ cls: r.status === "VERIFYING" ? "ok" : "hold", text: r.verification?.note }),
    );

  const close = () =>
    act(
      () => api.close(inc.id, actor, ""),
      (r) => ({ cls: "ok", text: r.history[r.history.length - 1].note }),
    );

  if (!inc) return message ? <div className={`card banner ${message.cls}`}>{message.text}</div> : null;
  const status = inc.status;
  const step = STEPS.indexOf(status);
  const canAct = ["PLANNING", "AWAITING_APPROVAL", "NEEDS_REVIEW"].includes(status);
  const recovered = inc.verification?.symptom_resolved && inc.verification?.cause_removed;
  const guide = nextStep(status, recovered, approve, inc.verification);

  return (
    <div>
      <section className="card">
        <div className="run-head">
          <div>
            <h3>
              {inc.id} · <span className={`pill ${STATUS_CLS[status] || "mode"}`}>{status.replace("_", " ")}</span>{" "}
              <span className="pill page">{inc.severity}</span>
            </h3>
            <div className="muted">
              Opened {inc.opened_at.replace("T", " ").slice(0, 19)} UTC · every step below is written to the audit
              log, which is never edited.
            </div>
          </div>
          <button className="btn" onClick={() => load(true)} disabled={busy}>
            Start a new run
          </button>
        </div>
        <ol className="steps">
          {STEPS.map((s, i) => (
            <li key={s} className={s === status ? "on" : step > i ? "done" : ""}>
              {s.replace("_", " ").toLowerCase()}
            </li>
          ))}
          {["ESCALATED", "NEEDS_REVIEW"].includes(status) && <li className="on alt">{status.replace("_", " ").toLowerCase()}</li>}
        </ol>
      </section>

      <div className={`guide ${guide.done ? "done" : ""}`}>
        <span className="guide-num">{guide.done ? "✓" : guide.step}</span>
        <div>
          <b>{guide.title}</b>
          <div className="muted">{guide.hint}</div>
        </div>
      </div>

      {message && (
        <div className={`card banner ${message.cls}`}>
          <b>{message.text}</b>
          {message.detail && <p className="muted">{message.detail}</p>}
        </div>
      )}

      <section className="card">
        <h3>① Act</h3>
        <div className="controls-row">
          <label>
            Acting as
            <input value={actor} onChange={(e) => setActor(e.target.value)} maxLength={64} />
          </label>
          <label className="check">
            <input type="checkbox" checked={approve} onChange={(e) => setApprove(e.target.checked)} />
            I approve this action as {actor || "…"}
          </label>
        </div>
        {plan.map((a, i) => (
          <div key={a.id} className="action">
            <div className="action-head">
              <span className="level">
                L{a.ladder_level} {LEVELS[a.ladder_level - 1]}
              </span>
              <b>
                {a.action.replace("_", " ")} {a.target}
              </b>
              {a.params?.to !== undefined && (
                <span className="mono muted">
                  {a.params.field?.split(".").pop()}: {a.params.from} → {a.params.to}
                </span>
              )}
              <span className="grow" />
              <button
                className={`btn ${guide.step === 1 && i === 0 ? "next" : ""}`}
                disabled={busy || !canAct}
                onClick={() => execute(a)}
              >
                ① Execute
              </button>
              <button className="btn ghost" disabled={busy} onClick={() => execute(a)} title="Send the identical request again">
                <Term k="replay">Send again</Term>
              </button>
            </div>
          </div>
        ))}
        {!canAct && <p className="muted">Actions run only while the incident is planning or awaiting approval.</p>}
      </section>

      <section className="card">
        <h3>② Verify and ③ close</h3>
        <div className="controls-row">
          <button className={`btn ${guide.step === 2 ? "next" : ""}`} disabled={busy || status !== "VERIFYING"} onClick={verify}>
            ② <Term k="verify">Verify the indicator</Term>
          </button>
          <button className={`btn ${guide.step === 3 ? "next" : ""}`} disabled={busy || status === "RESOLVED"} onClick={close}>
            ③ Close incident
          </button>
          <span className="muted">
            {status === "VERIFYING" || status === "RESOLVED"
              ? "Closing is refused (and recorded) until a verification shows recovery."
              : "Verify unlocks after a fix has run. Pressing Close now is refused, and the refusal is recorded."}
          </span>
        </div>
        {inc.verification && (
          <p className={`reason ${inc.verification.symptom_resolved ? "good" : "bad"}`}>{inc.verification.note}</p>
        )}
        {inc.closed && (
          <p className="reason good">
            Closed by {inc.closed.by}. Error budget consumed by this incident: {(inc.closed.budget_consumed * 100).toFixed(2)}%
          </p>
        )}
      </section>

      <section className="card">
        <h3>Audit trail ({inc.history.length} events)</h3>
        <table className="history">
          <tbody>
            {inc.history.map((e) => (
              <tr key={e.id}>
                <td className="mono muted nowrap">{clock(e.timestamp)}</td>
                <td className="nowrap">
                  <span className={`pill ${EVENT_CLS[e.event_type] || "mode"}`}>{e.event_type.replace("_", " ")}</span>
                </td>
                <td className="nowrap muted">{e.actor}</td>
                <td>
                  {e.note}
                  {(e.data?.evidence || e.data?.evidence_bundle) && (
                    <details>
                      <summary>details</summary>
                      <pre>{JSON.stringify(e.data, null, 2)}</pre>
                    </details>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  );
}

function nextStep(status, recovered, approve, verification) {
  switch (status) {
    case "PLANNING":
      return verification
        ? { step: 1, title: "The last fix did not recover the error rate", hint: "Try a different action, or escalate. The same fix will be refused so it cannot loop." }
        : { step: 1, title: "Press ① Execute on the first action", hint: "The safety checks run first. If a person must approve, it will say why." };
    case "AWAITING_APPROVAL":
      return approve
        ? { step: 1, title: "Approval ticked: press ① Execute again", hint: "Your name is recorded as the approver in the audit trail." }
        : { step: 1, title: "Held for approval: tick \"I approve\", then press ① Execute again", hint: "Read the reason above first. Only approve if you agree." };
    case "NEEDS_REVIEW":
      return { step: 1, title: "No proven cause: press ① Execute on escalate", hint: "The tool will not change the mesh on a guess; it pages the owning team." };
    case "VERIFYING":
      return recovered
        ? { step: 3, title: "Recovered: press ③ Close incident", hint: "Closing is a human decision. The budget this incident used is recorded." }
        : { step: 2, title: "The fix ran: press ② Verify the indicator", hint: "A fix that ran is not proof. Verify re-checks the user-visible error rate." };
    case "RESOLVED":
      return { done: true, title: "Done: fixed, verified and closed", hint: "Try G next: the same failure, but the tool refuses to fix it, and explains why." };
    case "ESCALATED":
      return { done: true, title: "Escalated: a person owns this now", hint: "The refusal and the evidence are in the audit trail below. Try A for a fix that goes all the way." };
    default:
      return { step: 1, title: status, hint: "" };
  }
}
