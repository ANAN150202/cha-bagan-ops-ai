import { useState } from "react";
import App from "./App.jsx";
import Console from "./Console.jsx";

// Two ways in: the operator console (what an on-call engineer uses) and the scenario lab (the step-by-step
// walk through the eight baseline recordings, for explaining how each decision is made).
export default function Shell() {
  const [mode, setMode] = useState(() => (window.location.hash === "#lab" ? "lab" : "console"));
  const pick = (m) => {
    window.location.hash = m === "lab" ? "lab" : "";
    setMode(m);
  };
  return (
    <>
      <div className="shell-bar">
        <div>
          <b className="shell-name">CHA-BAGAN OPS AI</b>
          <span className="shell-sub">AI incident commander for the service mesh</span>
        </div>
        <div className="shell-switch">
          <button className={mode === "console" ? "on" : ""} onClick={() => pick("console")}>Operator console</button>
          <button className={mode === "lab" ? "on" : ""} onClick={() => pick("lab")}>Scenario lab</button>
        </div>
      </div>
      {mode === "console" ? <Console /> : <App />}
    </>
  );
}
