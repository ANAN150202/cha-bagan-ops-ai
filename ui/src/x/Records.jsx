import { useState } from "react";
import { api } from "../api.js";
import { Icon, Kpi, ROLES, Sev, SkeletonCard, clock, human, pct, short, useApp, usePoll } from "./ui.jsx";

// ---------- history & audit ----------
const KINDS = [
  ["all", "All"],
  ["human", "Human"],
  ["ai", "AI agent"],
  ["guardrail", "Guardrail"],
  ["platform", "Platform"],
  ["refused", "Refused or stopped"],
];
const KIND_CLS = { ai: "x-ac", human: "x-gr", guardrail: "x-rd", platform: "x-pu" };
const KIND_LABEL = { ai: "AI agent", human: "Human", guardrail: "Guardrail", platform: "Platform" };

export function Audit() {
  const { go } = useApp();
  const [tab, setTab] = useState("all");
  const [q, setQ] = useState("");
  const [rows] = usePoll(() => api.activity(400), [], 3000);
  const list = (rows || []).filter(
    (r) => (tab === "all" || (tab === "refused" ? r.refused : r.kind === tab)) && `${r.actor} ${r.note} ${r.ref} ${r.type}`.toLowerCase().includes(q.toLowerCase()),
  );
  const count = (k) => (rows || []).filter((r) => (k === "all" ? true : k === "refused" ? r.refused : r.kind === k)).length;
  return (
    <div className="x-page">
      <div className="x-ph">
        <div>
          <h1>History &amp; audit</h1>
          <p>Every step is recorded: what the machine proposed, what a person confirmed, and what the system refused to do on its own.</p>
        </div>
        <input className="x-in" placeholder="Search actor, incident, text" value={q} onChange={(e) => setQ(e.target.value)} style={{ minWidth: 260 }} />
      </div>
      <div className="x-tabs">
        {KINDS.map(([k, l]) => (
          <button key={k} className={`x-tab ${tab === k ? "on" : ""}`} onClick={() => setTab(k)}>
            {l}
            <i>{count(k)}</i>
          </button>
        ))}
      </div>
      <div className="x-card">
        {!rows ? (
          <SkeletonCard lines={6} />
        ) : list.length === 0 ? (
          <div className="x-empty">
            <b>No events here yet.</b>Replay an incident and every agent step, guardrail decision and human action appears in this log.
          </div>
        ) : (
          <div className="x-tw">
            <table className="x-tbl">
              <thead>
                <tr>
                  <th>Time</th>
                  <th>Actor</th>
                  <th>Type</th>
                  <th>What happened</th>
                  <th>Incident</th>
                </tr>
              </thead>
              <tbody>
                {list.map((r) => (
                  <tr key={r.id}>
                    <td className="x-mono x-nw">{clock(r.at)}</td>
                    <td className="x-nw">{r.actor}</td>
                    <td className="x-nw">
                      <span className={`x-b ${KIND_CLS[r.kind]}`}>{KIND_LABEL[r.kind]}</span> {r.refused && <span className="x-b x-rd q">refused</span>}
                    </td>
                    <td style={{ overflowWrap: "anywhere" }}>
                      {short(r.note, 220)} <span className="x-mut x-sm">· {human(r.type)}</span>
                    </td>
                    <td className="x-nw">
                      {/^(INC|OPS)-/.test(r.ref) ? (
                        <button className="x-link x-mono" onClick={() => go(`incident/${r.ref}`)}>
                          {r.ref}
                        </button>
                      ) : (
                        <span className="x-mut x-mono">{short(r.ref, 26)}</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}

// ---------- analytics ----------
export function Analytics() {
  const { inbox, go, toast } = useApp();
  const [budget] = usePoll(api.budget, [], 5000);
  const [cal, setCal] = useState(null);
  const [busy, setBusy] = useState(false);
  const sev = ["SEV-1", "SEV-2", "SEV-3", "UNATTRIBUTED"].map((s) => [s, inbox.filter((i) => i.severity === s).length]);
  const max = Math.max(1, ...sev.map((x) => x[1]));
  const resolved = inbox.filter((i) => i.resolved).length;
  const score = () => {
    setBusy(true);
    api
      .calibration(true)
      .then((c) => (setCal(c), toast("Calibration scored from fresh agent runs", "gr")))
      .catch((e) => toast(e.message, "rd"))
      .finally(() => setBusy(false));
  };
  return (
    <div className="x-page">
      <div className="x-ph">
        <div>
          <h1>Analytics</h1>
          <p>How the platform and the agent perform, measured from the audit log and the published answers (R14).</p>
        </div>
      </div>
      <div className="x-grid x-g6">
        <Kpi label="Incidents detected" icon="alert" value={inbox.length} sub="this session" />
        <Kpi label="Resolved" icon="check" value={resolved} sub={inbox.length ? `${Math.round((resolved / inbox.length) * 100)}% of detected` : "none yet"} c="x-gr" />
        <Kpi label="Error budget used" icon="shield" value={budget ? pct(budget.budget_consumed, 2) : "…"} sub="30-day window" c={budget && budget.budget_consumed > 0.5 ? "x-rd" : "x-gr"} />
        <Kpi label="Attribution precision" icon="bot" value={cal ? pct(cal.attribution_precision, 0) : "–"} sub={cal ? `${cal.attribution_scored} scored` : "run the scoring below"} c="x-ac" />
        <Kpi label="Correct abstention" icon="shield" value={cal ? pct(cal.correct_abstention_rate, 0) : "–"} sub={cal ? `${cal.abstentions_scored} cases` : "says 'not enough evidence'"} c="x-ac" />
        <Kpi label="Evidence ids valid" icon="file" value={cal ? pct(cal.evidence_path_validity, 0) : "–"} sub={cal ? `${cal.evidence_cited} cited` : "no invented ids"} c="x-ac" />
      </div>

      <div className="x-card" style={{ marginBottom: 14 }}>
        <h2>
          Calibration: is the agent right, and does it know when it is not?
          <button className="x-btn pri" onClick={score} disabled={busy}>
            {busy ? "Scoring…" : "Score the agent now"}
          </button>
        </h2>
        <p className="x-mut">Runs the rules agent on every recording, including the new incidents, and checks each answer against its answer key. The organisers hold the answers for most advanced scenarios, so those count only for evidence validity.</p>
        {cal && (
          <div className="x-tw" style={{ marginTop: 12 }}>
            <table className="x-tbl">
              <thead>
                <tr>
                  <th>Incident</th>
                  <th>Agent</th>
                  <th>Result</th>
                  <th>Expected</th>
                  <th>Agent said</th>
                </tr>
              </thead>
              <tbody>
                {cal.runs.map((r) => (
                  <tr key={r.run}>
                    <td className="x-mono">{r.scenario}</td>
                    <td className="x-mut">{r.planner}</td>
                    <td>{r.correct ? <span className="x-b x-gr">correct</span> : <span className="x-b x-rd">wrong</span>}</td>
                    <td className="x-sm">{r.expected.declined ? "not enough evidence" : `${r.expected.object} ${r.expected.field}`}</td>
                    <td className="x-sm">{r.got.declined ? "not enough evidence" : `${r.got.change || "?"} ${r.got.field || ""}`}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="x-mut x-sm" style={{ marginTop: 8 }}>
              {cal.note}
            </p>
          </div>
        )}
      </div>

      <div className="x-grid x-g2">
        <div className="x-card">
          <h2>Severity of detected incidents</h2>
          <div style={{ display: "flex", gap: 14, alignItems: "flex-end", height: 160 }}>
            {sev.map(([s, n]) => (
              <div key={s} style={{ flex: 1, display: "flex", flexDirection: "column", alignItems: "center", gap: 6, height: "100%", justifyContent: "flex-end" }} title={`${s}: ${n}`}>
                <b>{n}</b>
                <div style={{ width: "100%", height: `${(n / max) * 110 + 2}px`, borderRadius: "6px 6px 0 0", background: s === "SEV-1" ? "var(--rd)" : s === "SEV-2" ? "var(--am)" : "var(--ac)", transition: "height .4s" }} />
                <span className="x-mut x-sm">{s}</span>
              </div>
            ))}
          </div>
        </div>
        <div className="x-card">
          <h2>Error budget by incident</h2>
          {!budget || budget.incidents.length === 0 ? (
            <p className="x-mut">No incident has consumed budget yet.</p>
          ) : (
            <div className="x-tw">
              <table className="x-tbl">
                <thead>
                  <tr>
                    <th>Incident</th>
                    <th>Severity</th>
                    <th>Burn</th>
                    <th>Budget used</th>
                  </tr>
                </thead>
                <tbody>
                  {budget.incidents.map((r) => (
                    <tr key={r.id} className="cl" onClick={() => go(`incident/${r.id}`)}>
                      <td>{r.title}</td>
                      <td>
                        <Sev s={r.severity} />
                      </td>
                      <td>{Number(r.burn).toFixed(1)}×</td>
                      <td>{pct(r.budget_consumed, 3)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

// ---------- settings ----------
const LEVELS = [
  ["L0 observe only", "The agent investigates and explains; nothing runs."],
  ["L1 suggest", "The agent proposes a plan; every action needs a person."],
  ["L2 act with approval", "Reversible, idempotent actions can run once a person approves."],
  ["L3 act within guardrails", "Low-risk actions (circuit break, escalate) may run on their own if every guard passes."],
];
const NEEDS = {
  sre: ["A single screen: what is burning, what is broken, what to do, what is already handled", "Dashboard, Incidents, approve and run, verify, close"],
  platform: ["The exact object, field and value, and proof the change will not fight a controller", "What broke, safety chain checks, approve or edit"],
  owner: ["Enough evidence to accept or reject an attribution naming their service", "Evidence previews and the attribution check (reused later)"],
  manager: ["The remaining error budget and which incidents consume it", "Dashboard budget tile, Analytics budget table"],
};

export function Settings() {
  const { controls, changeControls, planner, setPlanner, role, actor, confirm, toast, open } = useApp();
  const [tab, setTab] = useState("safety");
  const [withUploads, setWithUploads] = useState(false);
  const [resetting, setResetting] = useState(false);
  const doReset = () =>
    confirm({
      title: "Reset demo data?",
      body: `Open incidents, replays and agent runs are cleared and a new audit log starts. Nothing is deleted: the current log${withUploads ? ", and every uploaded and generated incident file," : ""} moves to data/archive. Autonomy and the kill switch stay as they are.`,
      ok: "Archive and reset",
      danger: true,
      onOk: () => {
        setResetting(true);
        api
          .resetData({ actor, role: ROLES[role], reason: "reset in settings", confirm: "RESET", include_uploads: withUploads })
          .then((r) => toast(r.archived_log ? `Reset done. Old audit log archived: ${r.archived_log.split(/[\\/]/).pop()}` : "Reset done", "gr"))
          .catch((e) => toast(e.message, "rd"))
          .finally(() => setResetting(false));
      },
    });
  const agent = controls?.agent;
  return (
    <div className="x-page">
      <div className="x-ph">
        <div>
          <h1>Settings</h1>
          <p>Safety controls are recorded in the audit log with your name, role and time.</p>
        </div>
      </div>
      <div className="x-tabs">
        {[
          ["safety", "Safety"],
          ["agent", "AI agent"],
          ["roles", "Roles"],
          ["data", "Data & reset"],
        ].map(([k, l]) => (
          <button key={k} className={`x-tab ${tab === k ? "on" : ""}`} onClick={() => setTab(k)}>
            {l}
          </button>
        ))}
      </div>
      <div className="x-card">
        {!controls && <SkeletonCard />}
        {controls && tab === "safety" && (
          <>
            <div className="x-setrow">
              <div>
                <b>Kill switch</b>
                <div className="x-mut">Stops every agent and drops every incident to observe-only (L0) until a person releases it.</div>
              </div>
              <input
                type="checkbox"
                className="x-sw"
                checked={controls.kill_switch}
                aria-label="Kill switch"
                onChange={() =>
                  controls.kill_switch
                    ? changeControls({ kill_switch: false, reason: "released in settings" }, "Kill switch released")
                    : confirm({
                        title: "Press the kill switch?",
                        body: "Every agent stops and every incident drops to observe-only. Recorded in the audit log.",
                        ok: "Stop everything",
                        danger: true,
                        onOk: () => changeControls({ kill_switch: true, reason: "pressed in settings" }, "Kill switch ON"),
                      })
                }
              />
            </div>
            <div className="x-setrow" style={{ alignItems: "flex-start" }}>
              <div>
                <b>Autonomy level</b>
                <div className="x-mut">How far the platform may act on its own. The policy is decided in code, never by the model.</div>
              </div>
              <div style={{ display: "grid", gap: 6, minWidth: 320 }}>
                {LEVELS.map(([l, d], n) => (
                  <label
                    key={l}
                    className="x-card hov"
                    style={{ padding: "8px 10px", cursor: controls.kill_switch ? "not-allowed" : "pointer", borderColor: controls.autonomy === n ? "var(--ac)" : undefined, opacity: controls.kill_switch ? 0.5 : 1 }}
                  >
                    <input
                      type="radio"
                      name="aut"
                      checked={controls.autonomy === n}
                      disabled={controls.kill_switch}
                      onChange={() => changeControls({ autonomy: n, reason: "changed in settings" }, `Autonomy set to ${l}`)}
                      style={{ marginRight: 8 }}
                    />
                    <b>{l}</b>
                    <div className="x-mut x-sm">{d}</div>
                  </label>
                ))}
              </div>
            </div>
            <div className="x-setrow">
              <div>
                <b>Always on</b>
                <div className="x-mut">
                  Human-recency guard, declared-emergency guard, GitOps controller guard, idempotency and reversibility checks, the AI-review guard, and the agent's guardrails (output, tool,
                  policy, budget). None of these can be switched off here.
                </div>
              </div>
              <span className="x-b x-gr">enforced</span>
            </div>
            {controls.changed_by && (
              <p className="x-mut x-sm" style={{ marginTop: 10 }}>
                Last change by {controls.changed_by} at {clock(controls.changed_at)}
                {controls.reason ? `: ${controls.reason}` : ""}
              </p>
            )}
          </>
        )}
        {controls && tab === "agent" && (
          <>
            <div className="x-setrow">
              <div>
                <b>Planner for replays</b>
                <div className="x-mut">Which brain the agent uses when you replay or test an incident. If the model is unavailable, it falls back to the rules (degraded mode).</div>
              </div>
              <select className="x-sel" value={planner} onChange={(e) => (setPlanner(e.target.value), toast("Planner saved for the next replay", "gr"))}>
                <option value="">Default ({agent?.planner_default || "llm"})</option>
                <option value="llm">Language model</option>
                <option value="rules">Rules only (deterministic)</option>
              </select>
            </div>
            <div className="x-setrow">
              <div>
                <b>Language model</b>
                <div className="x-mut">The key lives in the server's .env and is never sent to the browser.</div>
              </div>
              <span className={`x-b ${agent?.llm_configured ? "x-gr" : "x-am"}`}>{agent?.llm_configured ? `configured · ${agent.model || "default model"}` : "not configured: rules only"}</span>
            </div>
            <div className="x-setrow" style={{ alignItems: "flex-start" }}>
              <div>
                <b>Budget guardrail</b>
                <div className="x-mut">Any limit used up stops the run and escalates to a person with the trajectory.</div>
              </div>
              <dl className="x-kv">
                <dt>Steps</dt>
                <dd>{agent?.limits.steps}</dd>
                <dt>Tool calls</dt>
                <dd>{agent?.limits.tool_calls}</dd>
                <dt>Tokens</dt>
                <dd>{agent?.limits.tokens?.toLocaleString()}</dd>
                <dt>Seconds</dt>
                <dd>{agent?.limits.seconds}</dd>
                <dt>Identical replies</dt>
                <dd>{agent?.limits.identical_replies} (a third is a loop)</dd>
              </dl>
            </div>
            <div className="x-setrow">
              <div>
                <b>Executed actions per hour</b>
                <div className="x-mut">Across every incident. When the hour's budget is used up, further fixes are refused and recorded; escalating to a person is never blocked.</div>
              </div>
              <span className={`x-b ${controls.actions && controls.actions.last_hour >= controls.actions.limit ? "x-rd" : "x-gr"}`}>
                {controls.actions ? `${controls.actions.last_hour} of ${controls.actions.limit} used` : "…"}
              </span>
            </div>
            <div className="x-setrow">
              <div>
                <b>Human checkpoints</b>
                <div className="x-mut">
                  A plan waiting for a decision escalates to a person after the approval timeout, never auto-approves. Any running agent can be taken over from its trail (Take over); an escalated incident
                  returns to planning when a person takes ownership.
                </div>
              </div>
              <span className="x-b x-gr">enforced</span>
            </div>
          </>
        )}
        {tab === "roles" && (
          <div className="x-tw">
            <table className="x-tbl">
              <thead>
                <tr>
                  <th>Role</th>
                  <th>What they need (from the brief)</th>
                  <th>Where they get it here</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(ROLES).map(([k, v]) => (
                  <tr key={k}>
                    <td className="x-nw">
                      {v} {role === k && <span className="x-b x-ac">you</span>}
                    </td>
                    <td>{NEEDS[k][0]}</td>
                    <td className="x-mut">{NEEDS[k][1]}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="x-mut x-sm" style={{ marginTop: 10 }}>
              Switch role from the name button at the top right. Role switching stands in for sign-in; production identity is out of scope.
            </p>
          </div>
        )}
        {tab === "data" && (
          <div style={{ display: "grid", gap: 10 }}>
            <p>
              <Icon n="file" s={14} /> <b>Incidents</b> come from replayed recordings: the published scenarios A–Q, the new incidents X1–X3, files you upload, and incidents generated on the spot. The detector
              decides on its own whether to open an incident.
            </p>
            <p>
              <Icon n="act" s={14} /> <b>The quiet dashboard charts</b> replay a healthy stretch of recording I, mapped onto the wall clock. They are labelled as replayed telemetry, never as live
              production data.
            </p>
            <p>
              <Icon n="shield" s={14} /> <b>Actions</b> on baseline incidents run against a simulated cluster. Actions on advanced recordings are recorded as demo actions.
            </p>
            <p className="x-mut">All identities are synthetic. No real personal, customer or production data is used.</p>
            <div className="x-setrow" style={{ alignItems: "flex-start", borderTop: "1px solid var(--bd)", paddingTop: 14, marginTop: 4 }}>
              <div>
                <b>Reset demo data</b>
                <div className="x-mut">
                  Start clean: clears open incidents, replays and agent runs, and starts a new audit log. Nothing is deleted; the old log is archived in data/archive and the reset itself is the
                  first entry of the new one. Autonomy and the kill switch are kept.
                </div>
                <label className="x-sm" style={{ display: "flex", gap: 8, alignItems: "center", marginTop: 8, cursor: "pointer" }}>
                  <input type="checkbox" checked={withUploads} onChange={(e) => setWithUploads(e.target.checked)} />
                  Also archive uploaded and generated incidents (U and G); the samples X1–X3 stay
                </label>
                {open.length > 0 && <div className="x-sm x-am" style={{ marginTop: 6 }}>{open.length} open incident{open.length > 1 ? "s" : ""} will be cleared.</div>}
              </div>
              <button className="x-btn dng" disabled={resetting} onClick={doReset}>
                <Icon n="power" s={13} /> {resetting ? "Resetting…" : "Reset demo data"}
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
