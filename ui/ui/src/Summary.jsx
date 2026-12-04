import { useEffect, useState } from "react";
import { api } from "./api.js";
import Term from "./Term.jsx";

const SEV_CLS = { "SEV-1": "page", "SEV-2": "hold", "SEV-3": "ok", UNATTRIBUTED: "hold" };
const SEV_TERM = { "SEV-1": "sev1", "SEV-2": "sev2", "SEV-3": "sev3", UNATTRIBUTED: "unattributed" };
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
        <span className={`sev ${cls}`}>
          <Term k={SEV_TERM[s.severity]}>{s.severity}</Term>
        </span>
        <p className="summary-happening">{s.happening}</p>
        {s.run && <span className="pill mode">{s.run.id}: {s.run.status.replace("_", " ").toLowerCase()}</span>}
      </div>
      <div className="summary-grid">
        <div>
          <div className="summary-label">
            Why{" "}
            {s.why_source === "ai" ? (
              <span className="ai-tag" title={s.ai?.model}>AI</span>
            ) : (
              s.ai && s.ai.status !== "rules" && <span className="ai-tag off">rules (AI {s.ai.status})</span>
            )}
          </div>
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
