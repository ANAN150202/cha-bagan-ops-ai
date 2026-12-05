import { useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { Trail } from "./Investigation.jsx";
import { Icon, SkeletonCard, ago, useApp, usePoll } from "./ui.jsx";

// Test the AI: feed the platform an incident and watch it detect, investigate and (with an answer
// key) get graded. New incidents are not among the published scenarios: samples X1-X3, uploads,
// and incidents generated on the spot that nobody prepared.

const SOURCE = { sample: ["x-cy", "new sample"], upload: ["x-pu", "uploaded"], generated: ["x-am", "generated"] };

export default function TestLab() {
  const { replay, planner, setPlanner, watches, go, toast } = useApp();
  const [custom, , setCustom] = usePoll(api.customList, [], 6000);
  const [catalog, setCatalog] = useState([]);
  const [busy, setBusy] = useState(false);
  const [upload, setUpload] = useState(null);
  const [over, setOver] = useState(false);
  const [fault, setFault] = useState(null);
  const file = useRef(null);

  useEffect(() => {
    api.catalog().then(setCatalog).catch(() => {});
  }, []);
  useEffect(() => {
    if (!fault || fault.status !== "running") return;
    const t = setInterval(() => api.agentGet(fault.run_id).then(setFault).catch(() => {}), 800);
    return () => clearInterval(t);
  }, [fault?.run_id, fault?.status]); // eslint-disable-line react-hooks/exhaustive-deps

  const refresh = () => api.customList().then(setCustom).catch(() => {});

  const send = (f) => {
    if (!f) return;
    if (f.size > 15 * 1024 * 1024) {
      setUpload({ c: "rd", text: `${f.name} is ${(f.size / 1e6).toFixed(1)} MB; the limit is 15 MB.` });
      return;
    }
    setBusy(true);
    setUpload(null);
    f.text()
      .then((text) => api.upload(text))
      .then((m) => {
        setUpload({ c: m.warnings?.length ? "am" : "gr", text: `Accepted as ${m.id}: ${m.title}.`, m });
        toast(`Uploaded ${m.id}: checked and ready to replay`, "gr");
        refresh();
      })
      .catch((e) => setUpload({ c: "rd", text: `Refused: ${e.message}${e.detail ? ` ${e.detail}` : ""}` }))
      .finally(() => setBusy(false));
  };

  const generate = () => {
    setBusy(true);
    api
      .generate()
      .then((m) => {
        toast(`Generated ${m.id}: ${m.title}`, "am");
        refresh();
        return replay(m.id, m.title);
      })
      .catch((e) => toast(e.message, "rd"))
      .finally(() => setBusy(false));
  };

  const published = catalog.filter((c) => !c.custom && c.kind !== "agentic");
  return (
    <div className="x-page">
      <div className="x-ph">
        <div>
          <h1>Test the AI</h1>
          <p>Feed the platform an incident. The detector has to find it on its own, the agent has to explain it, and when the file has an answer key the answer is graded.</p>
        </div>
        <label className="x-field" style={{ minWidth: 220 }}>
          Agent for these runs
          <select className="x-sel" value={planner} onChange={(e) => setPlanner(e.target.value)}>
            <option value="">Default (from server)</option>
            <option value="llm">Language model</option>
            <option value="rules">Rules only</option>
          </select>
        </label>
      </div>

      <div className="x-grid x-g3">
        <div className="x-card hov" style={{ display: "grid", gap: 10, alignContent: "start" }}>
          <h2 style={{ marginBottom: 0 }}>
            <span>
              <Icon n="dice" /> Generate a new incident
            </span>
          </h2>
          <p className="x-mut">A random service, failure, cause, size and a decoy change, built now. Nobody prepared this one; its answer key stays hidden from the agent.</p>
          <button className="x-btn pri" onClick={generate} disabled={busy}>
            <Icon n="zap" s={14} /> Generate and replay
          </button>
        </div>
        <div
          className={`x-card x-drop ${over ? "over" : ""}`}
          onClick={() => file.current?.click()}
          onDragOver={(e) => (e.preventDefault(), setOver(true))}
          onDragLeave={() => setOver(false)}
          onDrop={(e) => {
            e.preventDefault();
            setOver(false);
            send(e.dataTransfer.files?.[0]);
          }}
          role="button"
          tabIndex={0}
        >
          <Icon n="upload" s={22} />
          <h2 style={{ justifyContent: "center", margin: "8px 0 4px" }}>Upload an incident file</h2>
          <p className="x-mut">Drop a JSON recording in the organizers' scenario format, or click to choose one. It is checked before use: format, size, unknown services, prompt injection.</p>
          <input ref={file} type="file" accept=".json,application/json" hidden onChange={(e) => (send(e.target.files?.[0]), (e.target.value = ""))} />
          {busy && <p className="x-ac" style={{ marginTop: 8 }}>Working…</p>}
        </div>
        <div className="x-card hov" style={{ display: "grid", gap: 10, alignContent: "start" }}>
          <h2 style={{ marginBottom: 0 }}>
            <span>
              <Icon n="file" /> Write your own
            </span>
          </h2>
          <p className="x-mut">Start from a sample: download it, change the services, the failure or the config change, and upload it. Add an "expected" block to have the answer graded.</p>
          <a className="x-btn" href="/api/custom/incidents/X1/file" download="incident-template.json">
            Download a template (X1)
          </a>
        </div>
      </div>

      {upload && (
        <div className={`x-msg ${upload.c}`} style={{ marginTop: 0, marginBottom: 14 }}>
          {upload.text}
          {upload.m?.warnings?.map((w) => (
            <div key={w.record_id}>
              ⚠ {w.record_id} ({w.where}): {w.note}
            </div>
          ))}
          {upload.m && (
            <div style={{ marginTop: 8 }}>
              <button className="x-btn pri sm" onClick={() => replay(upload.m.id, upload.m.title)}>
                <Icon n="play" s={12} /> Replay {upload.m.id} now
              </button>
            </div>
          )}
        </div>
      )}

      <h2 style={{ fontSize: 15, margin: "6px 0 10px" }}>New incidents (not among the published scenarios)</h2>
      {!custom && <SkeletonCard />}
      <div className="x-grid x-g3">
        {(custom || []).map((m) => (
          <CustomCard key={m.id} m={m} watch={[...watches].reverse().find((w) => w.scenario === m.id)} />
        ))}
      </div>

      <div className="x-card" style={{ marginBottom: 14 }}>
        <h2>Published recordings</h2>
        <p className="x-mut" style={{ marginBottom: 10 }}>
          The organizers' scenarios. A–H are short baseline recordings; I–Q carry 72 hours of counters, traces, logs and changes from several sources.
        </p>
        <div className="x-chips">
          {published.map((c) => (
            <button key={c.id} className="x-chip" title={c.title} onClick={() => replay(c.id, c.title)}>
              <b>{c.id}</b> · {c.title}
            </button>
          ))}
        </div>
        <hr className="x-hr" />
        <div className="x-row-gap">
          <button className="x-btn" onClick={() => api.agentRun("R", "fault").then(setFault).catch((e) => toast(e.message, "rd"))}>
            <Icon n="bot" s={14} /> Run the agent on a faulty model (R)
          </button>
          <span className="x-mut x-sm">Replays broken model replies: each is rejected by a named guardrail layer, and the budget guardrail stops the run.</span>
        </div>
        {fault && (
          <div style={{ marginTop: 12 }}>
            <Trail run={fault} />
          </div>
        )}
      </div>
      {watches.length > 0 && (
        <p className="x-mut x-sm">
          Detected incidents open in{" "}
          <button className="x-link" onClick={() => go("incidents")}>
            Incidents
          </button>{" "}
          as soon as a threshold is crossed.
        </p>
      )}
    </div>
  );
}

function CustomCard({ m, watch }) {
  const { replay, go } = useApp();
  const live = watch && (watch.status === "watching" || watch.status === "detected" || watch.incident);
  const [grade] = usePoll(() => (live ? api.grade(m.id) : Promise.resolve(null)), [m.id, watch?.id, watch?.status], live ? 2500 : 0);
  const [c, l] = SOURCE[m.source] || ["x-g0", m.source];
  const agent = grade?.agent;
  return (
    <div className="x-card hov" style={{ display: "grid", gap: 8, alignContent: "start" }}>
      <div className="x-row-gap" style={{ justifyContent: "space-between" }}>
        <b>
          <span className="x-mono">{m.id}</span> · {m.title}
        </b>
      </div>
      <div className="x-row-gap">
        <span className={`x-b ${c}`}>{l}</span>
        {m.has_answer_key ? <span className="x-b x-gr q">answer key (hidden from the agent)</span> : <span className="x-b q x-g0">no answer key</span>}
        <span className="x-mut x-sm">{ago(m.created_at)}</span>
      </div>
      <div className="x-row-gap">
        <button className="x-btn pri sm" onClick={() => replay(m.id, m.title)}>
          <Icon n="play" s={12} /> Replay
        </button>
        <a className="x-btn sm" href={`/api/custom/incidents/${m.id}/file`} download={`incident-${m.id}.json`}>
          Download
        </a>
        {watch?.incident && (
          <button className="x-btn sm" onClick={() => go(`incident/${watch.incident}`)}>
            Open {watch.incident} →
          </button>
        )}
      </div>
      {watch && (
        <div className="x-sm">
          <span className={watch.incident ? "x-rd" : watch.status === "quiet" ? "x-gr" : "x-ac"}>
            {watch.status === "watching" ? "Detector watching…" : watch.incident ? `Detected: ${watch.reason}` : watch.reason}
          </span>
        </div>
      )}
      {agent && (
        <div className={`x-msg ${agent.passed ? "gr" : "rd"}`} style={{ marginTop: 2 }}>
          <b>{agent.passed ? "✓ Agent passed" : "✕ Agent missed"}</b> <span className="x-mut">({agent.planner})</span>
          {agent.checks.map((k) => (
            <div key={k.check} className="x-sm" style={{ color: "var(--tx)" }}>
              <span className={k.ok ? "x-gr" : "x-rd"}>{k.ok ? "✓" : "✕"}</span> {k.check} <span className="x-mut">· {k.detail}</span>
            </div>
          ))}
        </div>
      )}
      {grade && !agent && grade.graded && live && <p className={`x-sm ${grade.running ? "x-ac" : "x-mut"}`}>{grade.reason || "Waiting for the agent to finish…"}</p>}
    </div>
  );
}
