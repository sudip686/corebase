// Shared runtime: Preact+htm (no build step, ADR-017), API client, icons, common components.
import { html, render, useState, useEffect, useRef, useCallback, useMemo } from "https://cdn.jsdelivr.net/npm/htm@3.1.1/preact/standalone.module.js";
export { html, render, useState, useEffect, useRef, useCallback, useMemo };

// ------------------------------------------------------------------ session + API
const TOKEN = "corebase.token";
export const session = {
  get token() { try { return localStorage.getItem(TOKEN); } catch { return null; } },
  set token(v) { try { v ? localStorage.setItem(TOKEN, v) : localStorage.removeItem(TOKEN); } catch { /* ignore */ } },
  user: null,
};

export class ApiError extends Error {
  constructor(status, body) { super(body?.detail || `Request failed (${status})`); this.status = status; this.body = body || {}; }
}

export async function api(method, url, body, opts = {}) {
  const headers = { ...(opts.headers || {}) };
  if (session.token) headers.Authorization = `Bearer ${session.token}`;
  let payload;
  if (body instanceof FormData) payload = body;
  else if (body !== undefined) { headers["Content-Type"] = "application/json"; payload = JSON.stringify(body); }
  const res = await fetch(`/api${url}`, { method, headers, body: payload });
  const ct = res.headers.get("Content-Type") || "";
  const data = ct.includes("json") ? await res.json() : await res.text();
  if (res.status === 401 && !url.startsWith("/auth/")) { session.token = null; location.hash = "#/login"; }
  if (!res.ok) throw new ApiError(res.status, typeof data === "object" ? data : { detail: data });
  return data;
}
api.get = (u) => api("GET", u);
api.post = (u, b, o) => api("POST", u, b ?? {}, o);
api.put = (u, b) => api("PUT", u, b ?? {});
api.patch = (u, b) => api("PATCH", u, b ?? {});
api.del = (u) => api("DELETE", u);
export const fileUrl = (id) => `/api/files/${id}`;
// B24: downloads use a 60-second token bound to the path instead of the session JWT in the URL
export async function download(path) {
  try { const { token } = await api.post("/download-token", { path }); window.location.href = `${path}?dl=${encodeURIComponent(token)}`; }
  catch (e) { toastError(e); }
}
export const downloadFile = (id) => download(fileUrl(id));

// ------------------------------------------------------------------ tiny event bus
const subs = new Set();
export const bus = { on(f) { subs.add(f); return () => subs.delete(f); }, emit(e) { subs.forEach((f) => f(e)); } };

let toastId = 0;
export function toast(message, kind = "ok") { bus.emit({ type: "toast", toast: { id: ++toastId, message, kind } }); }
export function toastError(e) { toast(e?.message || String(e), "error"); }

// ------------------------------------------------------------------ formatting
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
export function fmtDate(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  return isNaN(d) ? iso : `${MONTHS[d.getMonth()]} ${String(d.getDate()).padStart(2, "0")}, ${d.getFullYear()}`;
}
export function fmtTime(iso) {
  const d = new Date(iso); if (isNaN(d)) return "";
  let h = d.getHours(); const ap = h < 12 ? "AM" : "PM"; h = h % 12 || 12;
  return `${String(h).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}:${String(d.getSeconds()).padStart(2, "0")}${ap}`;
}
export const fmtDateTime = (iso) => (iso ? `${fmtDate(iso)} ${fmtTime(iso)}` : "");
export const initials = (n = "") => n.split(/\s+/).filter(Boolean).slice(0, 2).map((s) => s[0].toUpperCase()).join("");
export const STATUS = { new: "New", in_progress: "In Progress" };
export const STATE = { active: "Active", locked: "Locked", archived: "Archived" };
export const JOBSTATUS = { queued: "Queued", running: "Running", succeeded: "Succeeded", failed: "Failed", expired: "Expired" };

// ------------------------------------------------------------------ routing
export function navigate(path) { location.hash = "#" + path; }
export function useRoute() {
  const parse = () => { const h = location.hash.slice(1) || "/home"; const [p, q] = h.split("?"); return { path: p, query: Object.fromEntries(new URLSearchParams(q || "")) }; };
  const [r, setR] = useState(parse());
  useEffect(() => { const f = () => setR(parse()); addEventListener("hashchange", f); return () => removeEventListener("hashchange", f); }, []);
  return r;
}

