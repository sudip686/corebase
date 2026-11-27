// Reporting → Custom Reports: saved reports with filter formula, group-by + aggregates, preview, CSV/XLSX job, print.
import { html, useState, useEffect, api, useLoad, Loading, ErrorBox, Icon, PageHead, Empty, Menu, Field, TypedDelete, fmtDate, navigate, toast, toastError } from "../lib.js";
import { watchJob } from "./drillholes.js";

const FN = { count: "Count", sum: "Sum", avg: "Average", min: "Minimum", max: "Maximum", wavg: "Thickness-weighted average" };

export function ReportsList() {
  const ld = useLoad(() => api.get("/reports?size=100"), []);
  const [del, setDel] = useState(null);
  const items = ld.data?.items || [];
  return html`<div class="contents"><div class="toolbar"><span class="muted small">${items.length} reports</span><span class="spacer"></span>
      <button class="btn primary" onClick=${() => navigate("/reporting/reports/new")}><${Icon} name="plus" />New</button></div>
    <div class="card">${!ld.data ? html`<${Loading} />` : !items.length ? html`<${Empty} icon="chart" title="No Custom Reports Yet." text="Create a report to summarise header or table data across a project and download it as CSV or Excel." />`
      : html`<table class="grid"><thead><tr><th>Name</th><th>Project</th><th>Description</th><th>Created By</th><th>Modified On</th><th class="menu"></th></tr></thead><tbody>
        ${items.map((r) => html`<tr key=${r.id ?? r.code ?? r.value ?? r.name}><td><a href=${"#/reporting/reports/" + r.id}>${r.name}</a></td><td>${r.projectName}</td><td>${r.description}</td><td>${r.createdBy}</td><td>${fmtDate(r.modifiedOn)}</td>
          <td class="menu"><${Menu} items=${[{ label: "Open", icon: "edit", onClick: () => navigate("/reporting/reports/" + r.id) }, { label: "Delete", icon: "trash", disabled: !r.canEdit, onClick: () => setDel(r) }]} /></td></tr>`)}</tbody></table>`}</div>
    ${del && html`<${TypedDelete} title="Delete Report" what="report" name=${del.name} onClose=${() => setDel(null)} onConfirm=${() => api.del(`/reports/${del.id}`).then(() => { toast("Report deleted"); ld.reload(); })} />`}</div>`;
}

