import { useState } from "react";
import { api } from "../api.js";
import { Icon, Kpi, LineChart, Sev, SkeletonCard, Status, ago, clock, fx, human, needsYou, num, pct, short, useApp, usePoll } from "./ui.jsx";

const ms = (x) => (x === null || x === undefined ? "n/a" : `${Math.round(x)} ms`);

// ---------- dashboard ----------
export function Dashboard() {
  const { open, waiting, inbox, go, controls, watches } = useApp();
  const [feed] = usePoll(() => api.telemetry(60), [], 15000);
  const [budget] = usePoll(api.budget, [], 5000);
  const [acts] = usePoll(() => api.activity(9), [], 3000);
  const [svcs] = usePoll(api.services, [], 4000);
  const top = open[0];
  const sev1 = open.filter((i) => i.severity === "SEV-1").length;
  const investigating = open.filter((i) => i.agent?.status === "running").length;
  const resolved = inbox.filter((i) => i.resolved).slice(0, 5);
  const watching = watches.filter((w) => w.status === "watching");
  const topWatch = top ? [...watches].reverse().find((w) => w.incident === top.id && w.seen?.length > 1) : null;

  const burn = top ? top.burn : feed?.burn_1h;
  const rate = top ? top.user_error_rate : feed?.error_rate_1h;

  return (
    <div className="x-page">
      <div className="x-ph">
        <div>
          <h1>Dashboard</h1>
          <p>Payments platform · service mesh · {feed ? `updated ${clock(feed.points.at(-1)?.at)}` : "connecting…"}</p>
        </div>
        <div className="x-row-gap">
          <button className="x-btn" onClick={() => go("test")}>
            <Icon n="flask" s={14} /> Test the AI
          </button>
          <button className="x-btn pri" onClick={() => go("incidents")}>
            <Icon n="alert" s={14} /> Incidents
          </button>
        </div>
      </div>

      {top ? (
        <div className={`x-alert ${top.severity === "SEV-1" ? "rd" : "am"}`}>
          <div style={{ minWidth: 0 }}>
            <h3>
              <Sev s={top.severity} live /> {top.title} <span className="x-mut x-mono">{top.id}</span>
            </h3>
            <p>{short(top.headline, 180)}</p>
            <p>
              {top.agent?.status === "running" ? (
                <span className="x-ac">
                  AI agent investigating
                  <span className="x-think">
                    <i />
                    <i />
                    <i />
                  </span>
                </span>
              ) : (
                <span className={needsYou(top) ? "x-am" : ""}>{top.handling}</span>
              )}
              {open.length > 1 && <span className="x-mut"> · {open.length - 1} more open</span>}
            </p>
          </div>
          <button className="x-btn pri" onClick={() => go(`incident/${top.id}`)}>
            Open investigation →
          </button>
        </div>
      ) : (
        <div className="x-alert gr">
          <div>
            <h3>
              <span className="x-heart" /> All quiet: the platform is watching {svcs ? svcs.length : 8} services
            </h3>
            <p>
              No incident is open. The detector checks the edge burn rate, failing calls inside the mesh and the latency SLO every minute.
              {watching.length > 0 && <b className="x-ac"> A replay is running now…</b>}
            </p>
          </div>
          <span className="x-mut x-sm">{feed ? `last check ${clock(feed.points.at(-1)?.at)}` : ""}</span>
        </div>
      )}

      <div className="x-grid x-g6">
        <Kpi
          label="Error budget left"
          icon="shield"
          value={budget ? pct(budget.budget_remaining, 1) : "…"}
          sub={budget ? `30-day window, objective ${pct(budget.objective, 1)}` : ""}
          c={budget && budget.budget_remaining < 0.5 ? "x-rd" : "x-gr"}
          bar={budget?.budget_remaining}
        />
        <Kpi
          label="Burn rate"
          icon="zap"
          value={burn === undefined ? "…" : fx(burn)}
          sub={top ? `over the incident window, ${top.id}` : "last hour · page line 1×"}
          c={burn >= 1 ? "x-rd" : "x-gr"}
          title="How fast the error budget is being spent. 1× spends exactly the 30-day budget in 30 days."
        />
        <Kpi
          label="User error rate"
          icon="act"
          value={rate === undefined ? "…" : pct(rate, 2)}
          sub={top ? "seen by users at the edge" : "last hour at the edge"}
          c={rate >= 0.001 ? "x-rd" : "x-gr"}
        />
        <Kpi label="Open incidents" icon="alert" value={open.length} sub={sev1 ? `${sev1} SEV-1` : "none critical"} c={sev1 ? "x-rd" : "x-gr"} />
        <Kpi
          label="AI agent"
          icon="bot"
          value={controls?.kill_switch ? "Stopped" : investigating ? "Working" : waiting.length ? "Waiting" : "Idle"}
          sub={controls?.kill_switch ? "kill switch is on" : investigating ? `${investigating} investigation(s) live` : waiting.length ? `${waiting.length} need your decision` : "watching for incidents"}
          c={controls?.kill_switch ? "x-rd" : investigating ? "x-ac" : waiting.length ? "x-am" : "x-gr"}
        />
        <Kpi
          label="Autonomy"
          icon="cog"
          value={controls ? (controls.kill_switch ? "L0" : `L${controls.autonomy}`) : "…"}
          sub={controls ? (controls.kill_switch ? "observe only (kill switch)" : ["observe only", "suggest", "act with approval", "act within guardrails"][controls.autonomy]) : ""}
          c={controls?.kill_switch ? "x-rd" : "x-g0"}
        />
      </div>

      <div className="x-grid x-g21">
        <div className="x-card">
          {topWatch ? (
            <>
              <div className="x-ch">
                <span>
                  Detector readings · <span className="x-mono">{top.id}</span>
                </span>
                <span className="x-b x-rd q">burn per minute · page line 1×</span>
              </div>
              <LineChart
                points={topWatch.seen}
                value={(t) => t.burn}
                format={(t) => `burn ${fx(t.burn)} · users ${pct(t.user_error_rate)} · mesh ${pct(t.raw_error_rate)}`}
                label={(t) => `minute ${t.minute} · ${clock(t.at)}`}
                color="var(--rd)"
                threshold={1}
                thresholdLabel="page line"
              />
              <p className="x-mut x-sm" style={{ marginTop: 6 }}>
                Trigger: {topWatch.reason}
              </p>
              <hr className="x-hr" />
              <div className="x-ch" style={{ marginBottom: 6 }}>
                <span className="x-mut x-sm">Background feed · edge error rate, last hour</span>
                <span className="x-b q x-g0" title={feed?.source}>
                  replayed telemetry
                </span>
              </div>
            </>
          ) : (
            <div className="x-ch">
              <span>Edge error rate · last hour</span>
              <span className="x-b q x-g0" title={feed?.source}>
                replayed telemetry
              </span>
            </div>
          )}
          {feed ? (
            <LineChart
              points={feed.points}
              height={topWatch ? 90 : 150}
              value={(p) => p.error_rate * 100}
              format={(p) => `${pct(p.error_rate, 3)} errors · ${num(p.requests)} req`}
              color={topWatch ? "var(--tx2)" : "var(--rd)"}
              threshold={(1 - feed.objective) * 100}
              thresholdLabel="budget line"
            />
          ) : (
            <SkeletonCard />
          )}
          <div className="x-grid x-g2" style={{ marginTop: 14, marginBottom: 0 }}>
            <div>
              <div className="x-mut x-sm">Requests per minute</div>
              {feed && <LineChart height={90} points={feed.points} value={(p) => p.requests} format={(p) => `${num(p.requests)} requests`} />}
            </div>
            <div>
              <div className="x-mut x-sm">p95 latency (SLO 300 ms)</div>
              {feed && <LineChart height={90} points={feed.points} value={(p) => p.p95_ms} format={(p) => `p95 ${ms(p.p95_ms)}`} color="var(--cy)" threshold={300} />}
            </div>
          </div>
        </div>

        <div className="x-card">
          <div className="x-ch">
            <span>Activity</span>
            <button className="x-btn sm" onClick={() => go("audit")}>
              View all
            </button>
          </div>
          <Feed items={acts} empty="Nothing has happened yet. Agent steps, human decisions and guardrail refusals appear here." />
        </div>
      </div>

      <div className="x-grid x-g2">
        <div className="x-card">
          <div className="x-ch">
            <span>Service health</span>
            <span className="x-mut x-sm">hover a service</span>
          </div>
          <div className="x-svc">
            {(svcs || []).map((s) => (
              <div key={s.id} title={`${s.id} · owner ${s.owner} · ${s.edge_path ? "on the payment path" : "off the payment path"} · ${s.state}${s.incident ? ` (${s.incident})` : ""}`}>
                <b>
                  <span className={`lamp ${s.state}`} /> {s.id}
                </b>
                <span className="x-mut x-sm">
                  {s.owner} · {s.edge_path ? "payment path" : "internal"}
                </span>
                {s.incident && (
                  <div>
                    <button className="x-link x-sm" onClick={() => go(`incident/${s.incident}`)}>
                      {s.incident} →
                    </button>
                  </div>
                )}
              </div>
            ))}
            {!svcs && <SkeletonCard lines={2} />}
          </div>
        </div>
        <div className="x-card">
          <div className="x-ch">
            <span>Waiting for a person</span>
            <span className={`x-b ${waiting.length ? "x-am" : "x-gr"}`}>{waiting.length} pending</span>
          </div>
          {waiting.length === 0 && (
            <div className="x-empty">
              <b>Nothing needs your decision.</b>
              Plans the AI cannot run on its own will wait here for approval.
            </div>
          )}
          {waiting.map((i) => (
            <div key={i.id} className="x-card hov" style={{ marginBottom: 8, cursor: "pointer", background: "var(--bg2)" }} onClick={() => go(`incident/${i.id}`)}>
              <div className="x-row-gap">
                <Sev s={i.severity} /> <b>{i.title}</b> <span className="x-mono x-mut">{i.id}</span>
              </div>
              <p className="x-am x-sm" style={{ marginTop: 4 }}>
                {i.handling}
              </p>
            </div>
          ))}
          {resolved.length > 0 && (
            <>
              <hr className="x-hr" />
              <div className="x-mut x-sm" style={{ marginBottom: 6 }}>
                Recently resolved
              </div>
              {resolved.map((i) => (
                <div key={i.id} className="x-row-gap x-sm" style={{ marginBottom: 4 }}>
                  <span className="x-b x-gr">Resolved</span>
                  <button className="x-link" onClick={() => go(`incident/${i.id}`)}>
                    {i.title}
                  </button>
                  <span className="x-mut">{ago(i.opened_at)}</span>
                </div>
              ))}
            </>
          )}
        </div>
      </div>

      <Exclusions />
    </div>
  );
}

