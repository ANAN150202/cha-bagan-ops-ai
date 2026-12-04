import { useEffect, useState } from "react";
import { api } from "./api.js";

// Operator console: what an on-call engineer would actually use. Incidents arrive in the inbox when
// the detector sees them in the replayed telemetry; the agent starts investigating at once. Recordings
// are only started from the demo drawer, so the main screens show incidents, not scenario letters.

const ROLES = {
  sre: "On-call SRE",
  platform: "Platform engineer",
  owner: "Service owner",
  manager: "Engineering manager",
};

const SEV_CLS = { "SEV-1": "page", "SEV-2": "hold", "SEV-3": "ok", UNATTRIBUTED: "hold" };
const pct = (x, d = 2) => (x === null || x === undefined ? "n/a" : `${(x * 100).toFixed(d)}%`);
const ago = (iso) => {
  if (!iso) return "";
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  return s < 60 ? `${Math.round(s)}s ago` : s < 3600 ? `${Math.round(s / 60)}m ago` : `${Math.round(s / 3600)}h ago`;
};
const short = (t, n = 160) => (t && t.length > n ? `${t.slice(0, n)}…` : t);

function usePoll(fn, deps, ms) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => {
    let live = true;
    const tick = () =>
      fn()
        .then((d) => live && (setData(d), setError(null)))
        .catch((e) => live && setError(e));
    tick();
    const t = setInterval(tick, ms);
    return () => {
      live = false;
      clearInterval(t);
    };
  }, deps);
  return [data, error, setData];
}

export default function Console() {
  const [role, setRole] = useState("sre");
  const [actor, setActor] = useState("arafat");
  const [selected, setSelected] = useState(null);
  const [drawer, setDrawer] = useState(false);
  const [inbox] = usePoll(api.inbox, [], 2000);
  const [controls, , setControls] = usePoll(api.controls, [], 4000);

  const items = inbox || [];
  const open = items.filter((i) => !i.resolved);
  const current = items.find((i) => i.id === selected) || open[0] || null;

  const change = (body) =>
    api.setControls({ actor, role: ROLES[role], ...body }).then(setControls).catch(() => {});

  return (
    <div className="oc">
      <div className="oc-bar">
        <label>
          Viewing as
          <select value={role} onChange={(e) => setRole(e.target.value)}>
            {Object.entries(ROLES).map(([k, v]) => (
              <option key={k} value={k}>{v}</option>
            ))}
          </select>
        </label>
        <label>
          Name
          <input value={actor} onChange={(e) => setActor(e.target.value)} />
        </label>
        {controls && (
          <>
            <label>
              Autonomy
              <select
                value={controls.autonomy}
                disabled={controls.kill_switch}
                onChange={(e) => change({ autonomy: Number(e.target.value), reason: "changed from the console" })}
              >
                <option value={0}>L0 observe only</option>
                <option value={1}>L1 suggest</option>
                <option value={2}>L2 act with approval</option>
                <option value={3}>L3 act within guardrails</option>
              </select>
            </label>
            <button
              className={`oc-kill ${controls.kill_switch ? "on" : ""}`}
              onClick={() => change({ kill_switch: !controls.kill_switch, reason: "pressed from the console" })}
              title="Stops every agent and drops every incident to observe-only"
            >
              {controls.kill_switch ? "Kill switch ON: release" : "Kill switch"}
            </button>
          </>
        )}
      </div>

      <div className="oc-layout">
        <aside className="oc-inbox">
          <div className="oc-inbox-head">
            <h3>Incidents</h3>
            <span className="muted">{open.length} open</span>
          </div>
          {items.length === 0 && (
            <div className="oc-empty">
              <b>All quiet.</b>
              <p>No incident detected. The platform watches the edge burn rate, failing calls inside the mesh and the latency SLO.</p>
            </div>
          )}
          {items.map((i) => (
            <button
              key={i.id}
              className={`oc-item ${current && current.id === i.id ? "active" : ""} ${i.resolved ? "done" : ""}`}
              onClick={() => setSelected(i.id)}
            >
              <div className="oc-item-top">
                <span className={`pill ${SEV_CLS[i.severity] || ""}`}>{i.severity}</span>
                <span className="muted">{ago(i.opened_at)}</span>
              </div>
              <b>{i.title}</b>
              <span className="oc-item-sub">{short(i.headline, 90)}</span>
              <span className={`oc-handling ${i.handling.includes("your") ? "you" : ""}`}>{i.handling}</span>
            </button>
          ))}
          <button className="oc-drawer-btn" onClick={() => setDrawer(!drawer)}>
            {drawer ? "Hide demo controls" : "Demo controls"}
          </button>
        </aside>

        <main className="oc-main">
          {drawer && <DemoDrawer onPick={setSelected} />}
          {role === "manager" && <Budget onPick={setSelected} />}
          {current ? (
            <IncidentView key={current.id} item={current} role={role} actor={actor} controls={controls} />
          ) : (
            !drawer && (
              <div className="card oc-hint">
                <h3>Nothing needs you right now.</h3>
                <p className="muted">
                  For the demo, open <b>Demo controls</b> and replay a recording. The platform detects the incident on its
                  own, opens it here, and the agent starts investigating.
                </p>
              </div>
            )
          )}
        </main>
      </div>
    </div>
  );
}