// ------------------------------------------------------------------ data hook
export function useLoad(fn, deps = []) {
  const [state, set] = useState({ data: null, error: null, loading: true });
  const reload = useCallback(() => {
    set((s) => ({ ...s, loading: true }));
    return fn().then((data) => set({ data, error: null, loading: false }), (error) => set({ data: null, error, loading: false }));
  }, deps); // eslint-disable-line
  useEffect(() => { reload(); }, [reload]);
  return { ...state, reload, setData: (data) => set((s) => ({ ...s, data: typeof data === "function" ? data(s.data) : data })) };
}

// ------------------------------------------------------------------ icons (own simple line set)
const P = {
  home: "M3 11l9-8 9 8M5 10v10h14V10", folder: "M3 6h6l2 2h10v11H3z", file: "M6 3h8l4 4v14H6zM14 3v4h4",
  chart: "M4 20V10M10 20V4M16 20v-7M22 20H2", bell: "M6 16V11a6 6 0 0112 0v5l2 2H4zM10 21h4",
  gift: "M3 9h18v4H3zM5 13v8h14v-8M12 9v12M12 9c-3 0-5-1-5-3s3-2 5 3c2-5 5-5 5-3s-2 3-5 3",
  cog: "M12 15a3 3 0 100-6 3 3 0 000 6zM19 12l2-1-2-4-2 1-2-2V4h-4v2L9 7 7 6 5 10l2 1v2l-2 1 2 4 2-1 2 1v2h4v-2l2-1 2 1 2-4-2-1z",
  msg: "M4 4h16v12H8l-4 4z", menu: "M3 6h18M3 12h18M3 18h18", grid: "M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z",
  list: "M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01", search: "M11 18a7 7 0 100-14 7 7 0 000 14zM21 21l-5-5",
  plus: "M12 5v14M5 12h14", upload: "M12 16V4M7 9l5-5 5 5M4 20h16", download: "M12 4v12M7 11l5 5 5-5M4 20h16",
  filter: "M3 5h18l-7 8v6l-4 2v-8z", calendar: "M4 6h16v14H4zM4 10h16M8 3v4M16 3v4", dots: "M12 5h.01M12 12h.01M12 19h.01", chevd: "M6 9l6 6 6-6", chevl: "M15 6l-6 6 6 6", chevr: "M9 6l6 6-6 6",
  edit: "M4 20h4L19 9l-4-4L4 16zM14 6l4 4", trash: "M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3", lock: "M6 11h12v9H6zM8 11V7a4 4 0 018 0v4",
  eye: "M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12zM12 15a3 3 0 100-6 3 3 0 000 6z", copy: "M8 8h12v12H8zM4 16V4h12",
  user: "M12 12a4 4 0 100-8 4 4 0 000 8zM4 21a8 8 0 0116 0", check: "M5 12l5 5 9-10", x: "M6 6l12 12M18 6L6 18",
  rows: "M4 6h16M4 12h16M4 18h16M2 6h.01", jump: "M12 4v16M6 14l6 6 6-6", state: "M4 12h16M12 4v16", logout: "M15 4h4v16h-4M10 8l-4 4 4 4M6 12h10",
  map: "M9 4L3 6v14l6-2 6 2 6-2V4l-6 2zM9 4v14M15 6v14", striplog: "M6 3v18M10 3h8v6h-8zM10 9h8v6h-8zM10 15h8v6h-8z",
  db: "M4 6c0-2 16-2 16 0v12c0 2-16 2-16 0zM4 6c0 2 16 2 16 0M4 12c0 2 16 2 16 0", spark: "M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8zM19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8z", alert: "M12 3l10 18H2zM12 10v5M12 18h.01",
};
export const Icon = ({ name, size = 16, style }) => html`<svg class="icon" viewBox="0 0 24 24" width=${size} height=${size} style=${style}><path d=${P[name] || P.file} /></svg>`;

// ------------------------------------------------------------------ components
export function Modal({ title, icon, onClose, children, footer, wide }) {
  useEffect(() => { const k = (e) => e.key === "Escape" && onClose?.(); addEventListener("keydown", k); return () => removeEventListener("keydown", k); }, [onClose]);
  return html`<div class="overlay" onMouseDown=${(e) => e.target === e.currentTarget && onClose?.()}>
    <div class=${"modal" + (wide ? " wide" : "")} role="dialog" aria-modal="true" aria-label=${title}>
      <div class="mh">${icon && html`<${Icon} name=${icon} />`}${title}</div>
      <div class="mb">${children}</div>
      ${footer && html`<div class="mf">${footer}</div>`}
    </div></div>`;
}

