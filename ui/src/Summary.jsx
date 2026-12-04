import { useEffect, useState } from "react";
import { api } from "./api.js";

const SEV_CLS = { "SEV-1": "page", "SEV-2": "hold", "SEV-3": "ok", UNATTRIBUTED: "hold" };
const STEP_NAME = { indicator: "1 · Is it burning?", incident: "2 · How bad, what broke", run: "3 · Fix it and prove it" };

export default function Summary({ scenarioId, reading, view, onGo }) {
  const [s, setS] = useState(null);

  useEffect(() => {
    api.summary(scenarioId, reading).then(setS).catch(() => setS(null));
  }, [scenarioId, reading, view]);

  if (!s) return null;
  const cls = SEV_CLS[s.severity] || "hold";

  return (
    <section className={`card summary ${cls}`}>
      <div className="summary-top">
        <span className={`sev ${cls}`}>{s.severity}</span>
        <p className="summary-happening">{s.happening}</p>
        {s.run && <span className="pill mode">{s.run.id}: {s.run.status.replace("_", " ").toLowerCase()}</span>}
      </div>
      <div className="summary-grid">
        <div>
          <div className="summary-label">Why</div>
          <p>{s.why}</p>
        </div>
        <div>
          <div className="summary-label">We recommend</div>
          <p>{s.recommend}</p>
        </div>
        <div className="summary-todo">
          <div className="summary-label">What you need to do</div>
          <p>
            <b>{s.todo}</b>
          </p>
          {view !== s.step && (
            <button className="btn active" onClick={() => onGo(s.step)}>
              Go to {STEP_NAME[s.step]} →
            </button>
          )}
        </div>
      </div>
    </section>
  );
}