export function ReportEditor({ id }) {
  const isNew = id === "new";
  const ld = useLoad(() => (isNew ? Promise.resolve(null) : api.get(`/reports/${id}`)), [id]);
  const projects = useLoad(() => api.get("/projects?size=100"), []);
  const [d, setD] = useState(null); const [preview, setPreview] = useState(null); const [busy, setBusy] = useState(false);
  useEffect(() => { if (isNew) setD({ name: "", description: "", projectId: "", activityId: "", source: "header", columns: [], filter: "", groupBy: "", aggregates: [] }); else if (ld.data) setD({ ...ld.data }); }, [ld.data]);
  const proj = useLoad(() => (d?.projectId ? api.get(`/projects/${d.projectId}`) : Promise.resolve(null)), [d?.projectId]);
  useEffect(() => { if (d && !d.projectId && projects.data?.items[0]) setD((x) => ({ ...x, projectId: projects.data.items[0].id })); }, [projects.data, d?.projectId, !!d]);
  useEffect(() => { if (d && proj.data && !proj.data.activities.some((a) => a.id === d.activityId)) setD((x) => ({ ...x, activityId: proj.data.activities[0]?.id || "" })); }, [proj.data, !!d]);
  const meta = useLoad(() => (d?.projectId && d?.activityId ? api.get(`/reports/columns?projectId=${d.projectId}&activityId=${d.activityId}&source=${d.source}`) : Promise.resolve(null)), [d?.projectId, d?.activityId, d?.source]);
  useEffect(() => { if (!isNew && ld.data) api.get(`/reports/${id}/preview`).then(setPreview, () => {}); }, [ld.data]);
  if (ld.error) return html`<div class="page-body"><${ErrorBox} error=${ld.error} /></div>`;
  if (!d) return html`<${Loading} />`;
  const set = (p) => setD({ ...d, ...p });
  const cols = meta.data?.columns || [];
  const numeric = cols.filter((c) => c.type === "numeric");
  const save = async () => {
    setBusy(true);
    try { const r = isNew ? await api.post("/reports", d) : await api.put(`/reports/${id}`, d); toast("Report saved");
      if (isNew) navigate("/reporting/reports/" + r.id); else { ld.reload(); setPreview(await api.get(`/reports/${id}/preview`)); } }
    catch (e) { toastError(e); } finally { setBusy(false); }
  };
  const run = (format) => api.post(`/reports/${id}/run`, { format }).then((j) => watchJob(j, "Report"), toastError);
  const print = () => {
    const w = window.open("", "_blank"); if (!w || !preview) return;
    const esc = (v) => String(v ?? "").replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" })[c]);
    w.document.write(`<!DOCTYPE html><html><head><title>${esc(d.name)}</title><style>body{font-family:Arial;font-size:12px}table{border-collapse:collapse}td,th{border:1px solid #999;padding:3px 6px}th{background:#eee}</style></head><body><h2>${esc(d.name)}</h2><table><tr>${preview.columns.map((c) => `<th>${esc(c)}</th>`).join("")}</tr>${preview.rows.map((r) => `<tr>${r.map((v) => `<td>${esc(v)}</td>`).join("")}</tr>`).join("")}</table></body></html>`);
    w.document.close(); w.focus(); setTimeout(() => w.print(), 300);
  };
  const setAgg = (i, p) => set({ aggregates: d.aggregates.map((a, j) => (j === i ? { ...a, ...p } : a)) });
  return html`<div class="page-body">
    <${PageHead} crumbs=${[{ label: "Reporting", href: "/reporting" }, { label: "Custom Reports", href: "/reporting?tab=custom" }, { label: d.name || "New Report" }]} title=${d.name || "New Report"}
      right=${html`<div class="row" style="margin-left:auto">${!isNew && html`<button class="btn" onClick=${print} disabled=${!preview}><${Icon} name="file" />Print / PDF</button>
        <button class="btn" onClick=${() => run("csv")}><${Icon} name="download" />CSV</button><button class="btn" onClick=${() => run("xlsx")}><${Icon} name="download" />Excel</button>`}
        <button class="btn primary" disabled=${!d.name.trim() || busy || (ld.data && !ld.data.canEdit)} onClick=${save}>${busy ? "Saving…" : "Save"}</button></div>`} />
    <div class="editor"><div class="card"><div class="card-body">
      <${Field} label="Name" required><input value=${d.name} onInput=${(e) => set({ name: e.target.value })} /></${Field}>
      <${Field} label="Description"><textarea rows="2" value=${d.description} onInput=${(e) => set({ description: e.target.value })} /></${Field}>
      <${Field} label="Project" required><select value=${d.projectId} onChange=${(e) => set({ projectId: e.target.value, activityId: "", columns: [], groupBy: "", aggregates: [] })}>${(projects.data?.items || []).map((p) => html`<option key=${p.id} value=${p.id}>${p.name}</option>`)}</select></${Field}>
      <${Field} label="Activity" required><select value=${d.activityId} onChange=${(e) => set({ activityId: e.target.value, columns: [], groupBy: "", aggregates: [] })}>${(proj.data?.activities || []).map((a) => html`<option key=${a.id} value=${a.id}>${a.name}</option>`)}</select></${Field}>
      <${Field} label="Data"><select value=${d.source} onChange=${(e) => set({ source: e.target.value, columns: [], groupBy: "", aggregates: [], filter: "" })}><option value="header">Header (one row per drill hole)</option>
        ${(meta.data?.tables || []).map((t) => html`<option key=${t.id} value=${t.id}>Table: ${t.name}</option>`)}</select></${Field}>
      <${Field} label="Filter (formula, optional)"><textarea rows="2" style="font-family:monospace" value=${d.filter} placeholder="{Thickness} >= 1 and {Lithology} = 'BAS'" onInput=${(e) => set({ filter: e.target.value })} /></${Field}>
      <div class="small muted">Inputs: ${cols.map((c) => `{${c.name}}`).join(" ")}</div>
    </div></div>
    <div class="card"><div class="card-body">
      <${Field} label="Group by (optional)"><select value=${d.groupBy} onChange=${(e) => set({ groupBy: e.target.value })}><option value="">No grouping — list rows</option>${cols.map((c) => html`<option key=${c.key} value=${c.key}>${c.name}</option>`)}</select></${Field}>
      ${d.groupBy ? html`<div class="section-title">Aggregates</div>${d.aggregates.map((a, i) => html`<div class="row">
          <select aria-label="Function" value=${a.fn} onChange=${(e) => setAgg(i, { fn: e.target.value })}>${Object.entries(FN).map(([k, v]) => html`<option key=${k} value=${k}>${v}</option>`)}</select>
          <select aria-label="Column" value=${a.key} onChange=${(e) => setAgg(i, { key: e.target.value })}>${numeric.map((c) => html`<option key=${c.key} value=${c.key}>${c.name}</option>`)}</select>
          <button class="iconbtn" aria-label="Remove" onClick=${() => set({ aggregates: d.aggregates.filter((_, j) => j !== i) })}><${Icon} name="x" /></button></div>`)}
        <div><button class="btn text" disabled=${!numeric.length} onClick=${() => set({ aggregates: [...d.aggregates, { fn: "sum", key: numeric[0]?.key }] })}><${Icon} name="plus" />Add aggregate</button></div>`
      : html`<div class="section-title">Columns</div><div style="columns:2">${cols.map((c) => html`<label class="check"><input type="checkbox" checked=${!d.columns.length || d.columns.includes(c.key)}
          onChange=${(e) => { const cur = d.columns.length ? d.columns : cols.map((x) => x.key); set({ columns: e.target.checked ? [...cur, c.key] : cur.filter((x) => x !== c.key) }); }} />${c.name}</label>`)}</div>`}
    </div></div></div>
    ${!isNew && html`<div class="card"><div class="card-title">Preview${preview ? ` (${Math.min(preview.total, 200)} of ${preview.total} rows)` : ""}</div><div class="card-body" style="overflow:auto">
      ${!preview ? html`<${Loading} />` : !preview.rows.length ? html`<div class="muted">No rows match.</div>`
        : html`<table class="grid"><thead><tr>${preview.columns.map((c) => html`<th>${c}</th>`)}</tr></thead><tbody>${preview.rows.map((r) => html`<tr key=${r.id ?? r.code ?? r.value ?? r.name}>${r.map((v) => html`<td>${v === true ? "Yes" : v === false ? "No" : v ?? ""}</td>`)}</tr>`)}</tbody></table>`}</div></div>`}
    ${isNew && html`<div class="small muted">Save the report to preview and download it.</div>`}
  </div>`;
}
