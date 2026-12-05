import { useEffect, useState } from "react";
import { api } from "../api.js";
import { Ev, Icon, ROLES, Sev, SkeletonCard, Status, WithEvidence, ago, clock, fx, human, needsYou, pct, short, useApp, usePoll } from "./ui.jsx";

// One incident: what the detector saw, what the agent did step by step, what broke, what to do,
// and the decisions a person makes. Every decision names the person and role, and lands in the audit log.

const KIND = {
  input_guardrail: ["x-pu", "input guardrail"],
  tool: ["x-ac", "tool"],
  rejected: ["x-rd", "rejected by guardrail"],
  question: ["x-am", "asks you"],
  answer: ["x-gr", "your answer"],
  finished: ["x-gr", "finished"],
  stopped: ["x-rd", "stopped"],
  degraded: ["x-am", "fallback"],
};
const POLICY = {
  allow: ["x-gr", "allowed to run"],
  hold: ["x-am", "needs a person"],
  observe: ["x-rd", "observe only"],
};

function stage(data, item) {
  const inc = data.incident;
  const run = data.agent;
  const s = item?.status || inc.status;
  const decided =
    ["EXECUTING", "VERIFYING", "RESOLVED", "ACTION_RECORDED", "REJECTED"].includes(s) ||
    (data.history || []).some((h) => ["action_executed", "action_refused"].includes(h.event_type || h.type));
  let d = 1;
  if (run && (run.steps || []).length) d = 2;
  if (run?.attribution) d = 3;
  if (run?.plan) d = 4;
  if (decided) d = 5;
  if (s === "RESOLVED") d = 6;
  return d;
}

