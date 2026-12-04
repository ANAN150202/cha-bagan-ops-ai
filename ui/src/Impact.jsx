import { useState } from "react";
import { api } from "./api.js";
import Term from "./Term.jsx";

const SEV = {
  "SEV-1": { cls: "page", note: "pages a human now" },
  "SEV-2": { cls: "hold", note: "confined to a subset, no page" },
  "SEV-3": { cls: "ok", note: "no user-visible impact" },
  UNATTRIBUTED: { cls: "hold", note: "cause unclear, review requested" },
};

const SEV_TERM = { "SEV-1": "sev1", "SEV-2": "sev2", "SEV-3": "sev3", UNATTRIBUTED: "unattributed" };
const pct = (x, d = 2) => `${(x * 100).toFixed(d)}%`;
const num = (x) => Math.round(x).toLocaleString("en-US");
const times = (x) => (x === null || x === undefined ? "–" : `${x.toFixed(2)}×`);

export default function Impact({ scenarioId, reading, level, reason, b }) {
  const [opened, setOpened] = useState(null);
  const s = SEV[level] || SEV.UNATTRIBUTED;
  const open = (id) => api.record(scenarioId, id, reading).then(setOpened).catch(() => setOpened(null));

  return (
    <section className={`card impact ${s.cls}`}>
      <div className="impact-head">
        <span className={`sev ${s.cls}`}>
          <Term k={SEV_TERM[level]}>{level}</Term>
        </span>
        <div>
          <h3>How bad is it, and who is hit?</h3>
          <div className="muted">
            {s.note} · <Term k="scope">scope</Term>: <b>{b.scope}</b>
            {b.pod && <> · pod <b className="mono">{b.pod}</b></>}
            {b.subset && <> · subset <b><Term k={b.subset === "canary" ? "canary" : ""}>{b.subset}</Term></b></>}
          </div>
        </div>
      </div>
      <p className="reason">{reason}</p>

      <div className="split">
        <div className="kpi strong">
          <div className="kpi-label">
            <Term k="uservisible">User-visible error rate</Term>
          </div>
          <div className="kpi-value">{pct(b.user_visible_error_rate)}</div>
          <div className="kpi-note">
            {num(b.user_visible_errors)} of {num(b.user_visible_requests)} user requests · charged to the budget
          </div>
        </div>
        <div className="kpi">
          <div className="kpi-label">
            <Term k="internal">Internal error rate</Term>
          </div>
          <div className="kpi-value">{pct(b.internal_error_rate)}</div>
          <div className="kpi-note">{b.internal_basis}</div>
        </div>
        <div className="kpi">
          <div className="kpi-label">
            <Term k="amplification">Retry amplification</Term>
          </div>
          <div className="kpi-value">{times(b.retry_amplification)}</div>
          <div className="kpi-note">
            {b.load_amplification ? `load ${times(b.load_amplification)}` : ""}
            {b.counter_refs.length > 0 ? " · from the counters below" : " · from the request rows"}
          </div>
        </div>
      </div>

      {b.counter_refs.length > 0 && (
        <>
          <h4>Counters it was derived from (click to open)</h4>
          <div className="chips">
            {b.counter_refs.map((id) => (
              <button key={id} className={`chip metric ${opened?.record?.id === id ? "on" : ""}`} onClick={() => open(id)}>
                <span className="chip-kind">metric</span> {id}
              </button>
            ))}
          </div>
          <table className="counters">
            <tbody>
              {Object.entries(b.counters).map(([k, v]) => (
                <tr key={k}>
                  <td className="mono">{k}</td>
                  <td className="r mono">{num(v)}</td>
                </tr>
              ))}
            </tbody>
          </table>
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
        </>
      )}

      <h4>Affected services</h4>
      {b.services.length === 0 ? (
        <p className="muted">None measured.</p>
      ) : (
        <ul className="svc">
          {b.services.map((svc) => (
            <li key={svc}>
              <b>{svc}</b> <span className="muted">{b.roles[svc]}</span>
            </li>
          ))}
        </ul>
      )}
      {b.not_affected.length > 0 && (
        <details>
          <summary>Left out of the blast radius ({b.not_affected.length})</summary>
          <ul className="notes">
            {b.not_affected.map((x) => (
              <li key={x}>{x}</li>
            ))}
          </ul>
        </details>
      )}

      {b.route_impact.some((r) => r.raw_errors > 0) && (
        <>
          <h4>Affected routes</h4>
          <table>
            <thead>
              <tr>
                <th>Route</th>
                <th className="r">User-visible requests</th>
                <th className="r">Errors</th>
                <th className="r">Error rate</th>
                <th className="r">Failed rows before exclusions</th>
              </tr>
            </thead>
            <tbody>
              {b.route_impact
                .filter((r) => r.raw_errors > 0)
                .map((r) => (
                  <tr key={r.route}>
                    <td className="mono">{r.route}</td>
                    <td className="r mono">{num(r.requests)}</td>
                    <td className="r mono">{num(r.errors)}</td>
                    <td className="r mono">{pct(r.error_rate)}</td>
                    <td className="r mono muted">{num(r.raw_errors)}</td>
                  </tr>
                ))}
            </tbody>
          </table>
        </>
      )}

      {b.notes.length > 0 && (
        <ul className="notes">
          {b.notes.map((n) => (
            <li key={n}>{n}</li>
          ))}
        </ul>
      )}
    </section>
  );
}
