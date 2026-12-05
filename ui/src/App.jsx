import { useEffect, useState } from "react";
import { api } from "./api.js";
import Incident from "./Incident.jsx";
import Run from "./Run.jsx";
import Summary from "./Summary.jsx";
import Term from "./Term.jsx";

const OBJECTIVES = [
  { value: "", label: "From config (99.9%)" },
  { value: "0.9999", label: "99.99%" },
  { value: "0.999", label: "99.9%" },
  { value: "0.995", label: "99.5%" },
  { value: "0.99", label: "99%" },
];

const RULE_NAMES = {
  "canary-route": "Canary route",
  "mesh-local-rate-limit": "Mesh rate limit (429)",
  "retried-attempt": "Retried attempt",
};

// The situation each practice emergency sets up (not what the tool decides).
const SITUATION = {
  A: "a connection limit was lowered",
  B: "a new canary version is live",
  C: "the gateway limits traffic",
  D: "the mesh retries failed calls",
  E: "one of six pods is crash-looping",
  F: "a person changed it 22 min ago",
  G: "a GitOps controller owns the setting",
  H: "an earlier fix already failed",
};

const pct = (x, digits = 2) => `${(x * 100).toFixed(digits)}%`;
const burn = (x) => (x === null || x === undefined ? "n/a" : `${x.toFixed(1)}×`);
const num = (x) => x.toLocaleString("en-US");
const minutes = (m) => (m >= 1440 ? `${m / 1440}d` : m >= 60 ? `${m / 60}h` : `${m}m`);

export default function App() {
  const [reading, setReading] = useState("corrected");
  const [objective, setObjective] = useState("");
  const [list, setList] = useState([]);
  const [selected, setSelected] = useState("A");
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(false);
  const [view, setView] = useState("indicator");

  useEffect(() => {
    api.scenarios(reading, objective).then(setList).catch(setError);
  }, [reading, objective]);

  useEffect(() => {
    setLoading(true);
    setError(null);
    api
      .indicator(selected, reading, objective)
      .then(setData)
      .catch(setError)
      .finally(() => setLoading(false));
  }, [selected, reading, objective]);

  return (
    <div className="app">
      <header className="topbar">
        <div>
          <h1>CHA-BAGAN OPS AI</h1>
          <p className="sub">Incident commander · observe, attribute, decide</p>
        </div>
        <div className="controls">
          <label>
            Objective
            <select value={objective} onChange={(e) => setObjective(e.target.value)}>
              {OBJECTIVES.map((o) => (
                <option key={o.label} value={o.value}>{o.label}</option>
              ))}
            </select>
          </label>
          <label>
            Fixture reading
            <select value={reading} onChange={(e) => setReading(e.target.value)}>
              <option value="corrected">Corrected (Section 17)</option>
              <option value="part1">Part I (original)</option>
            </select>
          </label>
        </div>
      </header>

      <div className="layout">
        <nav className="sidebar">
          <h2>Practice emergencies</h2>
          <p className="side-help">Pick one. The whole page shows how the tool handles it.</p>
          {list.map((s) => (
            <button
              key={s.id}
              className={`scenario ${s.id === selected ? "active" : ""}`}
              onClick={() => setSelected(s.id)}
            >
              <span className="sid">{s.id}</span>
              <span className="stitle">
                {s.title}
                {SITUATION[s.id] && <span className="ssit">{SITUATION[s.id]}</span>}
              </span>
              <span className={`pill ${s.page ? "page" : "ok"}`}>{s.page ? "PAGE" : "OK"}</span>
              <span className="srate">{pct(s.user_error_rate)} · {burn(s.burn)}</span>
            </button>
          ))}
        </nav>

        <main className="content">
          {error && (
            <div className="card error">
              <strong>{error.message}</strong>
              {error.detail && <p>{error.detail}</p>}
            </div>
          )}
          <Summary scenarioId={selected} reading={reading} view={view} onGo={setView} />
          <div className="tabs">
            <button className={view === "indicator" ? "on" : ""} onClick={() => setView("indicator")}>
              1 · Is it burning? <span className="muted">(R1)</span>
            </button>
            <button className={view === "incident" ? "on" : ""} onClick={() => setView("incident")}>
              2 · How bad, what broke, is it safe to fix? <span className="muted">(R2, R3, R4)</span>
            </button>
            <button className={view === "run" ? "on" : ""} onClick={() => setView("run")}>
              3 · Fix it and prove it <span className="muted">(R5, R6)</span>
            </button>
          </div>
          {view === "indicator" && data && <Indicator data={data} loading={loading} />}
          {view === "incident" && <Incident scenarioId={selected} reading={reading} objective={objective} />}
          {view === "run" && <Run scenarioId={selected} reading={reading} />}
        </main>
      </div>
    </div>
  );
}

