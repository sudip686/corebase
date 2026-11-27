// App shell: sidebar, top bar, footer, hash router.
import { html, render, useState, useEffect, Icon, Menu, Modal, Toasts, Field, api, session, navigate, useRoute, toast, toastError, fmtDateTime, Empty } from "./lib.js";
import { HomePage } from "./pages/home.js";
import { ProjectsPage } from "./pages/projects.js";
import { DrillHolesPage } from "./pages/drillholes.js";
import { HolePage } from "./pages/hole.js";
import { EventsPage } from "./pages/events.js";
import { ReportingPage, AccountPage, NotFound } from "./pages/misc.js";
import { ExportTemplatesPage } from "./pages/templates.js";
import { StriplogPage } from "./pages/striplog.js";
import { DispatchPage, QaqcChart } from "./pages/sampling.js";
import { ReportEditor } from "./pages/reports.js";
import { SettingsRouter } from "./pages/settings.js";
import { AskPanel } from "./pages/ai.js";

const NAV = [
  { href: "/home", label: "Home", icon: "home", match: /^\/home/ },
  { href: "/projects", label: "Projects", icon: "folder", match: /^\/(projects|holes)/ },
  { href: "/data/export-templates", label: "Export Templates", icon: "file", match: /^\/data/ },
  { href: "/reporting", label: "Reporting", icon: "chart", match: /^\/reporting/ },
  { href: "/events", label: "Events", icon: "bell", match: /^\/events/ },
  { href: "/configuration", label: "Site Settings", icon: "cog", match: /^\/configuration/, admin: true },
];

function Login({ onLogin }) {
  const [email, setEmail] = useState(""); const [pw, setPw] = useState(""); const [err, setErr] = useState(""); const [busy, setBusy] = useState(false);
  const submit = async (e) => {
    e.preventDefault(); setBusy(true); setErr("");
    try { const r = await api.post("/auth/login", { email, password: pw }); session.token = r.token; onLogin(r.user); }
    catch (ex) { setErr(ex.message); setBusy(false); }
  };
  return html`<div class="login"><form class="modal" onSubmit=${submit}>
    <div class="brand"><img src="favicon.svg" width="32" alt="" />CoreBase</div>
    <div class="mb"><div class="muted">Sign in to continue</div>
      ${err && html`<div class="errbox">${err}</div>`}
      <${Field} label="Email"><input type="email" autocomplete="username" required value=${email} onInput=${(e) => setEmail(e.target.value)} autofocus /></${Field}>
      <${Field} label="Password"><input type="password" autocomplete="current-password" required value=${pw} onInput=${(e) => setPw(e.target.value)} /></${Field}>
    </div>
    <div class="mf"><span class="small muted">Proof of concept build</span><button class="btn primary" disabled=${busy}>Sign In</button></div>
  </form></div>`;
}

function Feedback({ onClose }) {
  const [text, setText] = useState("");
  return html`<${Modal} title="Leave Feedback" icon="msg" onClose=${onClose} footer=${html`<button class="btn text" onClick=${onClose}>Cancel</button>
    <button class="btn primary" disabled=${!text.trim()} onClick=${() => api.post("/feedback", { text, page: location.hash }).then(() => { onClose(); toast("Thanks — your feedback was recorded."); }, toastError)}>Send</button>`}>
    <${Field} label="What should we improve?"><textarea rows="5" value=${text} onInput=${(e) => setText(e.target.value)} /></${Field}>
  </${Modal}>`;
}

const RELEASE = "2026.11";
const NOTES = [
  "Sampling: lab services, reference material, analysis workflows, sample dispatch, certificate import with QAQC checks and release.",
  "Reporting: Z-Score, Standard Control, Duplicate Scatterplot and Blank Control charts.",
  "Formulas: calculated fields and columns, and custom validation rules (Block / Error / Warning).",
  "Coordinates sheet with Map View, Downhole Survey and Striplog with PDF/PNG export.",
  "Import mapping step, Export Templates, Clone, Merge/Split/Insert rows, Copy Rows, Posts and replies.",
  "Assign drill holes, more register filters (+ Add New), pinned projects and notifications."];

function WhatsNew({ build, onClose }) {
  return html`<${Modal} title="What's New" icon="gift" onClose=${onClose} footer=${html`<span class="small muted">Build ${build || "local"}</span><button class="btn primary" onClick=${onClose}>Close</button>`}>
    <b>Release ${RELEASE}</b><ul style="margin:0;padding-left:18px;display:flex;flex-direction:column;gap:6px">${NOTES.map((n) => html`<li>${n}</li>`)}</ul></${Modal}>`;
}

