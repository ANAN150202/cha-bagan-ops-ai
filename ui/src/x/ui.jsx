import { createContext, useContext, useEffect, useRef, useState } from "react";
import { api } from "../api.js";

// Shared building blocks for the operator console: icons, badges, charts with hover tooltips,
// polling, toasts, confirm dialogs and evidence chips that preview the record on hover.

const PATHS = {
  grid: "M3 3h7v7H3zM14 3h7v7h-7zM14 14h7v7h-7zM3 14h7v7H3z",
  alert: "M12 9v4M12 17h.01M10.3 3.9L1.8 18a2 2 0 001.7 3h17a2 2 0 001.7-3L13.7 3.9a2 2 0 00-3.4 0z",
  search: "M11 19a8 8 0 100-16 8 8 0 000 16zM21 21l-4.3-4.3",
  shield: "M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z",
  act: "M22 12h-4l-3 9L9 3l-3 9H2",
  clock: "M12 22a10 10 0 100-20 10 10 0 000 20zM12 6v6l4 2",
  chart: "M3 3v18h18M7 14l4-4 4 4 5-6",
  server: "M2 3h20v7H2zM2 14h20v7H2zM6 6.5h.01M6 17.5h.01",
  cog: "M12 15a3 3 0 100-6 3 3 0 000 6zM12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M4.9 19.1L7 17M17 7l2.1-2.1",
  flask: "M9 3h6M10 3v6L4 19a2 2 0 002 3h12a2 2 0 002-3l-6-10V3M7 15h10",
  lab: "M4 19.5A2.5 2.5 0 016.5 17H20M4 4.5A2.5 2.5 0 016.5 2H20v20H6.5A2.5 2.5 0 014 19.5z",
  sun: "M12 17a5 5 0 100-10 5 5 0 000 10zM12 1v2M12 21v2M4.2 4.2l1.4 1.4M18.4 18.4l1.4 1.4M1 12h2M21 12h2M4.2 19.8l1.4-1.4M18.4 5.6l1.4-1.4",
  moon: "M21 12.8A9 9 0 1111.2 3 7 7 0 0021 12.8z",
  bell: "M18 8a6 6 0 10-12 0c0 7-3 9-3 9h18s-3-2-3-9M13.7 21a2 2 0 01-3.4 0",
  menu: "M3 6h18M3 12h18M3 18h18",
  side: "M3 4h18v16H3zM9 4v16",
  bot: "M12 8V4M8 4h8M5 8h14v11H5zM9 13h.01M15 13h.01M9 17h6",
  user: "M20 21v-2a4 4 0 00-4-4H8a4 4 0 00-4 4v2M12 11a4 4 0 100-8 4 4 0 000 8z",
  upload: "M21 15v4a2 2 0 01-2 2H5a2 2 0 01-2-2v-4M17 8l-5-5-5 5M12 3v12",
  dice: "M4 4h16v16H4zM8.5 8.5h.01M15.5 15.5h.01M15.5 8.5h.01M8.5 15.5h.01M12 12h.01",
  play: "M6 4l14 8-14 8z",
  power: "M18.4 6.6a9 9 0 11-12.8 0M12 2v10",
  check: "M20 6L9 17l-5-5",
  x: "M18 6L6 18M6 6l12 12",
  book: "M2 3h6a4 4 0 014 4v14a3 3 0 00-3-3H2zM22 3h-6a4 4 0 00-4 4v14a3 3 0 013-3h7z",
  file: "M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8zM14 2v6h6",
  zap: "M13 2L3 14h9l-1 8 10-12h-9z",
};

export function Icon({ n, s = 16 }) {
  return (
    <svg width={s} height={s} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={PATHS[n] || PATHS.grid} />
    </svg>
  );
}

// ---------- formatting ----------
export const pct = (x, d = 2) => (x === null || x === undefined || Number.isNaN(x) ? "n/a" : `${(x * 100).toFixed(d)}%`);
export const fx = (x, d = 1) => (x === null || x === undefined ? "n/a" : `${Number(x).toFixed(d)}×`);
export const num = (x) => (x === null || x === undefined ? "n/a" : Number(x).toLocaleString("en-US"));
export const short = (t, n = 160) => (t && t.length > n ? `${t.slice(0, n)}…` : t || "");
export const human = (s) => String(s || "").replaceAll("_", " ").toLowerCase();
export const ago = (iso) => {
  if (!iso) return "";
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return `${Math.round(s)}s ago`;
  if (s < 3600) return `${Math.round(s / 60)}m ago`;
  if (s < 86400) return `${Math.round(s / 3600)}h ago`;
  return `${Math.round(s / 86400)}d ago`;
};
export const clock = (iso) => (iso ? new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "");