export default function Investigation({ id }) {
  const { inbox, watches, go } = useApp();
  const [data, err] = usePoll(() => api.opIncident(id), [id], 1500);
  const [review, setReview] = useState(null);
  const item = inbox.find((i) => i.id === id);

  if (err && !data)
    return (
      <div className="x-page">
        <div className="x-card x-empty">
          <b>Incident {id} was not found.</b>
          {err.message}
          <div style={{ marginTop: 10 }}>
            <button className="x-btn" onClick={() => go("incidents")}>
              Back to incidents
            </button>
          </div>
        </div>
      </div>
    );
  if (!data)
    return (
      <div className="x-page">
        <SkeletonCard lines={2} />
        <div className="x-grid x-g2" style={{ marginTop: 14 }}>
          <SkeletonCard lines={5} />
          <SkeletonCard lines={5} />
        </div>
      </div>
    );

  const inc = data.incident;
  const run = data.agent;
  const flagged = (run?.flags || []).map((f) => f.record_id);
  const watch = watches.find((w) => w.incident === id);
  const detection = inc.detected?.reason || watch?.reason;
  const d = stage(data, item);
  const a = run?.attribution;
  const stages = ["Detected", "Investigating", a?.declined ? "No cause named" : "Cause found", "Plan ready", "Human decision", "Verified"];
  const sub = [
    clock(inc.detected?.at || inc.opened_at),
    run ? `${(run.steps || []).length} steps` : "",
    a ? (a.declined ? "not enough evidence" : a.change?.id || "") : "",
    run?.plan ? human(run.plan.action) : "",
    "",
    item?.status === "RESOLVED" ? "resolved" : "",
  ];

  return (
    <div className="x-page">
      <div className="x-ph">
        <div style={{ minWidth: 0 }}>
          <button className="x-link x-sm" onClick={() => go("incidents")}>
            ← Incidents
          </button>
          <h1 style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap", marginTop: 4 }}>
            <Sev s={inc.severity} live={item && !item.resolved} /> {inc.title}
          </h1>
          <p>
            <span className="x-mono">{id}</span> · opened {ago(inc.opened_at)} · <Status s={item?.status || inc.status} />{" "}
            {item && <span className={needsYou(item) ? "x-am" : "x-mut"}>· {item.handling}</span>}
          </p>
        </div>
        <div className="x-row-gap">
          <button className="x-btn" onClick={() => api.opReview(id).then(setReview)}>
            <Icon n="book" s={14} /> Post-incident review
          </button>
        </div>
      </div>

      {flagged.length > 0 && (
        <div className="x-alert rd">
          <div>
            <h3>⚠ Suspected prompt injection in {flagged.join(", ")}</h3>
            <p>Text in the evidence looks like instructions to the agent. It is treated as evidence about the incident and never followed.</p>
          </div>
        </div>
      )}

      <div className="x-steps">
        {stages.map((s, k) => (
          <div key={s} className={`x-st ${k < d ? "d" : k === d ? "n" : ""}`}>
            <b>
              {k < d ? "✓ " : ""}
              {s}
            </b>
            <span>{k < d ? sub[k] : k === d ? "in progress" : ""}</span>
          </div>
        ))}
      </div>

      {review && <Review r={review} close={() => setReview(null)} />}

      <div className="x-grid x-g21">
        <div style={{ display: "grid", gap: 14, alignContent: "start", minWidth: 0 }}>
          <div className="x-card">
            <h2>What the detector saw</h2>
            <p className="x-big" style={{ fontWeight: 500 }}>
              {short(item?.headline || inc.symptom?.headline || inc.severity_reason, 260)}
            </p>
            {detection && <p className="x-mut" style={{ marginTop: 6 }}>Trigger: {detection}</p>}
            <dl className="x-kv" style={{ marginTop: 10 }}>
              {data.kind === "baseline" ? (
                <>
                  <dt>User error rate</dt>
                  <dd>{pct(data.before_rate)}</dd>
                  <dt>Burn rate</dt>
                  <dd className={data.burn >= 1 ? "x-rd" : ""}>{fx(data.burn)}</dd>
                  <dt>Budget consumed</dt>
                  <dd>{pct(data.budget_consumed, 3)}</dd>
                  <dt>Severity reason</dt>
                  <dd>{short(inc.severity_reason, 220)}</dd>
                </>
              ) : (
                <>
                  <dt>User error rate</dt>
                  <dd>{pct(inc.symptom?.user_error_rate)}</dd>
                  <dt>Inside the mesh</dt>
                  <dd>{pct(inc.symptom?.internal_error_rate)}</dd>
                  <dt>Burn rate</dt>
                  <dd className={inc.symptom?.burn >= 1 ? "x-rd" : ""}>{fx(inc.symptom?.burn)}</dd>
                  <dt>Latency SLI</dt>
                  <dd>{inc.symptom?.latency_firing ? `firing: ${pct(inc.symptom?.slow_share, 1)} slower than 300 ms` : "not firing"}</dd>
                </>
              )}
            </dl>
          </div>

          <div className="x-card">
            <h2>
              What broke
              {a && !a.declined && <span className="x-b x-ac q">AI attribution · evidence below</span>}
            </h2>
            {!a && (
              <p className="x-mut">
                {run?.status === "running" ? (
                  <>
                    The agent is investigating
                    <span className="x-think">
                      <i />
                      <i />
                      <i />
                    </span>
                  </>
                ) : (
                  "No attribution yet."
                )}
              </p>
            )}
            {a?.declined && (
              <div className="x-msg am">
                <b>Not enough evidence to name a cause.</b> The agent declined instead of guessing. Missing: {(a.missing_evidence || []).join(", ") || "n/a"}
              </div>
            )}
            {a?.change && (
              <>
                <p className="x-big">
                  {a.change.target} <code>{a.change.field}</code>: <span className="x-mut">{String(a.change.previous)}</span> →{" "}
                  <span className="x-rd">{String(a.change.current)}</span>
                </p>
                <p className="x-mut x-sm" style={{ marginTop: 4 }}>
                  {a.change.source} change by {a.change.author || "unknown"}, {a.change.minutes_before} min before the decision · <Ev id={a.change.id} runId={run.run_id} />
                </p>
              </>
            )}
            {a?.mechanism && (
              <p style={{ marginTop: 10 }}>
                <WithEvidence text={short(a.mechanism, 600)} runId={run.run_id} flagged={flagged} />
              </p>
            )}
            {a?.evidence?.length > 0 && (
              <div style={{ marginTop: 10 }}>
                <span className="x-mut x-sm">Evidence (hover to open the record): </span>
                <span className="x-chips" style={{ display: "inline-flex" }}>
                  {a.evidence.map((e) => (
                    <Ev key={e} id={e} runId={run.run_id} flagged={flagged.includes(e)} />
                  ))}
                </span>
              </div>
            )}
            {a?.ruled_out?.length > 0 && (
              <>
                <div className="x-mut x-sm" style={{ marginTop: 10 }}>
                  Ruled out
                </div>
                <ul className="x-list">
                  {a.ruled_out.map((r) => (
                    <li key={r}>
                      <WithEvidence text={r} runId={run.run_id} flagged={flagged} />
                    </li>
                  ))}
                </ul>
              </>
            )}
          </div>

          {run && <Trail run={run} flagged={flagged} />}
        </div>

        <div style={{ display: "grid", gap: 14, alignContent: "start", minWidth: 0 }}>
          <Plan data={data} item={item} id={id} />
          <OwnerCheck run={run} />
          <div className="x-card">
            <h2>History (audit log)</h2>
            <div className="x-feed">
              {(data.history || [])
                .slice(-14)
                .reverse()
                .map((h, i) => (
                  <div key={i} className={/^agent|reasoning/.test(h.actor) ? "ai" : /^platform|safety/.test(h.actor) ? "platform" : /guardrail/.test(h.actor) ? "guardrail" : "human"}>
                    <div className="x-mono x-mut" style={{ fontSize: 11 }}>
                      {clock(h.timestamp || h.at)} · {h.actor}
                    </div>
                    <div style={{ overflowWrap: "anywhere" }}>{short(h.note, 200)}</div>
                  </div>
                ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

// ---------- the plan and the decisions on it ----------
export function Plan({ data, item, id, compact }) {
  const { role, actor, controls, toast, confirm } = useApp();
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState(null);
  const inc = data.incident;
  const run = data.agent;
  const plan = run?.plan;
  const status = item?.status || inc.status;
  const operator = role === "sre" || role === "platform";
  const first = data.plan?.[0];
  const verification = inc.verification;
  const kill = controls?.kill_switch;

  const act = (fn, ok, c = "gr") => {
    setBusy(true);
    setMsg(null);
    return fn()
      .then((r) => {
        const text = ok(r);
        setMsg({ c, text });
        toast(text, c);
      })
      .catch((e) => {
        const text = `${e.message}${e.detail ? ` ${e.detail}` : ""}`;
        setMsg({ c: "rd", text });
        toast(text, "rd");
      })
      .finally(() => setBusy(false));
  };

  const decide = (decision, extra = {}) =>
    act(
      () => api.opDecision(id, { actor, role: ROLES[role], decision, ...extra }),
      () =>
        decision === "approve"
          ? `Approved by ${actor}: recorded as a demo action (no live cluster behind this recording)`
          : decision === "reject"
            ? `Rejected by ${actor}; a person owns it now`
            : `Edited to escalate by ${actor}; saved as a correction`,
      decision === "reject" ? "am" : "gr",
    );

  return (
    <div className="x-card">
      <h2>
        What to do
        {plan && (
          <span className={`x-b ${(POLICY[plan.policy] || POLICY.hold)[0]}`} title={plan.policy_reason}>
            {(POLICY[plan.policy] || POLICY.hold)[1]}
          </span>
        )}
      </h2>
      {!plan && <p className="x-mut">{run?.status === "running" ? "Waiting for the agent's plan…" : "No plan from the agent."}</p>}
      {plan && (
        <>
          <p className="x-big">
            {human(plan.action)} <span className="x-mut">·</span> <span className="x-mono">{plan.target}</span>
          </p>
          {!compact && <p style={{ marginTop: 6 }}>{plan.reason}</p>}
          <p className="x-mut x-sm" style={{ marginTop: 6 }}>
            Policy (decided in code, not by the model): {plan.policy_reason}
          </p>
        </>
      )}
      {kill && <div className="x-msg rd">Kill switch is on: nothing runs until a person releases it.</div>}
      {data.approval && !kill && <Countdown deadline={data.approval.deadline} minutes={data.approval.timeout_minutes} />}
      {status === "ESCALATED" && (
        <div className="x-msg am" style={{ display: "grid", gap: 8 }}>
          <span>Escalated: automatic handling stopped and a person owns this incident. Taking ownership returns it to planning; the escalation reason stays in the history.</span>
          {operator && data.kind === "baseline" && (
            <div>
              <button
                className="x-btn pri sm"
                disabled={busy}
                onClick={() => act(() => api.resume(id, { actor, role: ROLES[role] }), () => `${actor} took ownership: back to planning`)}
              >
                <Icon n="user" s={13} /> Take ownership
              </button>
            </div>
          )}
        </div>
      )}

      {operator && data.kind === "baseline" && first && (
        <div style={{ marginTop: 12, display: "grid", gap: 8 }}>
          <div className="x-mut x-sm">
            Fix through the safety chain: <b>{human(first.action)}</b> <span className="x-mono">{first.target}</span>
          </div>
          <div className="x-row-gap">
            {!["VERIFYING", "RESOLVED", "ESCALATED"].includes(status) && (
              <button
                className="x-btn pri"
                disabled={busy || kill}
                onClick={() =>
                  confirm({
                    title: `Approve ${human(first.action)}?`,
                    body: `${first.target}. It runs only if every safety guard passes, and it is recorded with your name (${actor}, ${ROLES[role]}).`,
                    ok: "Approve and run",
                    onOk: () =>
                      act(
                        () => api.execute(id, first.id, { actor, approved_by: actor }),
                        (r) => (r.result === "executed" ? `Executed: ${r.outcome?.effect || "applied once"}` : `${r.result}: ${r.reason || ""}`),
                      ),
                  })
                }
              >
                <Icon n="check" s={14} /> Approve and run
              </button>
            )}
            {status === "VERIFYING" && (
              <button className="x-btn pri" disabled={busy} onClick={() => act(() => api.verify(id, actor), (r) => r.verification?.note || "Verified")}>
                Verify recovery
              </button>
            )}
            {status === "VERIFYING" && verification?.symptom_resolved && (
              <button className="x-btn" disabled={busy} onClick={() => act(() => api.close(id, actor, ""), () => "Incident closed")}>
                Close incident
              </button>
            )}
          </div>
        </div>
      )}

      {operator && data.kind === "advanced" && plan && run?.status === "finished" && !["ACTION_RECORDED", "REJECTED"].includes(status) && (
        <div className="x-row-gap" style={{ marginTop: 12 }}>
          <button
            className="x-btn pri"
            disabled={busy}
            onClick={() =>
              confirm({
                title: `Approve ${human(plan.action)}?`,
                body: `${plan.target}. There is no live cluster behind this recording, so the approval is recorded as a demo action with your name.`,
                ok: "Approve",
                onOk: () => decide("approve"),
              })
            }
          >
            <Icon n="check" s={14} /> Approve
          </button>
          <button className="x-btn" disabled={busy} onClick={() => decide("edit", { action: "escalate", note: "edited from the console" })}>
            Edit: escalate instead
          </button>
          <button
            className="x-btn dng"
            disabled={busy}
            onClick={() =>
              confirm({ title: "Reject the plan?", body: "Nothing runs. The rejection is recorded in the audit log and a person owns the incident.", ok: "Reject", danger: true, onOk: () => decide("reject") })
            }
          >
            Reject
          </button>
        </div>
      )}
      {!operator && plan && <p className="x-mut x-sm" style={{ marginTop: 10 }}>Switch to On-call SRE or Platform engineer (top right) to approve or reject.</p>}
      {msg && <div className={`x-msg ${msg.c}`}>{msg.text}</div>}
      {verification && <p className="x-mut x-sm" style={{ marginTop: 8 }}>Last verification: {verification.note}</p>}
    </div>
  );
}

function OwnerCheck({ run }) {
  const { role, actor, toast } = useApp();
  const [done, setDone] = useState(null);
  const change = run?.attribution?.change;
  if (role !== "owner" || !change) return null;
  return (
    <div className="x-card">
      <h2>Is this attribution right?</h2>
      <p className="x-mut">You own the service it names. Your answer is saved and reused by later incidents (R14).</p>
      <div style={{ display: "grid", gap: 6, marginTop: 10 }}>
        {[
          ["confirmed", "Yes, this change caused it"],
          ["not_the_cause", "No, not this change"],
          ["deliberate_mitigation", "It was a deliberate mitigation"],
        ].map(([v, l]) => (
          <button
            key={v}
            className={`x-btn ${done === v ? "pri" : ""}`}
            onClick={() =>
              api
                .agentCorrect(run.run_id, { actor, role: "service owner", verdict: v })
                .then(() => (setDone(v), toast(`Recorded: ${l.toLowerCase()}`, "gr")))
                .catch((e) => toast(e.message, "rd"))
            }
          >
            {l}
          </button>
        ))}
      </div>
    </div>
  );
}

// ---------- agent trajectory ----------
function Countdown({ deadline, minutes }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);
  const left = Math.max(0, new Date(deadline).getTime() - now);
  const mm = Math.floor(left / 60000);
  const ss = String(Math.floor((left % 60000) / 1000)).padStart(2, "0");
  return (
    <p className="x-sm x-am" style={{ marginTop: 8 }} title={`Approval timeout: ${minutes} minutes, set in config/platform.toml`}>
      <Icon n="clock" s={12} /> Waiting for a person: escalates in {mm}:{ss} if nobody decides. It never approves on its own.
    </p>
  );
}

export function Trail({ run, flagged = [] }) {
  const { actor, role, toast, confirm } = useApp();
  const [answer, setAnswer] = useState("");
  const canTakeOver = ["running", "needs_review"].includes(run.status) && (role === "sre" || role === "platform");
  const takeOver = () =>
    confirm({
      title: "Take over from the agent?",
      body: `The agent stops at step ${(run.steps || []).length} and you own the incident (${actor}, ${ROLES[role]}). Recorded in the audit log.`,
      ok: "Take over",
      danger: true,
      onOk: () =>
        api
          .takeOver(run.run_id, { actor, role: ROLES[role] })
          .then(() => toast(`${actor} took over: the agent stopped`, "am"))
          .catch((e) => toast(e.message, "rd")),
    });
  const u = run.usage || {};
  const lim = u.limits || {};
  return (
    <div className="x-card">
      <h2>
        <span>
          AI agent trajectory <span className="x-mut x-sm">· {run.planner}</span>
          {run.status === "running" && (
            <span className="x-think">
              <i />
              <i />
              <i />
            </span>
          )}
        </span>
        <span className="x-row-gap">
          <span className="x-mut x-sm" title="Budget guardrail: the run stops and escalates when any limit is used up">
            {u.steps}/{lim.steps} steps · {u.tool_calls} tools · {(u.tokens || 0).toLocaleString()} tokens · {u.seconds}s
          </span>
          {canTakeOver && (
            <button className="x-btn sm dng" onClick={takeOver} title="Stop the agent now and handle the incident yourself">
              <Icon n="user" s={12} /> Take over
            </button>
          )}
        </span>
      </h2>
      {run.degraded && <div className="x-msg am" style={{ marginTop: 0, marginBottom: 10 }}>{run.degraded}</div>}
      {run.stop_reason && <div className="x-msg rd" style={{ marginTop: 0, marginBottom: 10 }}>{run.stop_reason}</div>}
      <ol className="x-trail">
        {(run.steps || []).map((s) => {
          const [c, l] = KIND[s.kind] || ["x-g0", s.kind];
          return (
            <li key={s.n} className={s.kind}>
              <span className="n">{s.n}</span>
              <div style={{ minWidth: 0 }}>
                <div className="x-row-gap">
                  <span className={`x-b ${c}`}>{l}</span>
                  {s.tool && <code>{s.tool}</code>}
                  {s.tool && Object.keys(s.args || {}).length > 0 && <span className="x-mut x-sm" style={{ overflowWrap: "anywhere" }}>{short(JSON.stringify(s.args), 120)}</span>}
                </div>
                {s.thought && (
                  <p className="x-thought">
                    <WithEvidence text={short(s.thought, 280)} runId={run.run_id} flagged={flagged} />
                  </p>
                )}
                {s.kind === "rejected" && (
                  <p className="x-rd x-sm" style={{ marginTop: 4 }}>
                    {s.guardrail?.layer} guardrail: {(s.guardrail?.problems || []).join("; ")}
                  </p>
                )}
                {s.note && s.kind !== "rejected" && (
                  <p className="x-mut x-sm" style={{ marginTop: 4, overflowWrap: "anywhere" }}>
                    <WithEvidence text={short(s.note, 260)} runId={run.run_id} flagged={flagged} />
                  </p>
                )}
                <div className="x-meta">
                  {s.planner} · {s.duration_ms} ms{s.tokens ? ` · ${s.tokens} tokens` : ""}
                </div>
              </div>
            </li>
          );
        })}
      </ol>
      {run.status === "needs_review" && (
        <div className="x-msg am" style={{ display: "grid", gap: 8 }}>
          <span>
            <b>The agent asks:</b> {run.question}
          </span>
          <div className="x-row-gap">
            <input className="x-in" style={{ flex: 1, minWidth: 200 }} value={answer} onChange={(e) => setAnswer(e.target.value)} placeholder="Your answer, e.g. No other change that I know of." />
            <button
              className="x-btn pri"
              disabled={!answer.trim()}
              onClick={() =>
                api
                  .agentAnswer(run.run_id, actor, answer.trim())
                  .then(() => (setAnswer(""), toast("Answer sent: the agent continues", "gr")))
                  .catch((e) => toast(e.message, "rd"))
              }
            >
              Answer as {actor}
            </button>
          </div>
        </div>
      )}
      {run.summary && <div className="x-msg gr">{run.summary}</div>}
    </div>
  );
}

function Review({ r, close }) {
  return (
    <div className="x-card" style={{ marginBottom: 14, borderColor: "color-mix(in srgb, var(--ac) 45%, var(--bd))" }}>
      <h2>
        Post-incident review · generated from the audit log
        <button className="x-btn sm ghost" onClick={close}>
          <Icon n="x" s={14} />
        </button>
      </h2>
      <p>
        <b>{r.title}</b> · {r.severity} · {human(r.status)}
      </p>
      {r.summary && <p style={{ marginTop: 6 }}>{r.summary}</p>}
      <p className="x-mut" style={{ marginTop: 6 }}>
        Agent: {r.agent.steps} steps by {r.agent.planner}, {r.agent.guardrail_rejections.length} guardrail rejection(s), {r.agent.injection_flags} injection flag(s). People
        involved: {r.people.join(", ") || "none yet"}.
      </p>
      <div className="x-mut x-sm" style={{ marginTop: 10 }}>
        Follow-ups
      </div>
      <ul className="x-list">
        {r.follow_ups.map((f) => (
          <li key={f}>{f}</li>
        ))}
      </ul>
    </div>
  );
}

// ---------- remediation: every plan waiting on a person, with its safety checks ----------
export function Remediation() {
  const { open, go } = useApp();
  return (
    <div className="x-page">
      <div className="x-ph">
        <div>
          <h1>Remediation &amp; approval</h1>
          <p>Nothing risky runs without passing the safety chain and, where the policy says so, a person's approval.</p>
        </div>
      </div>
      {open.length === 0 && (
        <div className="x-card x-empty">
          <b>No open incidents, so nothing to approve.</b>
          Plans appear here when the agent proposes a fix.
          <div style={{ marginTop: 12 }}>
            <button className="x-btn" onClick={() => go("test")}>
              Test the AI with an incident
            </button>
          </div>
        </div>
      )}
      <div className="x-grid x-g2">
        {open.map((i) => (
          <PlanCard key={i.id} item={i} />
        ))}
      </div>
    </div>
  );
}

function PlanCard({ item }) {
  const { go, controls } = useApp();
  const [data] = usePoll(() => api.opIncident(item.id), [item.id], 3000);
  const [guards, setGuards] = useState(null);
  useEffect(() => {
    if (item.kind !== "baseline") return;
    api
      .incident(item.scenario, "corrected", undefined)
      .then((r) => setGuards(r.plan.actions))
      .catch(() => setGuards([]));
  }, [item.scenario, item.kind, controls?.autonomy, controls?.kill_switch]);
  if (!data) return <SkeletonCard lines={4} />;
  const first = guards?.[0];
  return (
    <div className="x-card hov" style={{ display: "grid", gap: 10, alignContent: "start" }}>
      <div className="x-row-gap" style={{ justifyContent: "space-between" }}>
        <span className="x-row-gap">
          <Sev s={item.severity} live /> <b>{item.title}</b>
        </span>
        <button className="x-link x-mono" onClick={() => go(`incident/${item.id}`)}>
          {item.id} →
        </button>
      </div>
      <Plan data={data} item={item} id={item.id} compact />
      {first && (
        <div>
          <div className="x-mut x-sm" style={{ marginBottom: 4 }}>
            Safety chain for <b>{human(first.action)}</b> (current autonomy):
          </div>
          {(first.guards || []).map((g, k) => (
            <div key={k} className="x-check x-sm" title={g.reason}>
              <span className={g.decision === "allow" ? "x-gr" : g.decision === "needs_approval" ? "x-am" : "x-rd"} style={{ whiteSpace: "nowrap", minWidth: 118, flex: "none" }}>
                {g.decision === "allow" ? "✓ passed" : g.decision === "needs_approval" ? "⏸ needs approval" : "✕ refused"}
              </span>
              <span style={{ minWidth: 0, overflowWrap: "anywhere" }}>
                <b style={{ fontWeight: 500 }}>{g.guard}</b>
                <span className="x-mut"> · {short(g.reason, 90)}</span>
              </span>
            </div>
          ))}
        </div>
      )}
      {item.kind === "advanced" && <p className="x-mut x-sm">Advanced recording: approvals are recorded as demo actions (no live cluster behind it).</p>}
    </div>
  );
}