function IncidentView({ item, role, actor, controls }) {
  const [data] = usePoll(() => api.opIncident(item.id), [item.id], 1500);
  const [msg, setMsg] = useState(null);
  const [review, setReview] = useState(null);
  const [busy, setBusy] = useState(false);

  if (!data) return <div className="card">Loading {item.id}…</div>;
  const inc = data.incident;
  const run = data.agent;
  const a = run?.attribution;
  const plan = run?.plan;
  const change = a?.change;

  const act = (fn, ok) => {
    setBusy(true);
    setMsg(null);
    return fn()
      .then((r) => setMsg({ cls: "ok", text: ok(r) }))
      .catch((e) => setMsg({ cls: "page", text: `${e.message}${e.detail ? ` ${e.detail}` : ""}` }))
      .finally(() => setBusy(false));
  };

  const firstAction = data.plan?.[0];
  const lastVerification = inc.verification;

  return (
    <>
      <section className={`card oc-head ${SEV_CLS[inc.severity] || ""}`}>
        <div className="oc-head-top">
          <span className={`pill ${SEV_CLS[inc.severity] || ""}`}>{inc.severity}</span>
          <h2>{inc.title}</h2>
          <span className="badge">{item.status.replaceAll("_", " ").toLowerCase()}</span>
          <span className="muted">{item.id}</span>
        </div>
        <p className="oc-headline">{item.headline}</p>
        {run?.flags?.length > 0 && (
          <p className="oc-flag">
            ⚠ Suspected prompt injection in {run.flags.map((f) => f.record_id).join(", ")}: flagged as evidence, never followed.
          </p>
        )}
      </section>

      <div className="oc-grid">
        <section className="card">
          <h4>What broke</h4>
          {!a && <p className="muted">{run?.status === "running" ? "The agent is investigating…" : "No attribution yet."}</p>}
          {a && a.declined && (
            <p>
              <b>Not enough evidence to name a cause.</b> Missing: {(a.missing_evidence || []).join(", ") || "n/a"}
            </p>
          )}
          {a && change && (
            <>
              <p className="oc-big">
                {change.target} <code>{change.field}</code>: {String(change.previous)} → {String(change.current)}
              </p>
              <p className="muted">
                {change.source} change by {change.author || "unknown"}, {change.minutes_before} min before the decision · id {change.id}
              </p>
            </>
          )}
          {a && <p>{short(a.mechanism, 400)}</p>}
          {a?.ruled_out?.length > 0 && (
            <ul className="notes">
              {a.ruled_out.map((r) => (
                <li key={r}>ruled out: {r}</li>
              ))}
            </ul>
          )}
        </section>

        <section className="card">
          <h4>What to do</h4>
          {plan ? (
            <>
              <p className="oc-big">
                {plan.action.replaceAll("_", " ")} · {plan.target}
              </p>
              <p>{plan.reason}</p>
              <p className={`pill ${plan.policy === "allow" ? "ok" : plan.policy === "observe" ? "page" : "hold"}`}>
                {plan.policy === "allow" ? "allowed" : plan.policy === "observe" ? "observe only" : "needs a person"}: {plan.policy_reason}
              </p>
            </>
          ) : (
            <p className="muted">Waiting for the agent's plan.</p>
          )}

          {(role === "sre" || role === "platform") && data.kind === "baseline" && firstAction && (
            <div className="oc-actions">
              <p className="muted">
                Fix through the safety chain: {firstAction.action.replaceAll("_", " ")} {firstAction.target}
              </p>
              {inc.status !== "VERIFYING" && inc.status !== "RESOLVED" && (
                <button
                  className="btn primary"
                  disabled={busy || controls?.kill_switch}
                  onClick={() =>
                    act(
                      () => api.execute(item.id, firstAction.id, { actor, approved_by: actor }),
                      (r) => (r.result === "executed" ? `Executed: ${r.outcome?.effect}` : `${r.result}: ${r.reason || ""}`),
                    )
                  }
                >
                  Approve and run as {actor}
                </button>
              )}
              {inc.status === "VERIFYING" && (
                <button className="btn primary" disabled={busy} onClick={() => act(() => api.verify(item.id, actor), (r) => r.verification?.note)}>
                  Verify recovery
                </button>
              )}
              {inc.status === "VERIFYING" && lastVerification?.symptom_resolved && (
                <button className="btn" disabled={busy} onClick={() => act(() => api.close(item.id, actor, ""), () => "Closed.")}>
                  Close incident
                </button>
              )}
            </div>
          )}

          {(role === "sre" || role === "platform") && data.kind === "advanced" && plan && run?.status === "finished" &&
            !["ACTION_RECORDED", "REJECTED"].includes(item.status) && (
              <div className="oc-actions">
                <button
                  className="btn primary"
                  disabled={busy}
                  onClick={() => act(() => api.opDecision(item.id, { actor, role: ROLES[role], decision: "approve" }), () => "Approved and recorded.")}
                >
                  Approve as {actor}
                </button>
                <button
                  className="btn"
                  disabled={busy}
                  onClick={() =>
                    act(
                      () => api.opDecision(item.id, { actor, role: ROLES[role], decision: "edit", action: "escalate", note: "edited from the console" }),
                      () => "Edited to escalate; the edit is recorded as a correction.",
                    )
                  }
                >
                  Edit: escalate instead
                </button>
                <button
                  className="btn"
                  disabled={busy}
                  onClick={() => act(() => api.opDecision(item.id, { actor, role: ROLES[role], decision: "reject" }), () => "Rejected.")}
                >
                  Reject
                </button>
              </div>
            )}

          {role === "owner" && change && run && (
            <div className="oc-actions">
              <p className="muted">Is this attribution right? Your answer is reused in later incidents.</p>
              {[
                ["confirmed", "Yes, this change caused it"],
                ["not_the_cause", "No, not this change"],
                ["deliberate_mitigation", "It was a deliberate mitigation"],
              ].map(([v, label]) => (
                <button
                  key={v}
                  className="btn"
                  disabled={busy}
                  onClick={() => act(() => api.agentCorrect(run.run_id, { actor, role: "service owner", verdict: v }), () => "Recorded.")}
                >
                  {label}
                </button>
              ))}
            </div>
          )}
          {msg && <p className={`oc-msg ${msg.cls}`}>{msg.text}</p>}
          {lastVerification && <p className="muted">Last verification: {lastVerification.note}</p>}
        </section>
      </div>

      {run && <AgentTrail run={run} actor={actor} />}

      <section className="card">
        <div className="cause-head">
          <h4>History (audit log)</h4>
          <button className="link" onClick={() => api.opReview(item.id).then(setReview)}>
            Post-incident review
          </button>
        </div>
        {review && <Review r={review} />}
        <ol className="oc-history">
          {(data.history || []).slice(-12).map((h, i) => (
            <li key={i}>
              <span className="muted">{(h.timestamp || h.at || "").slice(11, 19)}</span> <b>{h.actor}</b> {short(h.note, 220)}
            </li>
          ))}
        </ol>
      </section>
    </>
  );
}