function Bell() {
  const [open, setOpen] = useState(false); const [data, setData] = useState(null);
  const load = () => api.get("/notifications").then(setData, () => {});
  useEffect(() => { load(); const t = setInterval(load, 60000); return () => clearInterval(t); }, []);
  const toggle = () => { const o = !open; setOpen(o); if (o && data?.unread) api.post("/notifications/seen").then(load, () => {}); };
  return html`<span class="menu-wrap"><button class="iconbtn" aria-label="Notifications" title="Notifications" onClick=${toggle}><${Icon} name="bell" />${data?.unread > 0 && html`<span class="dot"></span>`}</button>
    ${open && html`<div class="menu" style="width:340px;max-height:420px;overflow:auto">
      ${!data?.items.length ? html`<div class="muted small" style="padding:12px">No notifications yet.</div>` : data.items.map((n) => html`<button onClick=${() => { setOpen(false); navigate(n.link); }}>
        <span style="display:flex;flex-direction:column;align-items:flex-start;gap:2px"><span style=${n.unread ? "font-weight:600" : ""}>${n.text}</span><span class="small muted">${fmtDateTime(n.date)}</span></span></button>`)}
      <hr /><button onClick=${() => { setOpen(false); navigate("/events"); }}>All Events</button></div>`}</span>`;
}

function Shell({ user, onLogout, children, path }) {
  const [collapsed, setCollapsed] = useState(() => { try { return localStorage.getItem("corebase.nav") === "c"; } catch { return false; } });
  const [fb, setFb] = useState(false); const [wn, setWn] = useState(false); const [ask, setAsk] = useState(false);
  const [aiOn, setAiOn] = useState(false);
  useEffect(() => { api.get("/ai/status").then((s) => setAiOn(s.enabled), () => {}); }, []);
  const [seenWn, setSeenWn] = useState(() => { try { return localStorage.getItem("corebase.wn") === RELEASE; } catch { return true; } });
  const toggle = () => { const v = !collapsed; setCollapsed(v); try { localStorage.setItem("corebase.nav", v ? "c" : ""); } catch { /* */ } };
  return html`<div class=${"shell" + (collapsed ? " collapsed" : "")}>
    <nav class="sidebar" aria-label="Main">
      <a class="logo" href="#/home"><img src="favicon.svg" alt="" /><span>CoreBase</span></a>
      <div class="nav">${NAV.filter((n) => !n.admin || user.isAdmin).map((n) => html`
        <a href=${"#" + n.href} class=${n.match.test(path) ? "active" : ""} title=${n.label}><span class="tile"><${Icon} name=${n.icon} /></span><span class="lbl">${n.label}</span></a>`)}</div>
      <div class="bottom nav"><a onClick=${() => setFb(true)} title="Leave Feedback"><span class="tile"><${Icon} name="msg" /></span><span class="lbl">Leave Feedback</span></a></div>
    </nav>
    <header class="topbar">
      <button class="iconbtn" aria-label="Collapse menu" onClick=${toggle}><${Icon} name="menu" /></button>
      <span class="spacer"></span>
      ${(aiOn || user.isAdmin) && html`<button class="btn outline ai-btn" onClick=${() => setAsk(!ask)} aria-pressed=${ask}><${Icon} name="spark" />Ask AI</button>`}
      <${Bell} />
      <button class="iconbtn" aria-label="What's New" title="What's New" onClick=${() => setWn(true)}><${Icon} name="gift" />${!seenWn && html`<span class="dot"></span>`}</button>
      <${Menu} items=${[{ label: "Account", icon: "user", onClick: () => navigate("/account") },
        user.isAdmin && { label: "Settings", icon: "cog", onClick: () => navigate("/configuration") }, "-",
        { label: "Logout", icon: "logout", onClick: onLogout }]}
        trigger=${(t) => html`<div class="userblock" onClick=${t} role="button" aria-label="Account menu"><span class="avatar">${user.name.split(" ").map((s) => s[0]).join("").slice(0, 2)}</span>
          <div><div class="nm">${user.name}</div><div class="rl">${user.isAdmin ? "ADMIN" : user.userType === "reviewer" ? "REVIEWER" : "USER"}</div></div><${Icon} name="chevd" size="14" /></div>`} />
      <button class="iconbtn" aria-label="Apps" title="Apps & help" onClick=${() => window.open("https://github.com/sudip686/corebase#readme", "_blank")}><${Icon} name="grid" /></button>
    </header>
    <main class="main">${children}</main>
    <footer class="footer">© ${new Date().getFullYear()} CoreBase · build ${user.build || "local"}</footer>
    ${ask && html`<${AskPanel} user=${user} onClose=${() => setAsk(false)} />`}
    ${fb && html`<${Feedback} onClose=${() => setFb(false)} />`}
    ${wn && html`<${WhatsNew} build=${user.build} onClose=${() => { setWn(false); setSeenWn(true); try { localStorage.setItem("corebase.wn", RELEASE); } catch { /* */ } }} />`}
  </div>`;
}