export function Menu({ trigger, items, left, label = "More actions" }) {
  const [open, setOpen] = useState(false);
  const ref = useRef();
  useEffect(() => {
    if (!open) return;
    const f = (e) => { if (ref.current && !ref.current.contains(e.target)) setOpen(false); };
    // C4: Escape closes the menu; arrow keys move between items
    const k = (e) => {
      if (e.key === "Escape") { setOpen(false); ref.current?.querySelector("button")?.focus(); }
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        const bs = [...(ref.current?.querySelectorAll(".menu button:not([disabled])") || [])];
        if (!bs.length) return; e.preventDefault();
        const i = bs.indexOf(document.activeElement);
        bs[(i + (e.key === "ArrowDown" ? 1 : -1) + bs.length) % bs.length].focus();
      }
    };
    document.addEventListener("mousedown", f); document.addEventListener("keydown", k);
    return () => { document.removeEventListener("mousedown", f); document.removeEventListener("keydown", k); };
  }, [open]);
  return html`<span class="menu-wrap" ref=${ref}>
    ${trigger ? trigger(() => setOpen(!open)) : html`<button class="iconbtn" aria-label=${label} title=${label} aria-haspopup="menu" aria-expanded=${open} onClick=${(e) => { e.stopPropagation(); setOpen(!open); }}><${Icon} name="dots" /></button>`}
    ${open && html`<div class=${"menu" + (left ? " left" : "")} role="menu" onClick=${(e) => e.stopPropagation()}>
      ${items.filter(Boolean).map((it, i) => it === "-" ? html`<hr key=${"hr" + i} />` :
        html`<button key=${it.label + i} role="menuitem" disabled=${it.disabled} title=${it.title || ""} onClick=${() => { setOpen(false); it.onClick(); }}>${it.icon && html`<${Icon} name=${it.icon} />`}${it.label}</button>`)}
    </div>`}</span>`;
}

export function Toasts() {
  const [list, setList] = useState([]);
  useEffect(() => bus.on((e) => {
    if (e.type !== "toast") return;
    setList((l) => [...l, e.toast]);
    setTimeout(() => setList((l) => l.filter((t) => t.id !== e.toast.id)), e.toast.kind === "error" ? 7000 : 4000);
  }), []);
  return html`<div class="toasts" aria-live="polite">${list.map((t) => html`<div class=${"toast " + t.kind}>
    <span class="ok"><${Icon} name=${t.kind === "error" ? "alert" : "check"} /></span><span class="spacer">${t.message}</span>
    <button class="iconbtn" aria-label="Dismiss" onClick=${() => setList((l) => l.filter((x) => x.id !== t.id))}><${Icon} name="x" size="14" /></button></div>`)}</div>`;
}

export function Pager({ page, size, total, onPage, onSize }) {
  const pages = Math.max(1, Math.ceil((total || 0) / size));
  return html`<span class="row">
    <span class="muted small">Show</span>
    <select aria-label="Rows per page" value=${size} onChange=${(e) => onSize(+e.target.value)}>${[10, 20, 50, 100].map((n) => html`<option key=${n} value=${n}>${n}</option>`)}</select>
    <span class="pager"><button class="iconbtn" aria-label="Previous page" disabled=${page <= 1} onClick=${() => onPage(page - 1)}><${Icon} name="chevl" /></button>
      ${page} / ${pages}<button class="iconbtn" aria-label="Next page" disabled=${page >= pages} onClick=${() => onPage(page + 1)}><${Icon} name="chevr" /></button></span></span>`;
}

export function Search({ value, onInput, placeholder = "Search" }) {
  return html`<span class="search"><${Icon} name="search" /><input type="search" placeholder=${placeholder} aria-label=${placeholder} value=${value} onInput=${(e) => onInput(e.target.value)} /></span>`;
}

export function PageHead({ crumbs = [], title, tabs, right }) {
  return html`<div class="page-head"><div>
    ${crumbs.length > 0 && html`<div class="crumbs">${crumbs.map((c, i) => html`${i > 0 && " / "}${c.href ? html`<a href=${"#" + c.href}>${c.label}</a>` : c.label}`)}</div>`}
    <div class="title">${title}</div></div>
    ${tabs && html`<div class="tabs">${tabs.map((t) => html`<a class=${t.active ? "active" : ""} href=${"#" + t.href}>${t.label}</a>`)}</div>`}
    ${right}</div>`;
}

