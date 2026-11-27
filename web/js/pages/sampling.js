// Sampling: Site Settings → Sampling, project Sample Dispatch, dispatch detail (samples, certificates, results,
// status changes, release), hole Assay Results sheet and QAQC charts.
import { html, useState, useRef, api, useLoad, Loading, ErrorBox, Icon, Pager, Search, PageHead, Empty, Menu, Modal, Field,
  TypedDelete, fmtDate, fmtDateTime, navigate, toast, toastError, session, download, downloadFile } from "../lib.js";

const STATUS_LABEL = { imported: "Imported", passed: "Passed", warning: "Warning", failed: "Failed", accepted_with_failure: "Accepted with failure", undefined: "Undefined" };
const STATUS_COLOUR = { passed: "var(--c-success)", warning: "var(--c-warning)", failed: "var(--c-error)", accepted_with_failure: "var(--c-admin)", imported: "var(--c-text-3)", undefined: "var(--c-text-3)" };
const TYPE_LABEL = { ORIG: "Original", FDUP: "Field duplicate", STD: "Standard", BLK: "Blank" };
const Dot = ({ s }) => html`<span title=${STATUS_LABEL[s]} style=${`display:inline-block;width:9px;height:9px;border-radius:50%;background:${STATUS_COLOUR[s]};margin-right:4px`}></span>`;

// ================================================================ Site Settings → Sampling
function AnalyteModal({ a, onClose, onDone }) {
  const [d, setD] = useState(a || { code: "", name: "", unit: "ppm", lowerDl: "", upperDl: "" });
  const go = () => (a ? api.put(`/config/analytes/${a.id}`, d) : api.post("/config/analytes", d)).then(() => { onDone(); onClose(); }, toastError);
  return html`<${Modal} title=${a ? "Edit Analyte" : "New Analyte"} icon="db" onClose=${onClose} footer=${html`<button class="btn text" onClick=${onClose}>Cancel</button><button class="btn primary" disabled=${!d.code || !d.unit} onClick=${go}>Save</button>`}>
    <div class="row"><${Field} label="Code" required><input value=${d.code} onInput=${(e) => setD({ ...d, code: e.target.value })} /></${Field}><${Field} label="Name"><input value=${d.name} onInput=${(e) => setD({ ...d, name: e.target.value })} /></${Field}></div>
    <div class="row"><${Field} label="Unit of Measure" required><input value=${d.unit} onInput=${(e) => setD({ ...d, unit: e.target.value })} /></${Field}>
      <${Field} label="Lower detection limit"><input inputmode="decimal" value=${d.lowerDl} onInput=${(e) => setD({ ...d, lowerDl: e.target.value })} /></${Field}>
      <${Field} label="Upper detection limit"><input inputmode="decimal" value=${d.upperDl} onInput=${(e) => setD({ ...d, upperDl: e.target.value })} /></${Field}></div>
  </${Modal}>`;
}

function ServiceModal({ s, analytes, onClose, onDone }) {
  const [d, setD] = useState(s || { code: "", laboratory: "", serviceType: "analysis", description: "", analyteIds: [] });
  const go = () => (s ? api.put(`/config/lab-services/${s.id}`, d) : api.post("/config/lab-services", d)).then(() => { onDone(); onClose(); }, toastError);
  return html`<${Modal} title=${s ? "Edit Lab Service" : "New Lab Service"} icon="db" onClose=${onClose} footer=${html`<button class="btn text" onClick=${onClose}>Cancel</button><button class="btn primary" disabled=${!d.code} onClick=${go}>Save</button>`}>
    <div class="row"><${Field} label="Code" required><input value=${d.code} onInput=${(e) => setD({ ...d, code: e.target.value })} /></${Field}><${Field} label="Laboratory"><input value=${d.laboratory} onInput=${(e) => setD({ ...d, laboratory: e.target.value })} /></${Field}></div>
    <${Field} label="Service Type" required><select value=${d.serviceType} onChange=${(e) => setD({ ...d, serviceType: e.target.value })}><option value="prep">Sample Prep</option><option value="analysis">Sample Analysis</option></select></${Field}>
    <${Field} label="Description"><input value=${d.description} onInput=${(e) => setD({ ...d, description: e.target.value })} /></${Field}>
    ${d.serviceType === "analysis" && html`<${Field} label="Method Details — analytes">${analytes.map((a) => html`<label class="check"><input type="checkbox" checked=${d.analyteIds.includes(a.id)}
      onChange=${(e) => setD({ ...d, analyteIds: e.target.checked ? [...d.analyteIds, a.id] : d.analyteIds.filter((x) => x !== a.id) })} />${a.code} (${a.unit})</label>`)}</${Field}>`}
  </${Modal}>`;
}

