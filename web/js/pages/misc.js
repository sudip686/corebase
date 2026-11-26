// Export Templates (empty, M1), Reporting (placeholders, M3), Account, Not found.
import { html, useState, api, Icon, PageHead, Empty, Field, toast, toastError, navigate } from "../lib.js";

const CHARTS = { Accuracy: ["Z-Score", "Standard Control"], Precision: ["Duplicate Scatterplot"], Contamination: ["Blank Control"] };
export function ReportingPage({ tab }) {
  return html`<div class="page-body"><${PageHead} crumbs=${[{ label: "Reporting" }, { label: tab === "custom" ? "Custom Reports" : "QAQC Charts" }]} title="Reporting"
    tabs=${[{ label: "QAQC Charts", href: "/reporting?tab=qaqc", active: tab !== "custom" }, { label: "Custom Reports", href: "/reporting?tab=custom", active: tab === "custom" }]} />
    ${tab === "custom" ? html`<div class="card"><${Empty} icon="chart" title="No Custom Reports Yet." text="Custom reports are planned for M3." /></div>`
      : Object.entries(CHARTS).map(([g, items]) => html`<div><div class="section-title">${g}</div><div class="tiles">${items.map((n) => html`
        <div class="tile" onClick=${() => navigate("/reporting/qaqc/" + n.toLowerCase().replace(/ /g, "-"))}><div class="thumb"><${Icon} name="chart" size="36" /></div><div class="nm">${n}</div></div>`)}</div></div>`)}</div>`;
}

export function AccountPage({ user }) {
  const [cur, setCur] = useState(""); const [nw, setNw] = useState(""); const [nw2, setNw2] = useState("");
  const go = () => api.post("/me/password", { current: cur, new: nw }).then(() => { toast("Password changed"); setCur(""); setNw(""); setNw2(""); }, toastError);
  return html`<div class="page-body"><${PageHead} title="Account" />
    <div class="card" style="max-width:480px"><div class="card-title">${user.name}</div><div class="card-body" style="display:flex;flex-direction:column;gap:12px">
      <div class="muted">${user.email} · ${user.isAdmin ? "Administrator" : user.userType}</div>
      <${Field} label="Current password"><input type="password" autocomplete="current-password" value=${cur} onInput=${(e) => setCur(e.target.value)} /></${Field}>
      <${Field} label="New password" error=${nw && nw.length < 8 ? "At least 8 characters" : ""}><input type="password" autocomplete="new-password" value=${nw} onInput=${(e) => setNw(e.target.value)} /></${Field}>
      <${Field} label="Confirm new password" error=${nw2 && nw2 !== nw ? "Passwords do not match" : ""}><input type="password" autocomplete="new-password" value=${nw2} onInput=${(e) => setNw2(e.target.value)} /></${Field}>
      <div><button class="btn primary" disabled=${!cur || nw.length < 8 || nw !== nw2} onClick=${go}>Change Password</button></div></div></div></div>`;
}

export function NotFound() {
  return html`<div class="page-body"><${Empty} icon="alert" title="Page not found" text=${html`<a href="#/home">Go to Home</a>`} /></div>`;
}