function Indicator({ data, loading }) {
  const req = data.requests;
  const removedTotal = req.exclusions.reduce((n, e) => n + e.removed, 0);
  const rawTotal = req.total + removedTotal;
  const firing = data.burn.firing_tiers;

  return (
    <div className={loading ? "dim" : ""}>
      <div className="title-row">
        <h2>
          Scenario {data.scenario.id} · {data.scenario.title}
        </h2>
        <span className="muted">
          {data.service} · objective {pct(data.objective, data.objective >= 0.999 ? 2 : 1)} over{" "}
          {data.window_days} days · {data.scenario.reading} reading
        </span>
      </div>

      <section className={`card verdict ${data.page ? "page" : "ok"}`}>
        <div className="verdict-label">
          <Term k="page">{data.page ? "PAGE" : "NO PAGE"}</Term>
        </div>
        <div>
          <div className="verdict-main">
            {data.page
              ? `Users are affected: tier ${firing.join(", ")} firing`
              : "Users are not meaningfully affected"}
          </div>
          <div className="verdict-sub">
            {data.page
              ? "Both the long and the short window are above the tier's threshold."
              : "No tier has both its long and short window above its threshold."}
          </div>
        </div>
      </section>

      <section className="kpis">
        <Kpi label={<Term k="raw">Raw error rate</Term>} value={pct(req.raw_error_rate)} note={`${num(rawTotal)} requests at the edge`} />
        <Kpi
          label={<Term k="uservisible">User-visible error rate</Term>}
          value={pct(req.user_error_rate)}
          note={`${num(req.errors)} of ${num(req.total)} after exclusions`}
          strong
        />
        <Kpi label={<Term k="burn">Burn rate</Term>} value={burn(data.burn.single_window)} note="error rate ÷ allowed error rate" strong />
        <div className="kpi">
          <div className="kpi-label">
            <Term k="budget">Error budget used</Term>
          </div>
          <div className="kpi-value">{pct(data.burn.budget_consumed)}</div>
          <div className="bar">
            <div className="bar-fill" style={{ width: `${Math.min(100, data.burn.budget_consumed * 100)}%` }} />
          </div>
          <div className="kpi-note">{pct(data.burn.budget_remaining)} of the 30-day budget left</div>
        </div>
      </section>

      <section className="card">
        <h3>What we excluded, and why</h3>
        <table>
          <thead>
            <tr>
              <th>Rule</th>
              <th className="r">Removed</th>
              <th className="r">Error rate without this rule</th>
              <th>Reason</th>
            </tr>
          </thead>
          <tbody>
            {req.exclusions.map((e) => (
              <tr key={e.rule} className={e.removed ? "" : "faint"}>
                <td>{RULE_NAMES[e.rule] || e.rule}</td>
                <td className="r mono">{num(e.removed)}</td>
                <td className="r mono">{pct(e.error_rate_without_rule)}</td>
                <td className="muted">{e.explanation.replace(/^removed [\d,]+ requests: /, "")}</td>
              </tr>
            ))}
            <tr className="total">
              <td>Counted for the indicator</td>
              <td className="r mono">{num(req.total)}</td>
              <td className="r mono">{pct(req.user_error_rate)}</td>
              <td className="muted">{num(rawTotal)} at the edge − {num(removedTotal)} excluded</td>
            </tr>
          </tbody>
        </table>
      </section>

      <section className="card">
        <h3>Burn-rate ladder</h3>
        <table>
          <thead>
            <tr>
              <th>Tier</th>
              <th>Long / short window</th>
              <th className="r">Threshold</th>
              <th className="r">Long burn</th>
              <th className="r">Short burn</th>
              <th className="r">Status</th>
            </tr>
          </thead>
          <tbody>
            {data.burn.tiers.map((t) => (
              <tr key={t.tier}>
                <td>Tier {t.tier}</td>
                <td>
                  {minutes(t.long_window_minutes)} / {minutes(t.short_window_minutes)}
                </td>
                <td className="r mono">{t.threshold}×</td>
                <td className={`r mono ${t.long_burn >= t.threshold ? "hot" : ""}`}>{burn(t.long_burn)}</td>
                <td className={`r mono ${t.short_burn >= t.threshold ? "hot" : ""}`}>{burn(t.short_burn)}</td>
                <td className="r">
                  <span className={`pill ${t.firing ? "page" : "ok"}`}>{t.firing ? "FIRING" : "quiet"}</span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <ul className="notes">
          {data.burn.notes.map((n) => (
            <li key={n}>{n}</li>
          ))}
        </ul>
      </section>

      <section className="card">
        <h3>Cross-check: request rows vs metric counters</h3>
        <table>
          <thead>
            <tr>
              <th>Source</th>
              <th className="r">Counted</th>
              <th className="r">Errors</th>
              <th className="r">User-visible error rate</th>
            </tr>
          </thead>
          <tbody>
            {[data.requests, data.metrics].map((s) => (
              <tr key={s.source}>
                <td>{s.source === "requests" ? "Request rows" : "Metric counters"}</td>
                <td className="r mono">{num(s.total)}</td>
                <td className="r mono">{num(s.errors)}</td>
                <td className="r mono">{pct(s.user_error_rate)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className={data.metrics.agrees ? "agree" : "disagree"}>
          {data.metrics.agrees
            ? "Both independent paths give the same answer."
            : "The two paths disagree. Check the metric series before trusting the indicator."}
        </p>
      </section>

      {data.scenario.errata?.length > 0 && (
        <section className="card">
          <h3>Fixture notes</h3>
          <ul className="notes">
            {[].concat(data.scenario.errata).map((n) => (
              <li key={n}>{n}</li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

function Kpi({ label, value, note, strong }) {
  return (
    <div className={`kpi ${strong ? "strong" : ""}`}>
      <div className="kpi-label">{label}</div>
      <div className="kpi-value">{value}</div>
      <div className="kpi-note">{note}</div>
    </div>
  );
}
