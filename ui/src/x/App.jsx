import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api.js";
import LabApp from "../App.jsx";
import { Analytics, Audit, Settings } from "./Records.jsx";
import { Dashboard, Incidents, Monitoring } from "./Operate.jsx";
import Investigation, { Remediation } from "./Investigation.jsx";
import TestLab from "./TestLab.jsx";
import { Ctx, Dialog, Icon, ROLES, Toasts, needsYou, useApp, usePoll } from "./ui.jsx";
import "./theme.css";

// The operator console shell: sidebar, top bar, hash routing, notifications and the Ctrl+K bar.
// Incidents arrive on their own when the detector sees them in replayed telemetry; nothing here
// picks a scenario for the engineer.

const NAV = [
  ["Operate", [["dashboard", "Dashboard", "grid"], ["incidents", "Incidents", "alert"], ["remediation", "Remediation", "shield"], ["monitoring", "Live monitoring", "act"]]],
  ["Records", [["audit", "History & audit", "clock"], ["analytics", "Analytics", "chart"], ["lab", "Scenario lab", "lab"]]],
  ["Test & admin", [["test", "Test the AI", "flask"], ["settings", "Settings", "cog"]]],
];
const TITLES = Object.fromEntries(NAV.flatMap(([, l]) => l.map(([k, n]) => [k, n])));

const store = {
  get: (k, d) => {
    try {
      return localStorage.getItem(`cb-${k}`) ?? d;
    } catch {
      return d;
    }
  },
  set: (k, v) => {
    try {
      localStorage.setItem(`cb-${k}`, v);
    } catch {
      /* private mode */
    }
  },
};