const RULE_LABEL = { "canary-route": "Canary", "mesh-local-rate-limit": "Rate-limited", "retried-attempt": "Retries" };

function Exclusions() {
  const { go } = useApp();
  const [x] = usePoll(api.exclusions, [], 6000);
  const rules = x?.rules || [];
  return (
    <div className="x-card">
      <div className="x-ch">
        <span>Indicator and exclusions per replayed recording</span>
        <span className="x-mut x-sm" title={x?.source}>
          rules from config · {rules.map((r) => r.condition).join(" · ")}
        </span>
      </div>
      {!x && <SkeletonCard lines={2} />}
      {x && !x.rows.length && (
        <div className="x-empty">
          <b>No recording with request rows replayed yet.</b>
          Replay one in Test the AI and its counts appear here: requests seen at the edge, what each rule removed, the user error rate, the burn ladder and the budget left.
        </div>
      )}
      {x && x.rows.length > 0 && (
        <div style={{ overflowX: "auto" }}>
          <table className="x-tbl">
            <thead>
              <tr>
                <th>Recording</th>
                <th>Service</th>
                <th className="r">Seen</th>
                {rules.map((r) => (
                  <th key={r.id} className="r" title={`${r.condition}: ${r.reason}`}>
                    {RULE_LABEL[r.id] || r.id} removed
                  </th>
                ))}
                <th className="r">Counted</th>
                <th className="r">User error rate</th>
                <th className="r" title="Error rate before the rules, for comparison">Before rules</th>
                <th className="r">Burn</th>
                <th>Tiers firing</th>
                <th className="r">Budget left</th>
              </tr>
            </thead>
            <tbody>
              {x.rows.map((r) => (
                <tr key={r.scenario}>
                  <td title={r.title} style={{ whiteSpace: "nowrap" }}>
                    <b className="x-mono">{r.scenario}</b> <span className="x-mut x-sm">{short(r.title, 26)}</span>
                  </td>
                  <td className="x-mono x-sm" style={{ whiteSpace: "nowrap" }}>{r.service}</td>
                  <td className="r">{num(r.seen)}</td>
                  {rules.map((k) => (
                    <td key={k.id} className={`r ${r.removed[k.id] ? "x-am" : "x-mut"}`}>
                      {num(r.removed[k.id] || 0)}
                    </td>
                  ))}
                  <td className="r">{num(r.requests)}</td>
                  <td className={`r ${r.user_error_rate >= 0.001 ? "x-rd" : "x-gr"}`}>{pct(r.user_error_rate, 2)}</td>
                  <td className="r x-mut">{pct(r.raw_error_rate, 2)}</td>
                  <td className={`r ${r.burn >= 1 ? "x-rd" : "x-gr"}`}>{fx(r.burn)}</td>
                  <td className="x-sm" style={{ whiteSpace: "nowrap" }}>
                    {r.firing_tiers.length ? (
                      r.firing_tiers.map((t) => {
                        const l = x.ladder.find((d) => d.tier === t);
                        return (
                          <span key={t} className="x-b x-rd q" style={{ marginRight: 4 }} title={l ? `${l.threshold}× over ${l.long} min and ${l.short} min` : ""}>
                            T{t}
                          </span>
                        );
                      })
                    ) : (
                      <span className="x-mut">none</span>
                    )}
                  </td>
                  <td className="r">{pct(r.budget_remaining, 1)}</td>
                </tr>
              ))}
              <tr>
                <td colSpan={3} className="x-mut x-sm">
                  Total removed by each rule
                </td>
                {rules.map((k) => (
                  <td key={k.id} className="r">
                    <b>{num(x.totals[k.id])}</b>
                  </td>
                ))}
                <td colSpan={6} />
              </tr>
            </tbody>
          </table>
        </div>
      )}
      <p className="x-mut x-sm" style={{ marginTop: 8 }}>
        The indicator is measured at the edge service (gateway-edge); every request row in these recordings reaches payments-api through it, so each row is the edge indicator for one recording. Burn tiers:{" "}
        {(x?.ladder || []).map((l) => `T${l.tier} ${l.threshold}× (${l.long >= 60 ? `${l.long / 60} h` : `${l.long} min`} + ${l.short} min)`).join(" · ")}.
        {x?.counters_only?.length > 0 && (
          <>
            {" "}
            {x.counters_only.join(", ")} carr{x.counters_only.length > 1 ? "y" : "ies"} counters only (no request rows), so no rule applies there; see{" "}
            <button className="x-link" onClick={() => go("test")}>
              Test the AI
            </button>
            .
          </>
        )}
      </p>
    </div>
  );
}

