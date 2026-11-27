// Reporting (QAQC tiles + Custom Reports), Account, Not found.
import { ReportsList } from "./reports.js";
import { html, useState, session, api, useLoad, Icon, PageHead, Empty, Field, toast, toastError, navigate, fmtDate } from "../lib.js";

const CHARTS = { Accuracy: ["Z-Score", "Standard Control"], Precision: ["Duplicate Scatterplot"], Contamination: ["Blank Control"] };
export function ReportingPage({ tab }) {
  return html`<div class="page-body"><${PageHead} crumbs=${[{ label: "Reporting" }, { label: tab === "custom" ? "Custom Reports" : "QAQC Charts" }]} title="Reporting"
    tabs=${[{ label: "QAQC Charts", href: "/reporting?tab=qaqc", active: tab !== "custom" }, { label: "Custom Reports", href: "/reporting?tab=custom", active: tab === "custom" }]} />
    ${tab === "custom" ? html`<${ReportsList} />`
      : Object.entries(CHARTS).map(([g, items]) => html`<div><div class="section-title">${g}</div><div class="tiles">${items.map((n) => html`
        <div class="tile" onClick=${() => navigate("/reporting/qaqc/" + n.toLowerCase().replace(/ /g, "-"))}><div class="thumb"><${Icon} name="chart" size="36" /></div><div class="nm">${n}</div></div>`)}</div></div>`)}</div>`;
}

export function AccountPage({ user }) {
  const [cur, setCur] = useState(""); const [nw, setNw] = useState(""); const [nw2, setNw2] = useState("");
  const go = () => api.post("/me/password", { current: cur, new: nw }).then((r) => { if (r?.token) session.token = r.token; toast("Password changed"); setCur(""); setNw(""); setNw2(""); }, toastError);
  return html`<div class="page-body"><${PageHead} title="Account" />
    <div class="card" style="max-width:480px"><div class="card-title">${user.name}</div><div class="card-body" style="display:flex;flex-direction:column;gap:12px">
      <div class="muted">${user.email} · ${user.isAdmin ? "Administrator" : user.userType}</div>
      <${Field} label="Current password"><input type="password" autocomplete="current-password" value=${cur} onInput=${(e) => setCur(e.target.value)} /></${Field}>
      <${Field} label="New password" error=${nw && nw.length < 8 ? "At least 8 characters" : ""}><input type="password" autocomplete="new-password" value=${nw} onInput=${(e) => setNw(e.target.value)} /></${Field}>
      <${Field} label="Confirm new password" error=${nw2 && nw2 !== nw ? "Passwords do not match" : ""}><input type="password" autocomplete="new-password" value=${nw2} onInput=${(e) => setNw2(e.target.value)} /></${Field}>
      <div><button class="btn primary" disabled=${!cur || nw.length < 8 || nw !== nw2} onClick=${go}>Change Password</button></div></div></div>
    <${Tokens} /></div>`;
}

function Tokens() {
  const ld = useLoad(() => api.get("/me/tokens"), []); const [name, setName] = useState(""); const [made, setMade] = useState(null);
  const create = () => api.post("/me/tokens", { name }).then((r) => { setMade(r.token); setName(""); ld.reload(); }, toastError);
  return html`<div class="card" style="max-width:640px"><div class="card-title">API Tokens</div><div class="card-body" style="display:flex;flex-direction:column;gap:10px">
    <div class="small muted">Use a token as "Authorization: Bearer cbt_…" to call the CoreBase API with your permissions.</div>
    ${made && html`<div class="notice">Copy this token now — it is shown only once:<br /><code style="word-break:break-all">${made}</code></div>`}
    <div class="row"><input placeholder="Token name" aria-label="Token name" value=${name} onInput=${(e) => setName(e.target.value)} /><button class="btn" onClick=${create}>Create Token</button></div>
    ${(ld.data?.items || []).map((t) => html`<div class="row small"><b>${t.name}</b><code>${t.prefix}…</code><span class="muted">created ${fmtDate(t.createdOn)}${t.lastUsedOn ? `, last used ${fmtDate(t.lastUsedOn)}` : ""}</span><span class="spacer"></span>
      <button class="btn text" onClick=${() => api.del(`/me/tokens/${t.id}`).then(ld.reload, toastError)}>Revoke</button></div>`)}
  </div></div>`;
}

export function NotFound() {
  return html`<div class="page-body"><${Empty} icon="alert" title="Page not found" text=${html`<a href="#/home">Go to Home</a>`} /></div>`;
}