function parse() {
  const h = window.location.hash.replace(/^#\/?/, "");
  if (h === "lab") return { page: "lab" };
  const [page, ...rest] = h.split("/");
  if (page === "incident" && rest[0]) return { page: "incident", id: decodeURIComponent(rest[0]) };
  return { page: TITLES[page] ? page : "dashboard" };
}

export default function App() {
  const [route, setRoute] = useState(parse);
  const [theme, setTheme] = useState(() => store.get("theme", "dark"));
  const [role, setRole] = useState(() => store.get("role", "sre"));
  const [actor, setActor] = useState(() => store.get("actor", "arafat"));
  const [planner, setPlanner] = useState(() => store.get("planner", ""));
  const [collapsed, setCollapsed] = useState(false);
  const [mobile, setMobile] = useState(false);
  const [menu, setMenu] = useState(null);
  const [cmd, setCmd] = useState(false);
  const [toasts, setToasts] = useState([]);
  const [dialog, setDialog] = useState(null);
  const [inbox] = usePoll(api.inbox, [], 2000);
  const [controls, , setControls] = usePoll(api.controls, [], 4000);
  const [watches] = usePoll(api.watches, [], 1500);
  const seen = useRef(new Set());

  useEffect(() => {
    const on = () => (setRoute(parse()), setMobile(false), setMenu(null));
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  useEffect(() => store.set("theme", theme), [theme]);
  useEffect(() => store.set("role", role), [role]);
  useEffect(() => store.set("actor", actor), [actor]);
  useEffect(() => store.set("planner", planner), [planner]);

  const toast = useCallback((text, c) => {
    const id = Math.random().toString(36).slice(2);
    setToasts((t) => [...t.slice(-3), { id, text, c }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 4200);
  }, []);
  const go = useCallback((path) => {
    window.location.hash = `/${path}`;
  }, []);
  const confirm = useCallback((d) => setDialog(d), []);

  // tell the engineer when the detector opens an incident from a replay
  useEffect(() => {
    for (const w of watches || []) {
      if (w.incident && !seen.current.has(w.id)) {
        seen.current.add(w.id);
        if (Date.now() - new Date(w.started_at).getTime() < 120000) toast(`Detected ${w.incident}: ${w.reason}`, "rd");
      } else if (w.status === "quiet" && !seen.current.has(w.id)) {
        seen.current.add(w.id);
        toast(`${w.title}: nothing crossed a detection threshold, no incident opened`, "gr");
      }
    }
  }, [watches, toast]);

  const changeControls = useCallback(
    (body, note) =>
      api
        .setControls({ actor, role: ROLES[role], ...body })
        .then((c) => (setControls(c), note && toast(note, body.kill_switch ? "rd" : "gr")))
        .catch((e) => toast(e.message, "rd")),
    [actor, role, setControls, toast],
  );

  const replay = useCallback(
    (id, title) =>
      api
        .replay(id, planner, 0.8)
        .then(() => toast(`Replaying ${title || id} minute by minute: the detector is watching`))
        .catch((e) => toast(e.message, "rd")),
    [planner, toast],
  );

  const items = inbox || [];
  const open = items.filter((i) => !i.resolved);
  const waiting = open.filter(needsYou);
  const ctx = {
    role, setRole, actor, setActor, planner, setPlanner, theme, setTheme, controls, changeControls,
    inbox: items, open, waiting, watches: watches || [], toast, confirm, go, replay,
  };

  const killToggle = () =>
    controls &&
    (controls.kill_switch
      ? changeControls({ kill_switch: false, reason: "released from the console" }, "Kill switch released: autonomy restored")
      : confirm({
          title: "Press the kill switch?",
          body: "Every agent stops and every incident drops to observe-only (L0). Nothing runs on its own until a person releases it. This is recorded in the audit log.",
          ok: "Stop everything",
          danger: true,
          onOk: () => changeControls({ kill_switch: true, reason: "pressed from the console" }, "Kill switch ON: agents stopped, everything observe-only"),
        }));

  // keyboard: Ctrl+K or / opens the command bar
  useEffect(() => {
    const key = (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setCmd((v) => !v);
      } else if (e.key === "/" && !/INPUT|SELECT|TEXTAREA/.test(e.target.tagName)) {
        e.preventDefault();
        setCmd(true);
      }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, []);

  const page = route.page;
  let body;
  if (page === "incident") body = <Investigation id={route.id} key={route.id} />;
  else if (page === "incidents") body = <Incidents />;
  else if (page === "remediation") body = <Remediation />;
  else if (page === "monitoring") body = <Monitoring />;
  else if (page === "audit") body = <Audit />;
  else if (page === "analytics") body = <Analytics />;
  else if (page === "test") body = <TestLab />;
  else if (page === "settings") body = <Settings />;
  else if (page === "lab")
    body = (
      <div className="x-page">
        <div className="x-ph">
          <div>
            <h1>Scenario lab</h1>
            <p>Step through the eight baseline recordings (A–H) one decision at a time: indicator, cause, blast radius, plan, safety chain.</p>
          </div>
        </div>
        <div className="x-lab">
          <LabApp />
        </div>
      </div>
    );
  else body = <Dashboard />;

  const kill = controls?.kill_switch;
  return (
    <Ctx.Provider value={ctx}>
      <div className={`sx ${collapsed ? "col" : ""} ${mobile ? "mo" : ""}`} data-theme={theme}>
        <aside className="x-side">
          <div className="x-brand">
            <div className="x-logo">CB</div>
            <div>
              <b>CHA-BAGAN OPS AI</b>
              <small>incident commander</small>
            </div>
          </div>
          {NAV.map(([g, list]) => (
            <div key={g}>
              <div className="x-grp">{g}</div>
              {list.map(([k, n, ic]) => (
                <button key={k} className={`x-nav ${page === k || (k === "incidents" && page === "incident") ? "on" : ""}`} onClick={() => go(k)} title={n}>
                  <Icon n={ic} />
                  <span>{n}</span>
                  {k === "incidents" && open.length > 0 && <em className="rd">{open.length}</em>}
                  {k === "remediation" && waiting.length > 0 && <em>{waiting.length}</em>}
                </button>
              ))}
            </div>
          ))}
          <div className="x-sp" />
          <div className="x-side-foot">
            {kill ? <span className="x-rd">● Kill switch ON · L0</span> : <span className="x-gr">● Agents on · L{controls?.autonomy ?? "?"}</span>}
            <div>Ctrl+K for commands</div>
          </div>
        </aside>

        <div className="x-mw">
          <header className="x-top">
            <button className="x-ib x-show-sm" onClick={() => setMobile(!mobile)} aria-label="Menu">
              <Icon n="menu" />
            </button>
            <button className="x-ib x-hide-sm" onClick={() => setCollapsed(!collapsed)} aria-label="Collapse sidebar" title="Collapse sidebar">
              <Icon n="side" />
            </button>
            <div className="x-search" onClick={() => setCmd(true)} role="button" tabIndex={0} onKeyDown={(e) => e.key === "Enter" && setCmd(true)}>
              <Icon n="search" s={14} /> <span>Search incidents, pages, actions</span>
              <kbd>Ctrl K</kbd>
            </div>
            <span className="x-sp" />
            {open.length > 0 ? (
              <button className="x-b x-rd pulse x-hide-sm" style={{ cursor: "pointer" }} onClick={() => go("incidents")}>
                {open.length} open incident{open.length > 1 ? "s" : ""}
              </button>
            ) : (
              <span className="x-b x-gr x-hide-sm">All quiet</span>
            )}
            {waiting.length > 0 && (
              <button className="x-b x-am x-hide-sm" style={{ cursor: "pointer" }} onClick={() => go("remediation")}>
                {waiting.length} waiting for you
              </button>
            )}
            <button className={`x-btn dng ${kill ? "on" : ""}`} onClick={killToggle} title="Stops every agent and drops every incident to observe-only">
              <Icon n="power" s={14} /> <span className="x-hide-sm">{kill ? "Kill switch ON" : "Kill switch"}</span>
            </button>
            <div style={{ position: "relative" }}>
              <button className="x-ib" onClick={() => setMenu(menu === "bell" ? null : "bell")} aria-label="Notifications">
                <Icon n="bell" />
                {waiting.length > 0 && <span className="x-dot" />}
              </button>
              {menu === "bell" && <Bell close={() => setMenu(null)} />}
            </div>
            <button className="x-ib" onClick={() => setTheme(theme === "dark" ? "light" : "dark")} aria-label="Switch theme" title="Light / dark">
              <Icon n={theme === "dark" ? "sun" : "moon"} />
            </button>
            <div style={{ position: "relative" }}>
              <button className="x-btn" onClick={() => setMenu(menu === "me" ? null : "me")} title="Who you are acting as">
                <Icon n="user" s={14} /> <span className="x-hide-sm">{actor} · {ROLES[role]}</span>
              </button>
              {menu === "me" && (
                <div className="x-menu">
                  <b>Acting as</b>
                  <label className="x-field">
                    Name (recorded on every decision)
                    <input className="x-in" value={actor} onChange={(e) => setActor(e.target.value.slice(0, 40))} />
                  </label>
                  <label className="x-field">
                    Role (what you can do)
                    <select className="x-sel" value={role} onChange={(e) => (setRole(e.target.value), toast(`Viewing as ${ROLES[e.target.value]}`))}>
                      {Object.entries(ROLES).map(([k, v]) => (
                        <option key={k} value={k}>
                          {v}
                        </option>
                      ))}
                    </select>
                  </label>
                  <p className="x-mut x-sm">Role switching stands in for sign-in (the PDF allows seeded roles). Production identity is out of scope.</p>
                </div>
              )}
            </div>
          </header>
          <main className="x-view" onClick={() => menu && setMenu(null)}>
            {body}
          </main>
        </div>
        {cmd && <CommandBar close={() => setCmd(false)} killToggle={killToggle} />}
        {dialog && <Dialog d={dialog} close={() => setDialog(null)} />}
        <Toasts items={toasts} />
      </div>
    </Ctx.Provider>
  );
}

function Bell({ close }) {
  const { waiting, watches, go } = useApp();
  const recent = watches.filter((w) => w.incident).slice(-4).reverse();
  return (
    <div className="x-menu">
      <b>Notifications</b>
      {waiting.length === 0 && recent.length === 0 && <p className="x-mut">Nothing yet. Incidents appear here when the detector opens them.</p>}
      {waiting.map((i) => (
        <button key={i.id} className="x-btn" style={{ justifyContent: "space-between" }} onClick={() => (go(`incident/${i.id}`), close())}>
          <span>{i.id}</span>
          <span className="x-am x-sm">{i.handling}</span>
        </button>
      ))}
      {recent.map((w) => (
        <div key={w.id} className="x-sm x-mut">
          {w.incident} opened · {w.reason?.slice(0, 80)}
        </div>
      ))}
    </div>
  );
}

function CommandBar({ close, killToggle }) {
  const { inbox, go, replay, theme, setTheme, controls } = useApp();
  const [q, setQ] = useState("");
  const [sel, setSel] = useState(0);
  const [catalog, setCatalog] = useState([]);
  useEffect(() => {
    api.catalog().then(setCatalog).catch(() => {});
  }, []);
  const kill = controls?.kill_switch;
  const all = useMemo(() => {
    const list = [];
    NAV.forEach(([, l]) => l.forEach(([k, n, ic]) => list.push({ label: `Go to ${n}`, hint: "page", icon: ic, run: () => go(k) })));
    inbox.forEach((i) => list.push({ label: `${i.id} · ${i.title}`, hint: i.resolved ? "resolved" : i.handling, icon: "alert", run: () => go(`incident/${i.id}`) }));
    catalog
      .filter((c) => c.kind !== "agentic")
      .forEach((c) => list.push({ label: `Replay ${c.id}: ${c.title}`, hint: c.custom ? "new incident" : "recording", icon: "play", run: () => replay(c.id, c.title) }));
    list.push({ label: "Generate a new incident nobody prepared", hint: "test", icon: "dice", run: () => go("test") });
    list.push({ label: kill ? "Release the kill switch" : "Press the kill switch", hint: "safety", icon: "power", run: killToggle });
    list.push({ label: `Switch to ${theme === "dark" ? "light" : "dark"} theme`, hint: "view", icon: "sun", run: () => setTheme(theme === "dark" ? "light" : "dark") });
    return list;
  }, [catalog, inbox, kill, theme]); // eslint-disable-line react-hooks/exhaustive-deps
  const shown = all.filter((c) => c.label.toLowerCase().includes(q.toLowerCase())).slice(0, 40);
  const run = (c) => {
    close();
    c.run();
  };
  return (
    <div className="x-cmd" onClick={(e) => e.target === e.currentTarget && close()}>
      <div>
        <input
          autoFocus
          placeholder="Type a command, an incident id or a page…"
          value={q}
          onChange={(e) => (setQ(e.target.value), setSel(0))}
          onKeyDown={(e) => {
            if (e.key === "Escape") close();
            if (e.key === "ArrowDown") (e.preventDefault(), setSel((s) => Math.min(shown.length - 1, s + 1)));
            if (e.key === "ArrowUp") (e.preventDefault(), setSel((s) => Math.max(0, s - 1)));
            if (e.key === "Enter" && shown[sel]) run(shown[sel]);
          }}
        />
        <ul>
          {shown.map((c, i) => (
            <li key={c.label} className={i === sel ? "on" : ""} onMouseEnter={() => setSel(i)} onClick={() => run(c)}>
              <Icon n={c.icon} s={14} /> {c.label} <small>{c.hint}</small>
            </li>
          ))}
          {shown.length === 0 && <li className="x-mut">No match.</li>}
        </ul>
      </div>
    </div>
  );
}