export function Panel({ title = "PROPERTIES", open, onToggle, children }) {
  return html`<aside class=${"panel" + (open ? "" : " closed")} aria-label=${title}>${open && html`<h4>${title}</h4>${children}`}</aside>`;
}
export function Section({ title, children, initial = true }) {
  const [open, setOpen] = useState(initial);
  return html`<div class="sec"><div class="hd" onClick=${() => setOpen(!open)}><${Icon} name=${open ? "chevd" : "chevr"} size="14" />${title}</div>${open && html`<div class="bd">${children}</div>`}</div>`;
}

export function Field({ label, required, error, children }) {
  // The <label> wraps the control so it gets the label as its accessible name (the asterisk is hidden from it).
  return html`<div class=${"field" + (error ? " invalid" : "")}><label class="field-wrap"><span class="lbl">${label}${required && html`<span class="req" aria-hidden="true"> *</span>`}</span>${children}</label>${error && html`<span class="err" role="alert">${error}</span>`}</div>`;
}

/** Destructive delete: user must type the object's name/number (reference pattern). */
export function TypedDelete({ title, what, name, onClose, onConfirm }) {
  const [v, setV] = useState(""); const [busy, setBusy] = useState(false);
  const go = async () => { setBusy(true); try { await onConfirm(); onClose(); } catch (e) { toastError(e); setBusy(false); } };
  return html`<${Modal} title=${title} icon="trash" onClose=${onClose} footer=${html`
    <button class="btn text" onClick=${onClose}>Cancel</button>
    <button class="btn danger" disabled=${v !== name || busy} onClick=${go}>Delete</button>`}>
    <div>Are you sure you want to delete ${what} <b>${name}</b>? This cannot be undone.</div>
    <${Field} label=${html`Type <b>${name}</b> to confirm`}><input autofocus value=${v} onInput=${(e) => setV(e.target.value)} /></${Field}>
  </${Modal}>`;
}

export function Empty({ title, text, icon = "search" }) {
  return html`<div class="empty"><${Icon} name=${icon} size="40" /><div class="big">${title}</div>${text && html`<div>${text}</div>`}</div>`;
}

export function Loading() { return html`<div class="empty muted">Loading…</div>`; }
export function ErrorBox({ error }) { return html`<div class="errbox">${error?.message || "Something went wrong."}</div>`; }

export function sortBy(rows, key, dir) {
  const k = typeof key === "function" ? key : (r) => r[key];
  return [...rows].sort((a, b) => { const x = k(a) ?? "", y = k(b) ?? ""; return (x > y ? 1 : x < y ? -1 : 0) * (dir === "desc" ? -1 : 1); });
}
export function useSort(initial) {
  const [s, set] = useState({ key: initial, dir: "asc" });
  const th = (key, label, cls = "") => html`<th class=${cls} onClick=${() => set({ key, dir: s.key === key && s.dir === "asc" ? "desc" : "asc" })}>${label}${s.key === key ? (s.dir === "asc" ? " ▲" : " ▼") : ""}</th>`;
  return [s, th];
}