const KIND_LABEL = {
  input_guardrail: "input guardrail",
  tool: "tool",
  rejected: "rejected",
  question: "question",
  answer: "answer",
  finished: "finished",
  stopped: "stopped",
  degraded: "fallback",
};

function AgentTrail({ run, actor }) {
  const [answer, setAnswer] = useState("");
  const u = run.usage || {};
  return (
    <section className="card">
      <div className="cause-head">
        <h4>
          Agent trajectory · {run.planner}
          {run.status === "running" && <span className="oc-live"> live</span>}
        </h4>
        <span className="muted">
          {u.steps}/{u.limits?.steps} steps · {u.tool_calls} tool calls · {u.tokens?.toLocaleString()} tokens · {u.seconds}s
        </span>
      </div>
      {run.degraded && <p className="oc-msg hold">{run.degraded}</p>}
      {run.stop_reason && <p className="oc-msg page">{run.stop_reason}</p>}
      <ol className="oc-steps">
        {(run.steps || []).map((s) => (
          <li key={s.n} className={`oc-step ${s.kind}`}>
            <span className="oc-step-n">{s.n}</span>
            <div>
              <div>
                <span className={`pill ${s.kind === "rejected" || s.kind === "stopped" ? "page" : s.kind === "tool" || s.kind === "finished" ? "ok" : "hold"}`}>
                  {KIND_LABEL[s.kind] || s.kind}
                </span>{" "}
                {s.tool && <code>{s.tool}</code>}{" "}
                {s.tool && Object.keys(s.args || {}).length > 0 && <span className="muted">{short(JSON.stringify(s.args), 140)}</span>}
              </div>
              {s.thought && <p className="oc-thought">{short(s.thought, 260)}</p>}
              {s.kind === "rejected" && (
                <p className="oc-reject">
                  {s.guardrail?.layer} guardrail: {(s.guardrail?.problems || []).join("; ")}
                </p>
              )}
              {s.note && s.kind !== "rejected" && <p className="muted">{short(s.note, 240)}</p>}
              <span className="muted oc-step-meta">
                {s.planner} · {s.duration_ms} ms{s.tokens ? ` · ${s.tokens} tokens` : ""}
              </span>
            </div>
          </li>
        ))}
      </ol>
      {run.status === "needs_review" && (
        <div className="oc-question">
          <b>The agent asks:</b> {run.question}
          <div className="controls-row">
            <input value={answer} onChange={(e) => setAnswer(e.target.value)} placeholder="Your answer" />
            <button className="btn primary" disabled={!answer} onClick={() => api.agentAnswer(run.run_id, actor, answer).then(() => setAnswer(""))}>
              Answer as {actor}
            </button>
          </div>
        </div>
      )}
      {run.summary && <p className="oc-summary">{run.summary}</p>}
    </section>
  );
}