// MX-style addresses (OBS-008/015/029/033) resolve to the same pages
const MX_SETTINGS = /^\/configuration\/(logging|activity-project|account|sampling-config)\/([^/]+)(\/.*)?$/;
function route(path, query, user) {
  let m;
  if ((m = path.match(/^\/projects\/([^/]+)\/drillhole\/([^/]+)\/view\/([^/]+)$/))) return html`<${HolePage} key=${m[2]} holeId=${m[2]} sheet=${m[3]} user=${user} />`;
  if ((m = path.match(/^\/projects\/([^/]+)\/drillhole\/([^/]+)$/))) return html`<${HolePage} key=${m[2]} holeId=${m[2]} sheet=${query.sheet || "header"} user=${user} />`;
  if ((m = path.match(/^\/projects\/([^/]+)\/sample-dispatch$/))) return html`<${DrillHolesPage} key=${m[1]} projectId=${m[1]} tab="dispatch" user=${user} />`;
  if ((m = path.match(/^\/configuration\/sampling-config\/([^/]+)/))) {   // C23
    const tab = { "analysis-workflows": "workflows", "lab-services": "services", "reference-material": "crms", "sample-lists": "analytes", analytes: "analytes" }[m[1]] || "analytes";
    return route("/configuration/sampling", { ...query, tab }, user);
  }
  if ((m = path.match(MX_SETTINGS))) return route(`/configuration/${m[2]}${m[3] || ""}`, query, user);
  if (path === "/home" || path === "/") return html`<${HomePage} user=${user} />`;
  if (path === "/projects") return html`<${ProjectsPage} user=${user} />`;
  if ((m = path.match(/^\/projects\/([^/]+)(\/drillhole)?$/))) return html`<${DrillHolesPage} key=${m[1]} projectId=${m[1]} tab=${query.tab || "holes"} user=${user} />`;
  if ((m = path.match(/^\/holes\/([^/]+)\/striplog$/))) return html`<${StriplogPage} key=${m[1]} holeId=${m[1]} />`;
  if ((m = path.match(/^\/holes\/([^/]+)$/))) return html`<${HolePage} key=${m[1]} holeId=${m[1]} sheet=${query.sheet || "header"} user=${user} />`;
  if ((m = path.match(/^\/dispatches\/([^/]+)$/))) return html`<${DispatchPage} key=${m[1]} id=${m[1]} tab=${query.tab || "samples"} user=${user} />`;
  if ((m = path.match(/^\/reporting\/reports\/([^/]+)$/))) return html`<${ReportEditor} key=${m[1]} id=${m[1]} />`;
  if ((m = path.match(/^\/reporting\/qaqc\/([^/]+)$/))) return html`<${QaqcChart} key=${m[1]} chart=${m[1]} />`;
  if (path === "/events") return html`<${EventsPage} tab=${query.tab || "events"} holeId=${query.holeId || ""} user=${user} />`;
  if (path.startsWith("/data")) return html`<${ExportTemplatesPage} path=${path} />`;
  if (path.startsWith("/reporting")) return html`<${ReportingPage} tab=${query.tab || "qaqc"} />`;
  if (path === "/account") return html`<${AccountPage} user=${user} />`;
  if (path.startsWith("/configuration")) return user.isAdmin ? html`<${SettingsRouter} path=${path} query=${query} user=${user} />`
    : html`<div class="page-body"><${Empty} icon="alert" title="Administrators only" text="Site Settings can only be opened by an administrator." /></div>`;
  return html`<${NotFound} />`;
}

function App() {
  const [user, setUser] = useState(undefined);
  const { path, query } = useRoute();
  useEffect(() => {
    if (!session.token) { setUser(null); return; }
    api.get("/me").then((u) => { session.user = u; setUser(u); }, () => { session.token = null; setUser(null); });
  }, []);
  if (user === undefined) return html`<div class="boot">Loading CoreBase…</div>`;
  if (!user || path === "/login") {
    return html`<div class="contents"><${Login} onLogin=${(u) => { session.user = u; setUser(u); if (path === "/login") navigate("/home"); }} /><${Toasts} /></div>`;
  }
  const logout = () => { session.token = null; session.user = null; setUser(null); navigate("/login"); };
  return html`<div class="contents"><${Shell} user=${user} path=${path} onLogout=${logout}>${route(path, query, user)}</${Shell}><${Toasts} /></div>`;
}

addEventListener("unhandledrejection", (e) => toastError(e.reason));
render(html`<${App} />`, document.getElementById("app"));