function CrmModal({ c, analytes, onClose, onDone }) {
  const [d, setD] = useState(c || { code: "", kind: "standard", supplier: "", certified: {} });
  const setCert = (aid, k, v) => setD({ ...d, certified: { ...d.certified, [aid]: { ...(d.certified[aid] || {}), [k]: v } } });
  const go = () => (c ? api.put(`/config/crms/${c.id}`, d) : api.post("/config/crms", d)).then(() => { onDone(); onClose(); }, toastError);
  return html`<${Modal} title=${c ? "Edit Reference Material" : "New Reference Material"} icon="db" wide onClose=${onClose} footer=${html`<button class="btn text" onClick=${onClose}>Cancel</button><button class="btn primary" disabled=${!d.code} onClick=${go}>Save</button>`}>
    <div class="row"><${Field} label="Code" required><input value=${d.code} onInput=${(e) => setD({ ...d, code: e.target.value })} /></${Field}>
      <${Field} label="Type"><select value=${d.kind} onChange=${(e) => setD({ ...d, kind: e.target.value })}><option value="standard">Standard</option><option value="blank">Blank</option></select></${Field}>
      <${Field} label="Supplier"><input value=${d.supplier} onInput=${(e) => setD({ ...d, supplier: e.target.value })} /></${Field}></div>
    ${d.kind === "standard" && html`<div class="section-title">Certified Results</div><table class="deflist"><thead><tr><th>Analyte</th><th>Expected value</th><th>Standard deviation</th></tr></thead><tbody>
      ${analytes.map((a) => html`<tr key=${a.id ?? a.code ?? a.value ?? a.name}><td>${a.code} (${a.unit})</td><td><input class="n" inputmode="decimal" value=${d.certified[a.id]?.expected || ""} onInput=${(e) => setCert(a.id, "expected", e.target.value)} /></td>
        <td><input class="n" inputmode="decimal" value=${d.certified[a.id]?.sd || ""} onInput=${(e) => setCert(a.id, "sd", e.target.value)} /></td></tr>`)}</tbody></table>
      <div class="small muted">Pass within ±2 SD, warning within ±3 SD, otherwise failed.</div>`}
    ${d.kind === "blank" && html`<div class="small muted">Blanks pass at ≤ 5 × the analyte's lower detection limit, warning at ≤ 10 ×.</div>`}
  </${Modal}>`;
}

function WorkflowModal({ w, services, onClose, onDone }) {
  const [d, setD] = useState(w || { name: "", description: "", serviceIds: [], headerId: "" });
  const headers = useLoad(() => api.get("/config/headers"), []);
  const go = () => (w ? api.put(`/config/workflows/${w.id}`, d) : api.post("/config/workflows", d)).then(() => { onDone(); onClose(); }, toastError);
  const pick = (type) => services.filter((s) => s.serviceType === type).map((s) => html`<label class="check"><input type="checkbox" checked=${d.serviceIds.includes(s.id)}
    onChange=${(e) => setD({ ...d, serviceIds: e.target.checked ? [...d.serviceIds, s.id] : d.serviceIds.filter((x) => x !== s.id) })} />${s.code}<span class="muted small">${s.description}</span></label>`);
  return html`<${Modal} title=${w ? "Edit Analysis Workflow" : "Create Workflow"} icon="db" onClose=${onClose} footer=${html`<button class="btn text" onClick=${onClose}>Cancel</button><button class="btn primary" disabled=${!d.name} onClick=${go}>${w ? "Save Packages" : "Create Workflow"}</button>`}>
    <${Field} label="Name" required><input value=${d.name} onInput=${(e) => setD({ ...d, name: e.target.value })} /></${Field}>
    <${Field} label="Description"><input value=${d.description} onInput=${(e) => setD({ ...d, description: e.target.value })} /></${Field}>
    <${Field} label="Dispatch Header"><select value=${d.headerId || ""} onChange=${(e) => setD({ ...d, headerId: e.target.value })}><option value="">None</option>${(headers.data?.items || []).map((h) => html`<option key=${h.id} value=${h.id}>${h.name}</option>`)}</select>
      <span class="small muted">Fields filled in for each dispatch (client, instructions…). Build headers in Site Settings → Logging → Headers.</span></${Field}>
    <${Field} label="Sample Prep">${pick("prep")}</${Field}><${Field} label="Sample Analysis">${pick("analysis")}</${Field}>
  </${Modal}>`;
}

export function SamplingSettings({ tab = "analytes" }) {
  const ld = useLoad(() => api.get("/sampling/config"), []);
  const [modal, setModal] = useState(null);
  const tabs = [["analytes", "Analytes & Units"], ["services", "Lab Services"], ["crms", "Reference Material"], ["workflows", "Analysis Workflows"]];
  if (ld.error) return html`<div class="page-body"><${ErrorBox} error=${ld.error} /></div>`;
  if (!ld.data) return html`<${Loading} />`;
  const { analytes, services, crms, workflows } = ld.data;
  const code = (id) => analytes.find((a) => a.id === id)?.code || "?";
  const del = (kind, x) => setModal({ del: { kind, x } });
  const menu = (kind, x, edit) => html`<${Menu} items=${[{ label: "Edit", icon: "edit", onClick: edit }, { label: "Delete", icon: "trash", onClick: () => del(kind, x) }]} />`;
  const body = {
    analytes: html`<table class="grid"><thead><tr><th>Code</th><th>Name</th><th>Unit</th><th>Lower detection limit</th><th>Upper detection limit</th><th class="menu"></th></tr></thead><tbody>
      ${analytes.map((a) => html`<tr key=${a.id ?? a.code ?? a.value ?? a.name}><td>${a.code}</td><td>${a.name}</td><td>${a.unit}</td><td>${a.lowerDl}</td><td>${a.upperDl}</td><td class="menu">${menu("analytes", { ...a, name: a.code }, () => setModal({ analyte: a }))}</td></tr>`)}</tbody></table>`,
    services: html`<table class="grid"><thead><tr><th>Code</th><th>Laboratory</th><th>Service Type</th><th>Description</th><th>Analytes</th><th class="menu"></th></tr></thead><tbody>
      ${services.map((s) => html`<tr key=${s.id ?? s.code ?? s.value ?? s.name}><td>${s.code}</td><td>${s.laboratory}</td><td>${s.serviceType === "prep" ? "Sample Prep" : "Sample Analysis"}</td><td>${s.description}</td><td>${s.analyteIds.map(code).join(", ")}</td>
        <td class="menu">${menu("lab-services", { ...s, name: s.code }, () => setModal({ service: s }))}</td></tr>`)}</tbody></table>`,
    crms: html`<table class="grid"><thead><tr><th>Code</th><th>Type</th><th>Supplier</th><th>Certified Results</th><th class="menu"></th></tr></thead><tbody>
      ${crms.map((c) => html`<tr key=${c.id ?? c.code ?? c.value ?? c.name}><td>${c.code}</td><td>${c.kind === "blank" ? "Blank" : "Standard"}</td><td>${c.supplier}</td>
        <td class="small">${Object.entries(c.certified).map(([a, v]) => `${code(a)} ${v.expected} ± ${v.sd}`).join(" · ")}</td><td class="menu">${menu("crms", { ...c, name: c.code }, () => setModal({ crm: c }))}</td></tr>`)}</tbody></table>`,
    workflows: html`<table class="grid"><thead><tr><th>Name</th><th>Description</th><th>Packages</th><th>Modified On</th><th class="menu"></th></tr></thead><tbody>
      ${workflows.map((w) => html`<tr key=${w.id ?? w.code ?? w.value ?? w.name}><td>${w.name}</td><td>${w.description}</td><td>${w.serviceIds.map((s) => services.find((x) => x.id === s)?.code).filter(Boolean).join(", ")}</td><td>${fmtDate(w.modifiedOn)}</td>
        <td class="menu">${menu("workflows", w, () => setModal({ workflow: w }))}</td></tr>`)}</tbody></table>`,
  }[tab];
  const newOf = { analytes: { analyte: null }, services: { service: null }, crms: { crm: null }, workflows: { workflow: null } }[tab];
  return html`<div class="page-body">
    <${PageHead} crumbs=${[{ label: "Site Settings", href: "/configuration" }, { label: "Sampling" }]} title="Sampling" tabs=${tabs.map(([k, l]) => ({ label: l, href: `/configuration/sampling?tab=${k}`, active: k === tab }))} />
    <div class="toolbar"><span class="spacer"></span><button class="btn primary" onClick=${() => setModal({ ...newOf, isNew: true })}><${Icon} name="plus" />New</button></div>
    <div class="card">${body}</div>
    ${modal && "analyte" in modal && html`<${AnalyteModal} a=${modal.analyte} onClose=${() => setModal(null)} onDone=${ld.reload} />`}
    ${modal && "service" in modal && html`<${ServiceModal} s=${modal.service} analytes=${analytes} onClose=${() => setModal(null)} onDone=${ld.reload} />`}
    ${modal && "crm" in modal && html`<${CrmModal} c=${modal.crm} analytes=${analytes} onClose=${() => setModal(null)} onDone=${ld.reload} />`}
    ${modal && "workflow" in modal && html`<${WorkflowModal} w=${modal.workflow} services=${services} onClose=${() => setModal(null)} onDone=${ld.reload} />`}
    ${modal?.del && html`<${TypedDelete} title="Delete" what="item" name=${modal.del.x.name} onClose=${() => setModal(null)}
      onConfirm=${() => api.del(`/config/${modal.del.kind}/${modal.del.x.id}`).then(() => { toast("Deleted"); ld.reload(); })} />`}
  </div>`;
}

// ================================================================ dispatch header fields
function HeaderInputs({ header, values, issues = [], lists = {}, disabled, onChange, onCommit }) {
  if (!header) return null;
  const err = (id) => issues.filter((i) => i.field === id).map((i) => i.message).join(" · ");
  return html`<div class="form-grid">${header.fields.filter((f) => f.type !== "file").map((f) => {
    const v = values[f.id] ?? ""; const set = (x) => onChange({ ...values, [f.id]: x });
    const input = f.type === "list" ? html`<select disabled=${disabled} value=${v} onChange=${(e) => { set(e.target.value); onCommit?.({ [f.id]: e.target.value }); }}><option value="">${f.name}</option>${(lists[f.list_id] || []).map((o) => html`<option key=${o.value} value=${o.value}>${o.value}${o.description ? " – " + o.description : ""}</option>`)}</select>`
      : f.type === "checkbox" ? html`<input type="checkbox" disabled=${disabled} checked=${!!v} onChange=${(e) => { set(e.target.checked); onCommit?.({ [f.id]: e.target.checked }); }} />`
      : html`<input type=${f.type === "date" ? "date" : "text"} disabled=${disabled} value=${v} onInput=${(e) => set(e.target.value)} onBlur=${(e) => onCommit?.({ [f.id]: e.target.value })} />`;
    return html`<${Field} label=${f.name} required=${f.required} error=${err(f.id)}>${input}</${Field}>`; })}</div>`;
}

function useListOptions(header) {
  const ids = (header?.fields || []).filter((f) => f.list_id).map((f) => f.list_id).join(",");
  const ld = useLoad(() => (ids ? Promise.all(ids.split(",").map((id) => api.get(`/config/lists/${id}`).catch(() => null))) : Promise.resolve([])), [ids]);
  return Object.fromEntries((ld.data || []).filter(Boolean).map((l) => [l.id, l.values.filter((v) => v.active)]));
}

// ================================================================ project → Sample Dispatch
function NewDispatch({ projectId, onClose }) {
  const cfg = useLoad(() => api.get("/sampling/config"), []);
  const holes = useLoad(() => api.get(`/projects/${projectId}/samples`), [projectId]);
  const [wf, setWf] = useState(""); const [lab, setLab] = useState(""); const [sel, setSel] = useState(null); const [busy, setBusy] = useState(false); const [hv, setHv] = useState({});
  const workflow = (cfg.data?.workflows || []).find((w) => w.id === wf) || cfg.data?.workflows[0];
  const lists = useListOptions(workflow?.header);
  const eligible = (holes.data?.items || []).filter((s) => !s.dispatched);
  const byHole = {}; eligible.forEach((s) => { (byHole[s.holeId] ||= { holeNumber: s.holeNumber, n: 0 }).n++; });
  const chosen = sel ?? Object.keys(byHole);
  const go = async () => { setBusy(true); try { const d = await api.post(`/projects/${projectId}/dispatches`, { workflowId: wf || cfg.data.workflows[0].id, laboratory: lab, holeIds: chosen, headerValues: hv }); onClose(); navigate(`/dispatches/${d.id}`); } catch (e) { toastError(e); setBusy(false); } };
  return html`<${Modal} title="New Sample Dispatch" icon="db" onClose=${onClose} footer=${html`<button class="btn text" onClick=${onClose}>Cancel</button><button class="btn primary" disabled=${busy || !chosen.length || !cfg.data?.workflows.length} onClick=${go}>Save</button>`}>
    <${Field} label="Analysis Workflow" required><select value=${wf} onChange=${(e) => setWf(e.target.value)}>${(cfg.data?.workflows || []).map((w) => html`<option key=${w.id} value=${w.id}>${w.name}</option>`)}</select></${Field}>
    <${Field} label="Laboratory"><input value=${lab} onInput=${(e) => setLab(e.target.value)} placeholder="Laboratory name" /></${Field}>
    ${workflow?.header && html`<div class="section-title">${workflow.header.name}</div><${HeaderInputs} header=${workflow.header} values=${hv} lists=${lists} onChange=${setHv} />`}
    <${Field} label="Drill holes with samples to dispatch">${Object.entries(byHole).map(([id, h]) => html`<label class="check"><input type="checkbox" checked=${chosen.includes(id)}
      onChange=${(e) => setSel(e.target.checked ? [...chosen, id] : chosen.filter((x) => x !== id))} />${h.holeNumber}<span class="muted small">${h.n} samples</span></label>`)}
      ${holes.data && !eligible.length && html`<span class="muted small">No undispatched samples.</span>`}</${Field}>
    <div class="small muted">The dispatch is saved as a Draft. Review the samples, then click Dispatch.</div>
  </${Modal}>`;
}

export function DispatchList({ projectId }) {
  const [q, setQ] = useState(""); const [page, setPage] = useState(1); const [size, setSize] = useState(20); const [modal, setModal] = useState(false);
  const ld = useLoad(() => api.get(`/projects/${projectId}/dispatches?q=${encodeURIComponent(q)}&page=${page}&size=${size}`), [projectId, q, page, size]);
  const items = ld.data?.items || [];
  return html`<div class="contents"><div class="toolbar"><${Pager} page=${page} size=${size} total=${ld.data?.total || 0} onPage=${setPage} onSize=${setSize} /><span class="spacer"></span><${Search} value=${q} onInput=${setQ} />
      <span title=${ld.data?.reason || ""}><button class="btn primary" disabled=${!ld.data?.canCreate} onClick=${() => setModal(true)}><${Icon} name="plus" />New</button></span></div>
    <div class="card">${!ld.data ? html`<${Loading} />` : !items.length ? html`<${Empty} title="No Sample Dispatches Matched Your Search." text="There are no results for the search." />`
      : html`<table class="grid"><thead><tr><th>Dispatch</th><th>Workflow</th><th>Laboratory</th><th>Samples</th><th>Status</th><th>Created On</th></tr></thead><tbody>
        ${items.map((d) => html`<tr key=${d.id ?? d.code ?? d.value ?? d.name}><td><a href=${"#/dispatches/" + d.id}>${d.number}</a></td><td>${d.workflowName}</td><td>${d.laboratory}</td><td>${d.sampleCount}</td>
          <td><span class="badge" style=${d.status === "draft" ? "" : "background:var(--c-primary)"}>${{ draft: "DRAFT", dispatched: "DISPATCHED", results: "RESULTS" }[d.status]}</span>${d.releasedOn ? html` <span class="badge" style="background:var(--c-success)">RELEASED</span>` : ""}</td>
          <td>${fmtDate(d.createdOn)}</td></tr>`)}</tbody></table>`}</div>
    ${ld.data && !ld.data.canCreate && html`<div class="small muted">${ld.data.reason}</div>`}
    ${modal && html`<${NewDispatch} projectId=${projectId} onClose=${() => { setModal(false); ld.reload(); }} />`}</div>`;
}

function CertificateUpload({ dispatch, onDone }) {
  const input = useRef(); const [busy, setBusy] = useState(false);
  const up = async (f) => {
    const fd = new FormData(); fd.append("file", f); setBusy(true); input.current.value = "";
    try { const r = await api.post(`/dispatches/${dispatch.id}/certificates`, fd);
      toast(`Certificate v${r.version}: ${r.results} results` + (r.unknownSamples.length ? ` · ${r.unknownSamples.length} unknown sample IDs (${r.unknownSamples.slice(0, 5).join(", ")})` : ""), r.unknownSamples.length ? "error" : "ok");
      onDone(r.dispatch); } catch (e) { toastError(e); } finally { setBusy(false); }
  };
  return html`<button class="btn outline" disabled=${busy} onClick=${() => input.current.click()}><${Icon} name="upload" />${busy ? "Importing…" : "Import Certificate"}</button><input type="file" accept=".csv,.xlsx" hidden ref=${input} onChange=${(e) => e.target.files[0] && up(e.target.files[0])} />`;
}

function StatusModal({ results, onClose, onApply }) {
  const [s, setS] = useState("passed"); const [reason, setReason] = useState("");
  return html`<${Modal} title="Change Status" icon="state" onClose=${onClose} footer=${html`<button class="btn text" onClick=${onClose}>Cancel</button><button class="btn primary" disabled=${!reason.trim()} onClick=${() => { onApply(s, reason); onClose(); }}>Change</button>`}>
    <div>${results.length} result(s) selected</div>
    <${Field} label="Status"><select value=${s} onChange=${(e) => setS(e.target.value)}>${Object.entries(STATUS_LABEL).map(([k, v]) => html`<option key=${k} value=${k}>${v}</option>`)}</select></${Field}>
    <${Field} label="Reason" required><textarea rows="2" value=${reason} onInput=${(e) => setReason(e.target.value)} /></${Field}>
  </${Modal}>`;
}

export function DispatchPage({ id, tab = "samples", user }) {
  const ld = useLoad(() => api.get(`/dispatches/${id}`), [id]);
  const [sel, setSel] = useState([]); const [modal, setModal] = useState(null); const [hv, setHv] = useState(null);
  const lists = useListOptions(ld.data?.header);
  if (ld.error) return html`<div class="page-body"><${ErrorBox} error=${ld.error} /></div>`;
  if (!ld.data) return html`<${Loading} />`;
  const d = ld.data;
  const commitHeader = (vals) => api.patch(`/dispatches/${d.id}/header`, { values: vals }).then((r) => { ld.setData(r); setHv(null); }, toastError);
  const act = (p) => p.then((r) => ld.setData(r.dispatch || r), toastError);
  const dl = () => download(`/api/dispatches/${d.id}/submittal.csv`);
  const res = {}; d.results.forEach((r) => { res[`${r.sampleId}|${r.analyteId}`] = r; });
  const tabs = [["samples", "Samples"], ["results", "Results"], ["certificates", "Certificates"]];
  const toggle = (rid) => setSel(sel.includes(rid) ? sel.filter((x) => x !== rid) : [...sel, rid]);
  return html`<div class="page-body">
    <${PageHead} crumbs=${[{ label: "Projects", href: "/projects" }, { label: "Sample Dispatch", href: `/projects/${d.projectId}/drillhole?tab=dispatch` }, { label: d.number }]}
      title=${html`${d.number} <span class="badge" style=${d.status === "draft" ? "" : "background:var(--c-primary)"}>${d.status.toUpperCase()}</span>${d.releasedOn ? html` <span class="badge" style="background:var(--c-success)">RELEASED</span>` : ""}`}
      tabs=${tabs.map(([k, l]) => ({ label: l, href: `/dispatches/${id}?tab=${k}`, active: tab === k }))} />
    <div class="toolbar"><span class="muted small">${d.workflowName} · ${d.laboratory || "No laboratory"} · ${d.sampleCount} samples · created ${fmtDateTime(d.createdOn)} by ${d.createdBy}</span><span class="spacer"></span>
      <button class="btn" onClick=${dl}><${Icon} name="download" />Submittal</button>
      ${d.status === "draft" && html`<button class="btn" onClick=${() => setModal("delete")}><${Icon} name="trash" />Delete</button><button class="btn primary" onClick=${() => act(api.post(`/dispatches/${d.id}/dispatch`))}>Dispatch</button>`}
      ${d.status !== "draft" && html`<${CertificateUpload} dispatch=${d} onDone=${(x) => ld.setData(x)} />`}
      ${d.results.length > 0 && user.isAdmin && html`<button class="btn primary" onClick=${() => api.post(`/dispatches/${d.id}/release`).then((r) => { ld.setData(r.dispatch); toast(`Released ${r.released} result(s)` + (r.held ? `, ${r.held} failed result(s) held` : "")); }, toastError)}>Release Results</button>`}</div>
    ${d.header && html`<div class="card"><div class="card-title">${d.header.name}</div><div class="card-body">
      <${HeaderInputs} header=${d.header} values=${hv || d.headerValues} issues=${d.headerIssues} lists=${lists} disabled=${d.status !== "draft"} onChange=${setHv} onCommit=${commitHeader} /></div></div>`}
    ${tab === "samples" && html`<div class="card"><table class="grid"><thead><tr><th>Sample ID</th><th>Type</th><th>CRM Code</th><th>Parent</th><th>Hole</th><th>From</th><th>To</th></tr></thead><tbody>
      ${d.samples.map((s) => html`<tr key=${s.id ?? s.code ?? s.value ?? s.name}><td>${s.sampleId}</td><td>${TYPE_LABEL[s.type] || s.type}</td><td>${s.crm}</td><td>${s.parent}</td><td><a href=${"#/holes/" + s.holeId}>${s.holeNumber}</a></td><td class="num">${s.from}</td><td class="num">${s.to}</td></tr>`)}</tbody></table></div>`}
    ${tab === "results" && html`${sel.length > 0 && html`<div class="bulkbar">${sel.length} selected<button class="btn" onClick=${() => setModal("status")}><${Icon} name="state" />Change Status</button></div>`}
      <div class="card" style="overflow:auto">${!d.results.length ? html`<${Empty} title="No results yet." text=${d.status === "draft" ? "Dispatch the samples, then import the lab certificate." : "Import the lab certificate (.csv with a Sample ID column and one column per analyte)."} />`
      : html`<table class="grid"><thead><tr><th>Sample ID</th><th>Type</th>${d.analytes.map((a) => html`<th class="num">${a.code} (${a.unit})</th>`)}</tr></thead><tbody>
        ${d.samples.map((s) => html`<tr key=${s.id ?? s.code ?? s.value ?? s.name}><td>${s.sampleId}</td><td>${TYPE_LABEL[s.type] || s.type}${s.crm ? ` · ${s.crm}` : ""}</td>
          ${d.analytes.map((a) => { const r = res[`${s.sampleId}|${a.id}`]; return html`<td class="num" style=${sel.includes(r?.id) ? "background:var(--c-primary-l)" : ""}
            onClick=${() => r && toggle(r.id)} title=${r ? `${STATUS_LABEL[r.status]}${r.reason ? " — " + r.reason : ""}${r.released ? " · released" : ""}` : ""}>${r ? html`<${Dot} s=${r.status} />${r.raw}` : ""}</td>`; })}</tr>`)}</tbody></table>`}</div>
      <div class="small muted">Click result cells to select them. Hover a cell to see its status and reason. Failed results are held back on release unless accepted.</div>`}
    ${tab === "certificates" && html`<div class="card">${!d.certificates.length ? html`<${Empty} title="No certificates yet." />` : html`<table class="grid"><thead><tr><th>Version</th><th>File</th><th>Imported</th><th>By</th></tr></thead><tbody>
      ${d.certificates.map((c) => html`<tr key=${c.id ?? c.code ?? c.value ?? c.name}><td>v${c.version}${c === d.certificates[0] ? " (current)" : ""}</td><td><a onClick=${() => downloadFile(c.fileId)}>${c.filename}</a></td><td>${fmtDateTime(c.createdOn)}</td><td>${c.createdBy}</td></tr>`)}</tbody></table>`}</div>`}
    ${modal === "status" && html`<${StatusModal} results=${sel} onClose=${() => setModal(null)} onApply=${(s, reason) => act(api.post(`/dispatches/${d.id}/results/status`, { resultIds: sel, status: s, reason })).then(() => setSel([]))} />`}
    ${modal === "delete" && html`<${TypedDelete} title="Delete Sample Dispatch" what="dispatch" name=${d.number} onClose=${() => setModal(null)} onConfirm=${() => api.del(`/dispatches/${d.id}`).then(() => navigate(`/projects/${d.projectId}/drillhole?tab=dispatch`))} />`}
  </div>`;
}

// ================================================================ hole → Assay Results sheet
export function AssaySheet({ hole }) {
  const ld = useLoad(() => api.get(`/holes/${hole.id}/results`), [hole.id]);
  if (!ld.data) return html`<${Loading} />`;
  const { analytes, samples } = ld.data;
  if (!samples.length) return html`<div class="card"><${Empty} icon="db" title="No released results for this drill hole." text="Results appear here after a lab certificate is imported and released." /></div>`;
  return html`<div class="card" style="overflow:auto"><table class="grid"><thead><tr><th>Sample ID</th><th class="num">From</th><th class="num">To</th><th>Type</th>${analytes.map((a) => html`<th class="num">${a.code} (${a.unit})</th>`)}</tr></thead><tbody>
    ${samples.map((s) => html`<tr key=${s.id ?? s.code ?? s.value ?? s.name}><td>${s.sampleId}</td><td class="num">${s.from}</td><td class="num">${s.to}</td><td>${TYPE_LABEL[s.type] || s.type}</td>
      ${analytes.map((a) => { const v = s.values[a.id]; return html`<td class="num" title=${v ? STATUS_LABEL[v.status] : ""}>${v ? html`<${Dot} s=${v.status} />${v.raw}` : ""}</td>`; })}</tr>`)}</tbody></table></div>`;
}

// ================================================================ QAQC charts
const CHARTS = { "z-score": { title: "Z-Score", kind: "standard" }, "standard-control": { title: "Standard Control", kind: "standard" },
  "duplicate-scatterplot": { title: "Duplicate Scatterplot", kind: "duplicate" }, "blank-control": { title: "Blank Control", kind: "blank" } };

function LineChart({ points, yKey, lines, yLabel }) {
  const W = 760, H = 340, L = 60, R = 20, T = 20, B = 50;
  if (!points.length) return html`<${Empty} icon="chart" title="No data for this selection." />`;
  const ys = [...points.map((p) => p[yKey]), ...lines.map((l) => l.y)];
  let lo = Math.min(...ys), hi = Math.max(...ys); if (lo === hi) { lo -= 1; hi += 1; } const pad = (hi - lo) * 0.1; lo -= pad; hi += pad;
  const x = (i) => L + (points.length === 1 ? (W - L - R) / 2 : (i * (W - L - R)) / (points.length - 1));
  const y = (v) => T + ((hi - v) * (H - T - B)) / (hi - lo);
  const ticks = Array.from({ length: 6 }, (_, i) => lo + ((hi - lo) * i) / 5);
  return html`<svg viewBox=${`0 0 ${W} ${H}`} width="100%" style="max-width:${W}px;background:#fff" role="img" aria-label=${yLabel}>
    ${ticks.map((t) => html`<g><line x1=${L} x2=${W - R} y1=${y(t)} y2=${y(t)} stroke="#EEF1F5" /><text x=${L - 6} y=${y(t) + 4} font-size="10" text-anchor="end" fill="#5B6576">${+t.toPrecision(4)}</text></g>`)}
    ${lines.map((l) => html`<g><line x1=${L} x2=${W - R} y1=${y(l.y)} y2=${y(l.y)} stroke=${l.colour} stroke-dasharray=${l.dash ? "5 4" : ""} /><text x=${W - R} y=${y(l.y) - 3} font-size="10" text-anchor="end" fill=${l.colour}>${l.label}</text></g>`)}
    <polyline fill="none" stroke="#1F6FEB" stroke-width="1.5" points=${points.map((p, i) => `${x(i)},${y(p[yKey])}`).join(" ")} />
    ${points.map((p, i) => html`<circle cx=${x(i)} cy=${y(p[yKey])} r="4" fill=${STATUS_COLOUR[p.status] || "#1F6FEB"}><title>${`${p.sampleId} (${p.dispatch}): ${+p[yKey].toPrecision(5)}`}</title></circle>`)}
    ${points.map((p, i) => (points.length <= 30 ? html`<text x=${x(i)} y=${H - B + 14} font-size="9" text-anchor="end" transform=${`rotate(-40 ${x(i)} ${H - B + 14})`} fill="#5B6576">${p.sampleId}</text>` : null))}
    <text x="14" y=${(H - B) / 2} font-size="11" fill="#5B6576" transform=${`rotate(-90 14 ${(H - B) / 2})`} text-anchor="middle">${yLabel}</text>
  </svg>`;
}

function Scatter({ points, unit }) {
  const W = 520, H = 520, L = 60, R = 20, T = 20, B = 50;
  if (!points.length) return html`<${Empty} icon="chart" title="No duplicate pairs for this selection." />`;
  const hi = Math.max(...points.flatMap((p) => [p.original, p.duplicate])) * 1.1 || 1;
  const sx = (v) => L + (v * (W - L - R)) / hi, sy = (v) => H - B - (v * (H - T - B)) / hi;
  const ticks = Array.from({ length: 6 }, (_, i) => (hi * i) / 5);
  return html`<svg viewBox=${`0 0 ${W} ${H}`} width="100%" style="max-width:${W}px;background:#fff" role="img" aria-label="Duplicate scatterplot">
    ${ticks.map((t) => html`<g><text x=${L - 6} y=${sy(t) + 4} font-size="10" text-anchor="end" fill="#5B6576">${+t.toPrecision(3)}</text><text x=${sx(t)} y=${H - B + 16} font-size="10" text-anchor="middle" fill="#5B6576">${+t.toPrecision(3)}</text></g>`)}
    <rect x=${L} y=${T} width=${W - L - R} height=${H - T - B} fill="none" stroke="#DDE2EA" />
    <line x1=${sx(0)} y1=${sy(0)} x2=${sx(hi)} y2=${sy(hi)} stroke="#5B6576" /><line x1=${sx(0)} y1=${sy(0)} x2=${sx(hi / 1.2)} y2=${sy(hi)} stroke="#F29900" stroke-dasharray="5 4" /><line x1=${sx(0)} y1=${sy(0)} x2=${sx(hi)} y2=${sy(hi / 1.2)} stroke="#F29900" stroke-dasharray="5 4" />
    ${points.map((p) => html`<circle cx=${sx(p.original)} cy=${sy(p.duplicate)} r="5" fill=${STATUS_COLOUR[p.status] || "#1F6FEB"}><title>${`${p.parent} / ${p.sampleId}: ${p.original} vs ${p.duplicate}`}</title></circle>`)}
    <text x=${(W + L) / 2} y=${H - 8} font-size="11" text-anchor="middle" fill="#5B6576">Original (${unit})</text>
    <text x="14" y=${(H - B) / 2} font-size="11" fill="#5B6576" transform=${`rotate(-90 14 ${(H - B) / 2})`} text-anchor="middle">Duplicate (${unit})</text>
  </svg><div class="small muted">Solid line 1:1; dashed lines ±20 %.</div>`;
}

export function QaqcChart({ chart }) {
  const c = CHARTS[chart];
  const cfg = useLoad(() => api.get("/sampling/config"), []);
  const projects = useLoad(() => api.get("/projects?size=100"), []);
  const [pid, setPid] = useState(""); const [aid, setAid] = useState(""); const [crm, setCrm] = useState("");
  const analyte = aid || cfg.data?.analytes[0]?.id || ""; const crmCode = crm || cfg.data?.crms.find((x) => x.kind === "standard")?.code || "";
  const ld = useLoad(() => (analyte ? api.get(`/reporting/qaqc?kind=${c.kind}&analyteId=${analyte}&crm=${encodeURIComponent(crmCode)}&projectId=${pid}`) : Promise.resolve(null)), [chart, analyte, crmCode, pid]);
  if (!c) return html`<div class="page-body"><${Empty} title="Unknown chart" /></div>`;
  const data = ld.data; const unit = data?.analyte.unit || "";
  let chartEl = html`<${Loading} />`;
  if (data) {
    if (chart === "duplicate-scatterplot") chartEl = html`<${Scatter} points=${data.points} unit=${unit} />`;
    else if (chart === "blank-control") chartEl = html`<${LineChart} points=${data.points} yKey="value" yLabel=${`${data.analyte.code} (${unit})`} lines=${data.limit != null ? [{ y: data.limit, label: "5 × LDL", colour: "#D93025", dash: true }] : []} />`;
    else if (chart === "z-score") chartEl = html`<${LineChart} points=${data.points.filter((p) => p.z != null)} yKey="z" yLabel="Z-Score"
      lines=${[{ y: 0, label: "0", colour: "#1E8E3E" }, { y: 2, label: "+2", colour: "#F29900", dash: true }, { y: -2, label: "-2", colour: "#F29900", dash: true }, { y: 3, label: "+3", colour: "#D93025", dash: true }, { y: -3, label: "-3", colour: "#D93025", dash: true }]} />`;
    else { const e = data.certified ? +data.certified.expected : null, sd = data.certified ? +data.certified.sd : 0;
      chartEl = html`<${LineChart} points=${data.points} yKey="value" yLabel=${`${data.analyte.code} (${unit})`} lines=${e == null ? [] : [{ y: e, label: "Expected", colour: "#1E8E3E" },
        { y: e + 2 * sd, label: "+2SD", colour: "#F29900", dash: true }, { y: e - 2 * sd, label: "-2SD", colour: "#F29900", dash: true }, { y: e + 3 * sd, label: "+3SD", colour: "#D93025", dash: true }, { y: e - 3 * sd, label: "-3SD", colour: "#D93025", dash: true }]} />`; }
  }
  return html`<div class="page-body">
    <${PageHead} crumbs=${[{ label: "Reporting", href: "/reporting" }, { label: "QAQC Charts", href: "/reporting" }, { label: c.title }]} title=${c.title} />
    <div class="toolbar">
      <select aria-label="Project" value=${pid} onChange=${(e) => setPid(e.target.value)}><option value="">All projects</option>${(projects.data?.items || []).map((p) => html`<option key=${p.id} value=${p.id}>${p.name}</option>`)}</select>
      <select aria-label="Analyte" value=${analyte} onChange=${(e) => setAid(e.target.value)}>${(cfg.data?.analytes || []).map((a) => html`<option key=${a.id} value=${a.id}>${a.code} (${a.unit})</option>`)}</select>
      ${c.kind === "standard" && html`<select aria-label="Reference material" value=${crmCode} onChange=${(e) => setCrm(e.target.value)}>${(cfg.data?.crms || []).filter((x) => x.kind === "standard").map((x) => html`<option key=${x.code} value=${x.code}>${x.code}</option>`)}</select>`}
      <span class="spacer"></span>${data && html`<span class="small muted">${data.points.length} point(s)</span>`}</div>
    <div class="card"><div class="card-body">${chartEl}</div></div>
    <div class="row small">${Object.entries(STATUS_LABEL).slice(1, 4).map(([k, v]) => html`<span class="row"><${Dot} s=${k} />${v}</span>`)}</div>
  </div>`;
}