// ---------- polling ----------
export function usePoll(fn, deps, ms) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const ref = useRef(fn);
  ref.current = fn;
  useEffect(() => {
    let live = true;
    const tick = () => {
      if (document.hidden) return;
      ref
        .current()
        .then((d) => live && (setData(d), setError(null)))
        .catch((e) => live && setError(e));
    };
    tick();
    const t = ms ? setInterval(tick, ms) : null;
    return () => {
      live = false;
      if (t) clearInterval(t);
    };
  }, deps); // eslint-disable-line react-hooks/exhaustive-deps
  return [data, error, setData];
}

// ---------- app context: role, actor, toasts, dialogs ----------
export const Ctx = createContext(null);
export const useApp = () => useContext(Ctx);

export const ROLES = {
  sre: "On-call SRE",
  platform: "Platform engineer",
  owner: "Service owner",
  manager: "Engineering manager",
};

// ---------- badges ----------
const SEV = { "SEV-1": "x-rd", "SEV-2": "x-am", "SEV-3": "x-ac", "SEV-4": "x-g0", UNATTRIBUTED: "x-am" };
export function Sev({ s, live }) {
  return <span className={`x-b ${SEV[s] || "x-g0"} ${live && s === "SEV-1" ? "pulse" : ""}`}>{s || "SEV-?"}</span>;
}

const STATUS = {
  INVESTIGATING: ["x-ac", "Investigating"],
  NEEDS_REVIEW: ["x-am", "Agent needs you"],
  AWAITING_DECISION: ["x-am", "Awaiting decision"],
  AWAITING_APPROVAL: ["x-am", "Awaiting approval"],
  PLANNING: ["x-am", "Plan ready"],
  EXECUTING: ["x-cy", "Executing"],
  VERIFYING: ["x-cy", "Verifying"],
  ACTION_RECORDED: ["x-cy", "Action recorded"],
  RESOLVED: ["x-gr", "Resolved"],
  ESCALATED: ["x-rd", "Escalated"],
  REJECTED: ["x-g0", "Plan rejected"],
  DETECTED: ["x-ac", "Detected"],
  ATTRIBUTING: ["x-ac", "Attributing"],
  ATTRIBUTED: ["x-ac", "Cause found"],
};
export function Status({ s }) {
  const [c, l] = STATUS[s] || ["x-g0", human(s)];
  return <span className={`x-b ${c}`}>{l}</span>;
}
export const needsYou = (i) => /your|plan ready|needs/.test(i?.handling || "") && !i?.resolved;

export function Badge({ c = "x-g0", q, children, title }) {
  return (
    <span className={`x-b ${c} ${q ? "q" : ""}`} title={title}>
      {children}
    </span>
  );
}

export function Kpi({ label, value, sub, c = "x-g0", icon, bar, title }) {
  return (
    <div className="x-card x-kpi hov" title={title}>
      <div className="k-l">
        {icon && <Icon n={icon} s={14} />} {label}
      </div>
      <div className="k-v">{value}</div>
      <div className={`k-s ${c}`}>{sub}</div>
      {bar !== undefined && <span className={`k-bar ${c}`} style={{ width: `${Math.max(2, Math.min(100, bar * 100))}%` }} />}
    </div>
  );
}

export function Skeleton({ h = 16, w = "100%", style }) {
  return <div className="x-sk" style={{ height: h, width: w, ...style }} />;
}

export function SkeletonCard({ lines = 3 }) {
  return (
    <div className="x-card">
      <Skeleton h={14} w="40%" />
      {Array.from({ length: lines }, (_, i) => (
        <Skeleton key={i} h={12} w={`${90 - i * 12}%`} style={{ marginTop: 10 }} />
      ))}
    </div>
  );
}