// OBS-049: list popup — "Please select from the following options", Search…, Value / Description columns
export function ListPicker({ value, options, onPick, disabled, label, placeholder }) {
  const [open, setOpen] = useState(false); const [q, setQ] = useState(""); const [act, setAct] = useState(0); const ref = useRef();
  useEffect(() => {
    if (!open) return;
    const f = (e) => { if (ref.current && !ref.current.contains(e.target)) setOpen(false); };
    document.addEventListener("mousedown", f); return () => document.removeEventListener("mousedown", f);
  }, [open]);
  const shown = options.filter((o) => !q || (o.value + " " + (o.description || "")).toLowerCase().includes(q.toLowerCase()));
  const close = () => { setOpen(false); setQ(""); ref.current?.querySelector(".picker")?.focus(); };
  const pick = (v) => { close(); onPick(v); };
  // C4 / OBS-049: type to filter, ↑↓ to move, Enter selects (first match by default), Escape closes
  const key = (e) => {
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(); }
    else if (e.key === "ArrowDown") { e.preventDefault(); setAct(Math.min(act + 1, shown.length - 1)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setAct(Math.max(act - 1, 0)); }
    else if (e.key === "Enter") { e.preventDefault(); if (shown[act]) pick(shown[act].value); }
  };
  const toggle = () => { setAct(Math.max(0, options.findIndex((o) => o.value === value))); setOpen(!open); };
  return html`<span class="menu-wrap listpick" ref=${ref}>
    <button type="button" class="picker" aria-label=${label} aria-haspopup="listbox" aria-expanded=${open} disabled=${disabled} onClick=${toggle}
      onKeyDown=${(e) => { if (!open && (e.key === "ArrowDown" || e.key === "Enter" || e.key === " ")) { e.preventDefault(); toggle(); } }}>
      <span class=${value ? "" : "muted"}>${value || placeholder || ""}</span><${Icon} name="chevd" size="14" /></button>
    ${open && html`<div class="menu left picker-pop" onKeyDown=${key}>
      <div class="small muted">Please select from the following options</div>
      <input type="search" autofocus placeholder="Search…" aria-label="Search options" value=${q} onInput=${(e) => { setQ(e.target.value); setAct(0); }} />
      <table class="grid small" role="listbox" aria-label=${label}><thead><tr><th>Value</th><th>Description</th></tr></thead><tbody>
        ${shown.map((o, i) => html`<tr key=${o.value} role="option" tabindex="0" aria-selected=${o.value === value}
          class=${(o.value === value ? "sel " : "") + (i === act ? "active" : "")} onMouseEnter=${() => setAct(i)} onClick=${() => pick(o.value)}><td>${o.value}</td><td>${o.description || ""}</td></tr>`)}
      </tbody></table>${!shown.length && html`<div class="small muted">No options match.</div>`}
      ${value && html`<button type="button" class="btn text" onClick=${() => pick("")}>Clear</button>`}</div>`}</span>`;
}

// OBS-016/048: dates typed as MM/DD/YYYY with a calendar icon; stored ISO (the server parses either)
export const isoToMdy = (v) => (/^\d{4}-\d{2}-\d{2}$/.test(v || "") ? `${v.slice(5, 7)}/${v.slice(8, 10)}/${v.slice(0, 4)}` : v || "");
export function DateInput({ value, onCommit, disabled, label }) {
  const [t, setT] = useState(isoToMdy(value)); const cal = useRef();
  useEffect(() => setT(isoToMdy(value)), [value]);
  const commit = (v) => { if (v !== isoToMdy(value)) onCommit(v); };
  return html`<span class="dateinput"><input type="text" placeholder="MM/DD/YYYY" aria-label=${label} disabled=${disabled} value=${t}
      onInput=${(e) => setT(e.target.value)} onBlur=${(e) => commit(e.target.value)} onKeyDown=${(e) => e.key === "Enter" && e.target.blur()} />
    <button type="button" class="iconbtn" aria-label=${"Pick " + label} disabled=${disabled} onClick=${() => { try { cal.current.showPicker(); } catch { cal.current.click(); } }}><${Icon} name="calendar" size="14" /></button>
    <input type="date" tabindex="-1" aria-hidden="true" class="sr-only" ref=${cal} value=${/^\d{4}-/.test(value || "") ? value : ""} onChange=${(e) => e.target.value && onCommit(e.target.value)} /></span>`;
}

// C24: bulk "Export selected" for list pages — a CSV built in the browser
export function downloadCsv(name, rows) {
  const q = (v) => `"${String(v ?? "").replace(/"/g, '""')}"`;
  const blob = new Blob([rows.map((r) => r.map(q).join(",")).join("\r\n") + "\r\n"], { type: "text/csv" });
  const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}

// Authenticated image (project thumbnails): fetched with the session header, shown from a blob URL
export function AuthImage({ path, alt, cls = "", version = "" }) {
  const [src, setSrc] = useState("");
  useEffect(() => {
    let url = "", live = true;
    fetch(`/api${path}`, { headers: session.token ? { Authorization: `Bearer ${session.token}` } : {} })
      .then((r) => (r.ok ? r.blob() : null)).then((b) => { if (b && live) { url = URL.createObjectURL(b); setSrc(url); } }).catch(() => {});
    return () => { live = false; if (url) URL.revokeObjectURL(url); };
  }, [path, version]);
  return src ? html`<img class=${cls} src=${src} alt=${alt} />` : html`<div class=${cls + " thumb-empty"} aria-hidden="true"></div>`;
}