export function Feed({ items, empty, limit = 99 }) {
  const { go } = useApp();
  if (!items) return <SkeletonCard />;
  if (!items.length) return <p className="x-mut">{empty}</p>;
  const label = { ai: "AI agent", human: "Human", guardrail: "Guardrail", platform: "Platform" };
  return (
    <div className="x-feed">
      {items.slice(0, limit).map((a) => (
        <div key={a.id} className={a.kind}>
          <div className="x-mono x-mut" style={{ fontSize: 11 }}>
            {clock(a.at)} · <span className={{ ai: "x-ac", human: "x-gr", guardrail: "x-rd", platform: "x-pu" }[a.kind]}>{label[a.kind]}</span> ·{" "}
            {a.ref?.startsWith("INC") || a.ref?.startsWith("OPS") ? (
              <button className="x-link" style={{ fontSize: 11 }} onClick={() => go(`incident/${a.ref}`)}>
                {a.ref}
              </button>
            ) : (
              a.ref
            )}
          </div>
          <div style={{ overflowWrap: "anywhere" }}>{short(a.note, 150)}</div>
        </div>
      ))}
    </div>
  );
}

// ---------- incidents ----------
export function Incidents() {
  const { inbox, go } = useApp();
  const [q, setQ] = useState("");
  const [sev, setSev] = useState("all");
  const [st, setSt] = useState("open");
  const [sort, setSort] = useState("sev");
  const order = { "SEV-1": 0, "SEV-2": 1, UNATTRIBUTED: 2, "SEV-3": 3 };
  let list = inbox.filter(
    (i) =>
      (sev === "all" || i.severity === sev) &&
      (st === "all" || (st === "open" ? !i.resolved : st === "you" ? needsYou(i) : i.resolved)) &&
      `${i.id} ${i.title} ${i.service} ${i.headline}`.toLowerCase().includes(q.toLowerCase()),
  );
  list = [...list].sort((a, b) => (sort === "sev" ? (order[a.severity] ?? 9) - (order[b.severity] ?? 9) : b.opened_at.localeCompare(a.opened_at)));
  const count = (f) => inbox.filter(f).length;
  return (
    <div className="x-page">
      <div className="x-ph">
        <div>
          <h1>Incidents</h1>
          <p>Every incident here was opened by the detector from telemetry. Select one to open its investigation.</p>
        </div>
      </div>
      <div className="x-tabs">
        {[
          ["open", "Open", (i) => !i.resolved],
          ["you", "Waiting for you", needsYou],
          ["resolved", "Resolved", (i) => i.resolved],
          ["all", "All", () => true],
        ].map(([k, l, f]) => (
          <button key={k} className={`x-tab ${st === k ? "on" : ""}`} onClick={() => setSt(k)}>
            {l}
            <i>{count(f)}</i>
          </button>
        ))}
      </div>
      <div className="x-fl">
        <input className="x-in" placeholder="Search id, title, service" value={q} onChange={(e) => setQ(e.target.value)} style={{ minWidth: 240 }} />
        <select className="x-sel" value={sev} onChange={(e) => setSev(e.target.value)} aria-label="Severity">
          <option value="all">All severities</option>
          {["SEV-1", "SEV-2", "SEV-3"].map((s) => (
            <option key={s}>{s}</option>
          ))}
        </select>
        <select className="x-sel" value={sort} onChange={(e) => setSort(e.target.value)} aria-label="Sort">
          <option value="sev">Sort: severity</option>
          <option value="new">Sort: newest</option>
        </select>
      </div>
      <div className="x-card">
        {list.length === 0 ? (
          <div className="x-empty">
            <b>{inbox.length ? "No incidents match these filters." : "No incidents yet."}</b>
            {inbox.length ? "Clear the search or pick another tab." : "When the detector sees a burning budget, failing calls or slow requests, the incident appears here on its own."}
            {!inbox.length && (
              <div style={{ marginTop: 12 }}>
                <button className="x-btn pri" onClick={() => go("test")}>
                  <Icon n="flask" s={14} /> Feed the platform a test incident
                </button>
              </div>
            )}
          </div>
        ) : (
          <div className="x-tw">
            <table className="x-tbl">
              <thead>
                <tr>
                  {["ID", "Incident", "Severity", "Status", "Who is on it", "Detected", "Agent"].map((h) => (
                    <th key={h}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {list.map((i) => (
                  <tr key={i.id} className="cl" onClick={() => go(`incident/${i.id}`)}>
                    <td className="x-mono x-nw">{i.id}</td>
                    <td>
                      <b style={{ fontWeight: 500 }}>{i.title}</b>
                      <div className="x-mut x-sm">{short(i.headline, 90)}</div>
                    </td>
                    <td>
                      <Sev s={i.severity} live={!i.resolved} />
                    </td>
                    <td>
                      <Status s={i.status} />
                    </td>
                    <td className={needsYou(i) ? "x-am" : "x-mut"}>{i.handling}</td>
                    <td className="x-nw x-mut">{ago(i.opened_at)}</td>
                    <td className="x-nw x-mut">
                      {i.agent ? `${i.agent.steps} steps · ${i.agent.planner}` : "n/a"}
                      {i.agent?.status === "running" && (
                        <span className="x-think">
                          <i />
                          <i />
                          <i />
                        </span>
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

// ---------- live monitoring ----------
export function Monitoring() {
  const { watches, go } = useApp();
  const [range, setRange] = useState(60);
  const [live, setLive] = useState(true);
  const [feed] = usePoll(() => api.telemetry(range), [range, live], live ? 10000 : 0);
  const [svcs] = usePoll(api.services, [], 5000);
  const recent = watches.slice(-3).reverse();
  return (
    <div className="x-page">
      <div className="x-ph">
        <div>
          <h1>Live monitoring</h1>
          <p>
            payments-api at the edge · {live ? "streaming" : "paused"} · <span title={feed?.source}>replayed telemetry, not live production</span>
          </p>
        </div>
        <div className="x-row-gap">
          <div className="x-seg">
            {[
              [15, "15m"],
              [60, "1h"],
              [240, "4h"],
            ].map(([n, l]) => (
              <button key={n} className={range === n ? "on" : ""} onClick={() => setRange(n)}>
                {l}
              </button>
            ))}
          </div>
          <button className="x-btn" onClick={() => setLive(!live)}>
            {live ? "Pause" : "Resume"}
          </button>
        </div>
      </div>
      <div className="x-grid x-g2">
        {[
          ["Error rate", (p) => p.error_rate * 100, (p) => pct(p.error_rate, 3), "var(--rd)", feed && (1 - feed.objective) * 100],
          ["Requests per minute", (p) => p.requests, (p) => `${num(p.requests)} req/min`, "var(--ac)"],
          ["p95 latency", (p) => p.p95_ms, (p) => ms(p.p95_ms), "var(--cy)", 300],
          ["Burn rate (per minute)", (p) => (feed ? p.error_rate / (1 - feed.objective) : 0), (p) => fx(feed ? p.error_rate / (1 - feed.objective) : 0, 2), "var(--am)", 1],
        ].map(([t, v, f, c, thr]) => (
          <div className="x-card" key={t}>
            <div className="x-ch">
              <span>{t}</span>
              <span className="x-mono x-mut">{feed ? f(feed.points.at(-1)) : ""}</span>
            </div>
            {feed ? <LineChart points={feed.points} value={v} format={f} color={c} threshold={thr} /> : <SkeletonCard />}
          </div>
        ))}
      </div>

      <div className="x-card" style={{ marginBottom: 14 }}>
        <div className="x-ch">
          <span>Replays the detector is watching</span>
          <button className="x-btn sm" onClick={() => go("test")}>
            Start one
          </button>
        </div>
        {recent.length === 0 && <p className="x-mut">No replay yet. Start one from Test the AI; each minute appears here as the detector reads it.</p>}
        {recent.map((w) => (
          <div key={w.id} style={{ marginBottom: 14 }}>
            <div className="x-row-gap">
              <b>{w.title}</b>
              <span className={`x-b ${w.status === "watching" ? "x-ac pulse" : w.incident ? "x-rd" : "x-gr"}`}>{w.status}</span>
              {w.incident && (
                <button className="x-link" onClick={() => go(`incident/${w.incident}`)}>
                  {w.incident} →
                </button>
              )}
              <span className="x-mut x-sm">{w.reason}</span>
            </div>
            {w.seen.length > 0 && (
              <LineChart
                height={80}
                points={w.seen}
                value={(t) => t.burn}
                format={(t) => `burn ${fx(t.burn)} · users ${pct(t.user_error_rate)} · mesh ${pct(t.raw_error_rate)}`}
                label={(t) => `minute ${t.minute}`}
                color="var(--am)"
                threshold={1}
              />
            )}
          </div>
        ))}
      </div>

      <div className="x-card">
        <h2>Services</h2>
        <div className="x-tw">
          <table className="x-tbl">
            <thead>
              <tr>
                <th>Service</th>
                <th>Owner</th>
                <th>Path</th>
                <th>State</th>
                <th>Incident</th>
              </tr>
            </thead>
            <tbody>
              {(svcs || []).map((s) => (
                <tr key={s.id}>
                  <td className="x-mono">{s.id}</td>
                  <td className="x-mut">{s.owner}</td>
                  <td className="x-mut">{s.edge_path ? "payment path" : "internal"}</td>
                  <td>
                    <span className={`x-b ${s.state === "healthy" ? "x-gr" : s.state === "degraded" ? "x-am" : "x-rd"}`}>{human(s.state)}</span>
                  </td>
                  <td>
                    {s.incident ? (
                      <button className="x-link" onClick={() => go(`incident/${s.incident}`)}>
                        {s.incident}
                      </button>
                    ) : (
                      <span className="x-mut">none</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