function Review({ r }) {
  return (
    <div className="oc-review">
      <p>
        <b>{r.title}</b> · {r.severity} · {r.status}
      </p>
      <p>{r.summary}</p>
      <p className="muted">
        Agent: {r.agent.steps} steps by {r.agent.planner}, {r.agent.guardrail_rejections.length} guardrail rejection(s),{" "}
        {r.agent.injection_flags} injection flag(s). People involved: {r.people.join(", ") || "none yet"}.
      </p>
      <h4>Follow-ups</h4>
      <ul className="notes">
        {r.follow_ups.map((f) => (
          <li key={f}>{f}</li>
        ))}
      </ul>
    </div>
  );
}

function Budget({ onPick }) {
  const [b] = usePoll(api.budget, [], 4000);
  if (!b) return null;
  return (
    <section className="card">
      <div className="cause-head">
        <h4>Error budget (last {b.window_days} days, objective {pct(b.objective, 1)})</h4>
        <b className={b.budget_remaining < 0.5 ? "oc-bad" : ""}>{pct(b.budget_remaining, 1)} remaining</b>
      </div>
      <div className="oc-meter">
        <div style={{ width: `${Math.min(100, b.budget_consumed * 100)}%` }} />
      </div>
      <table className="oc-table">
        <thead>
          <tr>
            <th>Incident</th>
            <th>Severity</th>
            <th>Status</th>
            <th>Burn</th>
            <th>Budget used</th>
          </tr>
        </thead>
        <tbody>
          {b.incidents.map((r) => (
            <tr key={r.id} onClick={() => onPick(r.id)}>
              <td>{r.title}</td>
              <td>{r.severity}</td>
              <td>{String(r.status).toLowerCase().replaceAll("_", " ")}</td>
              <td>{Number(r.burn).toFixed(1)}×</td>
              <td>{pct(r.budget_consumed, 3)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

function DemoDrawer({ onPick }) {
  const [catalog, setCatalog] = useState([]);
  const [planner, setPlanner] = useState("");
  const [watches] = usePoll(api.watches, [], 1000);
  const [faultRun, setFaultRun] = useState(null);
  const [cal, setCal] = useState(null);
  const [err, setErr] = useState(null);

  useEffect(() => {
    api.catalog().then(setCatalog).catch(setErr);
  }, []);
  useEffect(() => {
    if (!faultRun || !["running"].includes(faultRun.status)) return;
    const t = setInterval(() => api.agentGet(faultRun.run_id).then(setFaultRun), 800);
    return () => clearInterval(t);
  }, [faultRun?.run_id, faultRun?.status]);

  const replay = (id) => api.replay(id, planner, 0.8).catch(setErr);
  const latest = (watches || []).slice(-4).reverse();

  return (
    <section className="card oc-drawer">
      <div className="cause-head">
        <h4>Demo controls (not part of the operator's screen)</h4>
        <label>
          Agent
          <select value={planner} onChange={(e) => setPlanner(e.target.value)}>
            <option value="">From .env</option>
            <option value="llm">Language model (Groq)</option>
            <option value="rules">Rules only</option>
          </select>
        </label>
      </div>
      <p className="muted">Replay a recording into the platform. It is played minute by minute; the detector decides whether to open an incident.</p>
      <div className="oc-chips">
        {catalog
          .filter((c) => c.kind !== "agentic")
          .map((c) => (
            <button key={c.id} className="chip" onClick={() => replay(c.id)} title={c.title}>
              {c.id} · {c.title}
            </button>
          ))}
      </div>
      <div className="controls-row">
        <button className="btn" onClick={() => api.agentRun("R", "fault").then(setFaultRun).catch(setErr)}>
          Run the agent on a faulty model (R)
        </button>
        <button className="btn" onClick={() => api.calibration(true).then(setCal).catch(setErr)}>
          Calibration score
        </button>
      </div>
      {err && <p className="oc-msg page">{err.message}</p>}
      {cal && (
        <p>
          Attribution precision <b>{pct(cal.attribution_precision, 0)}</b> ({cal.attribution_scored} scored) · correct abstention{" "}
          <b>{pct(cal.correct_abstention_rate, 0)}</b> · evidence ids valid <b>{pct(cal.evidence_path_validity, 0)}</b>{" "}
          <span className="muted">{cal.note}</span>
        </p>
      )}
      {latest.map((w) => (
        <div key={w.id} className="oc-watch">
          <b>{w.title}</b> <span className="badge">{w.status}</span>{" "}
          {w.incident && (
            <button className="link" onClick={() => onPick(w.incident)}>
              open {w.incident}
            </button>
          )}
          <div className="oc-spark">
            {w.seen.map((t, i) => (
              <span
                key={i}
                title={`${t.at}: burn ${t.burn}x, users ${pct(t.user_error_rate)}, inside mesh ${pct(t.raw_error_rate)}`}
                style={{ height: `${Math.min(100, 8 + Math.log10(1 + t.burn * 10) * 30)}%` }}
                className={t.burn >= 1 || t.latency_firing || t.raw_error_rate >= 0.01 ? "hot" : ""}
              />
            ))}
          </div>
          {w.reason && <span className="muted">{w.reason}</span>}
        </div>
      ))}
      {faultRun && <AgentTrail run={faultRun} actor="demo" />}
    </section>
  );
}