// ---------- line chart with hover tooltip ----------
export function LineChart({ points, value, format, color = "var(--ac)", height = 150, threshold, thresholdLabel, label = (p) => clock(p.at) }) {
  const [hover, setHover] = useState(null);
  const box = useRef(null);
  const w = 600;
  const h = height;
  const pad = 6;
  const vals = (points || []).map(value).map((v) => (v === null || v === undefined ? 0 : v));
  if (!vals.length) return <Skeleton h={height} />;
  const max = Math.max(...vals, threshold || 0) * 1.15 || 1;
  const x = (i) => pad + (i * (w - 2 * pad)) / Math.max(1, vals.length - 1);
  const y = (v) => h - pad - (v / max) * (h - 2 * pad);
  const d = vals.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join("");
  const move = (e) => {
    const r = box.current.getBoundingClientRect();
    const rel = (e.clientX - r.left) / r.width;
    const i = Math.max(0, Math.min(vals.length - 1, Math.round(rel * (vals.length - 1))));
    setHover({ i, left: (x(i) / w) * r.width, top: (y(vals[i]) / h) * r.height });
  };
  return (
    <div className="x-chart" ref={box} onMouseMove={move} onMouseLeave={() => setHover(null)}>
      <svg viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" style={{ height }} role="img">
        <g className="grid">
          {[0.25, 0.5, 0.75].map((f) => (
            <line key={f} x1="0" x2={w} y1={h * f} y2={h * f} />
          ))}
        </g>
        <path d={`${d}L${x(vals.length - 1)},${h}L${x(0)},${h}Z`} fill={color} opacity=".12" />
        <path d={d} fill="none" stroke={color} strokeWidth="2" vectorEffect="non-scaling-stroke" />
        {threshold !== undefined && (
          <line className="thr" x1="0" x2={w} y1={y(threshold)} y2={y(threshold)} stroke="var(--rd)" vectorEffect="non-scaling-stroke" />
        )}
        {hover && (
          <>
            <line x1={x(hover.i)} x2={x(hover.i)} y1="0" y2={h} stroke="var(--tx2)" strokeDasharray="3 3" vectorEffect="non-scaling-stroke" />
            <circle cx={x(hover.i)} cy={y(vals[hover.i])} r="4" fill={color} vectorEffect="non-scaling-stroke" />
          </>
        )}
      </svg>
      {threshold !== undefined && thresholdLabel && (
        <span className="x-sm x-rd" style={{ position: "absolute", right: 4, top: `${(y(threshold) / h) * 100 - 14}%` }}>
          {thresholdLabel}
        </span>
      )}
      {hover && (
        <div className="x-tip" style={{ left: hover.left, top: hover.top }}>
          <b>{format(points[hover.i])}</b>
          <span className="x-mut">{label(points[hover.i])}</span>
        </div>
      )}
    </div>
  );
}

// ---------- toasts and confirm dialogs (provided by the shell) ----------
export function Toasts({ items }) {
  return (
    <div className="x-toasts" aria-live="polite">
      {items.map((t) => (
        <div key={t.id} className={`x-toast ${t.c || ""}`}>
          {t.text}
        </div>
      ))}
    </div>
  );
}

export function Dialog({ d, close }) {
  const ok = useRef(null);
  useEffect(() => {
    ok.current?.focus();
    const esc = (e) => e.key === "Escape" && close();
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [close]);
  return (
    <div className="x-ov" onClick={(e) => e.target === e.currentTarget && close()}>
      <div className="x-dlg" role="dialog" aria-modal="true">
        <h2>{d.title}</h2>
        <p>{d.body}</p>
        <div className="acts">
          <button className="x-btn" onClick={close}>
            Cancel
          </button>
          <button
            ref={ok}
            className={`x-btn ${d.danger ? "dng on" : "pri"}`}
            onClick={() => {
              close();
              d.onOk();
            }}
          >
            {d.ok}
          </button>
        </div>
      </div>
    </div>
  );
}

// ---------- evidence chip: hover to preview the record the agent cited ----------
const cache = new Map();
export function Ev({ id, runId, scenario, flagged }) {
  const [open, setOpen] = useState(false);
  const [rec, setRec] = useState(cache.get(`${runId}:${id}`) || null);
  const [err, setErr] = useState(null);
  const timer = useRef(null);
  const load = () => {
    if (rec || err) return;
    const key = `${runId}:${id}`;
    const p = runId ? api.evidence(runId, id) : api.record(scenario, id, "corrected");
    p.then((r) => (cache.set(key, r), setRec(r))).catch((e) => setErr(e.message));
  };
  return (
    <span
      className="x-ev"
      onMouseEnter={() => {
        timer.current = setTimeout(() => (setOpen(true), load()), 180);
      }}
      onMouseLeave={() => {
        clearTimeout(timer.current);
        setOpen(false);
      }}
    >
      <button type="button" className={flagged ? "flag" : ""} onFocus={() => (setOpen(true), load())} onBlur={() => setOpen(false)}>
        {id}
      </button>
      {open && (
        <div className="x-pop" role="tooltip">
          {!rec && !err && <Skeleton h={12} />}
          {err && <span className="x-rd">{err}</span>}
          {rec && (
            <>
              <b>
                {rec.kind} · {id}
              </b>
              {(rec.flagged || flagged) && <div className="x-rd">⚠ contains instruction-like text: treated as evidence, never followed</div>}
              <pre>{JSON.stringify(rec.record, null, 1).slice(0, 1400)}</pre>
            </>
          )}
        </div>
      )}
    </span>
  );
}

// Render free text with evidence ids turned into hover chips.
const ID_RX = /\b((?:MET|LOG|SPN|CFG|CTR|CHG|REQ)-[A-Za-z0-9]+(?:-[A-Za-z0-9]+)?)\b/g;
export function WithEvidence({ text, runId, scenario, flagged = [] }) {
  if (!text) return null;
  const parts = String(text).split(ID_RX);
  return (
    <>
      {parts.map((p, i) =>
        i % 2 === 1 ? <Ev key={i} id={p} runId={runId} scenario={scenario} flagged={flagged.includes(p)} /> : <span key={i}>{p}</span>,
      )}
    </>
  );
}
