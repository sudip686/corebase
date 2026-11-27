// SCR-04 Drill Holes register: filters, New, Import, bulk Export / Change State, row menu, properties.
import { MapView } from "./coords.js";
import { DispatchList } from "./sampling.js";
import { html, useState, useEffect, useRef, api, useLoad, Loading, ErrorBox, Icon, Pager, Search, PageHead, Panel, Section, Menu, Modal, Field,
  TypedDelete, Empty, fmtDate, fmtDateTime, initials, navigate, toast, toastError, STATUS, STATE, useSort, session } from "../lib.js";

export async function watchJob(job, label) {
  // MX: no automatic download — the toast points to the Jobs page, where the file is downloaded (OBS-070)
  toast("Your job has been successfully submitted. Please visit the Jobs page.");
  for (let i = 0; i < 120; i++) {
    await new Promise((r) => setTimeout(r, 1500));
    const j = await api.get(`/jobs/${job.id}`);
    if (j.status === "succeeded") { toast(`${j.name}: ${j.summary || "done"}`); return j; }
    if (j.status === "failed") { toast(`${j.name}: ${j.summary}`, "error"); return j; }
  }
  return null;
}

export function exportHoles(projectId, holeIds, opts) {
  return api.post(`/projects/${projectId}/exports`, { holeIds, ...opts }, { headers: { "Idempotency-Key": crypto.randomUUID() } })
    .then((j) => watchJob(j, "Export"), toastError);
}

export const DATE_FORMATS = { mdy: "MM/DD/YYYY", dmy: "DD/MM/YYYY", iso: "YYYY-MM-DD" };
export const QUOTING = { all: "All values", nonnumeric: "Non-numeric values only", minimal: "Values with special characters only" };
export const ENCODINGS = { "utf-8": "UTF-8", "utf-8-bom": "UTF-8 with BOM", "utf-16": "UTF-16", "windows-1252": "Windows-1252" };
export function datePreview(f) {
  const d = new Date(); const y = d.getFullYear(), m = String(d.getMonth() + 1).padStart(2, "0"), dd = String(d.getDate()).padStart(2, "0");
  return f === "dmy" ? `${dd}/${m}/${y}` : f === "mdy" ? `${m}/${dd}/${y}` : `${y}-${m}-${dd}`;
}

export function DestinationPicker({ value, onChange }) {
  const all = value.includes("csv") && value.includes("xlsx");
  const flip = (k) => { const v = value.includes(k) ? value.filter((x) => x !== k) : [...value, k]; if (v.length) onChange(v); };
  return html`<div class="chips">
    <label class="check"><input type="checkbox" checked=${all} onChange=${() => onChange(all ? ["csv"] : ["csv", "xlsx"])} /> All</label>
    <label class="check"><input type="checkbox" checked=${value.includes("csv")} onChange=${() => flip("csv")} /> CSV File</label>
    <label class="check"><input type="checkbox" checked=${value.includes("xlsx")} onChange=${() => flip("xlsx")} /> Excel File</label></div>`;
}

export function GridSelect({ value, onChange }) {
  const grids = useLoad(() => api.get("/grids"), []);
  return html`<select value=${value} onChange=${(e) => onChange(e.target.value)}><option value="default">Activity Default</option>
    ${(grids.data?.items || []).map((x) => html`<option key=${x.id} value=${x.id}>${x.name}</option>`)}</select>`;
}

const INCLUDES = [["includeSystemFields", "Include system fields"], ["includeId", "Include ID column"], ["includeFiles", "Include files"],
  ["includeChildFiles", "Include child table files"], ["includeMetadata", "Include metadata"]];

export function ExportOptions({ count, projectId, onClose, onExport, templateId = "" }) {
  // OBS-069: Destination, Grid, File Encoding, Date Format (+ preview), CSV Quoting, five include checkboxes
  const [o, setO] = useState({ destinations: ["csv"], grid: "default", encoding: "utf-8", dateFormat: "mdy", quoting: "all",
    includeSystemFields: false, includeId: false, includeFiles: false, includeChildFiles: false, includeMetadata: false });
  const set = (p) => setO({ ...o, ...p });
  const go = () => { onExport(templateId ? { templateId } : o); onClose(); };
  return html`<${Modal} title="Export Options" icon="download" onClose=${onClose} footer=${html`<button class="btn text" onClick=${onClose}>Cancel</button>
    <button class="btn primary" onClick=${go}>Export</button>`}>
    <div class="muted">${count} drill hole${count === 1 ? "" : "s"} selected</div>
    <${Field} label="Destination" required><${DestinationPicker} value=${o.destinations} onChange=${(v) => set({ destinations: v })} /></${Field}>
    <${Field} label="Grid"><${GridSelect} value=${o.grid} onChange=${(v) => set({ grid: v })} /></${Field}>
    <${Field} label="File Encoding"><select value=${o.encoding} onChange=${(e) => set({ encoding: e.target.value })}>${Object.entries(ENCODINGS).map(([k, v]) => html`<option key=${k} value=${k}>${v}</option>`)}</select></${Field}>
    <${Field} label="Date Format"><select value=${o.dateFormat} onChange=${(e) => set({ dateFormat: e.target.value })}>${Object.entries(DATE_FORMATS).map(([k, v]) => html`<option key=${k} value=${k}>${v}</option>`)}</select>
      <span class="small muted">Preview: ${datePreview(o.dateFormat)}</span></${Field}>
    <${Field} label="CSV Quoting"><select value=${o.quoting} onChange=${(e) => set({ quoting: e.target.value })}>${Object.entries(QUOTING).map(([k, v]) => html`<option key=${k} value=${k}>${v}</option>`)}</select></${Field}>
    ${INCLUDES.map(([k, l]) => html`<label class="check" key=${k}><input type="checkbox" checked=${o[k]} onChange=${(e) => set({ [k]: e.target.checked })} /> ${l}</label>`)}
  </${Modal}>`;
}

export function ExportButton({ projectId, onOptions, onTemplate, cls = "btn" }) {
  // OBS-069: split button — "Export" opens Export Options, ▾ lists the project's export templates (disabled when none)
  const tpls = useLoad(() => (projectId ? api.get(`/export-templates?projectId=${projectId}&size=100`) : Promise.resolve({ items: [] })), [projectId]);
  const list = tpls.data?.items || [];
  return html`<span class="splitbtn"><button class=${cls} onClick=${onOptions}><${Icon} name="download" />Export</button>
    <${Menu} left items=${list.map((t) => ({ label: t.name, onClick: () => onTemplate(t.id) }))}
      trigger=${(t) => html`<button class=${cls + " split"} aria-label="Export with a template" title=${list.length ? "Export with a template" : "No export templates in this project"}
        disabled=${!list.length} onClick=${(e) => { e.stopPropagation(); t(); }}><${Icon} name="chevd" size="14" /></button>`} /></span>`;
}

export function ChangeState({ holes, onClose, onDone }) {
  const cur = holes.length === 1 ? holes[0].state : null;
  // C20 / Q-010: only administrators can move a hole out of Locked or Archived
  const admin = !!session.user?.isAdmin, frozen = holes.some((h) => h.state !== "active");
  const options = Object.keys(STATE).filter((k) => k !== cur && (admin || !frozen));
  const [state, setState] = useState(options[0]);
  if (!options.length) return html`<${Modal} title="Change State" icon="state" onClose=${onClose} footer=${html`<button class="btn primary" onClick=${onClose}>OK</button>`}>
    <div>Only an administrator can change the state of a locked or archived drill hole.</div></${Modal}>`;
  const go = () => api.post("/holes/state", { holeIds: holes.map((h) => h.id), state }).then(() => { toast(`State changed to ${STATE[state]}`); onDone(); onClose(); }, toastError);
  return html`<${Modal} title="Change State" icon="state" onClose=${onClose} footer=${html`<button class="btn text" onClick=${onClose}>Cancel</button><button class="btn primary" onClick=${go}>Change</button>`}>
    <div>${holes.length === 1 ? html`<b>${holes[0].holeNumber}</b> is set to ${cur.toUpperCase()}` : `${holes.length} drill holes selected`}</div>
    <${Field} label="New State"><select value=${state} onChange=${(e) => setState(e.target.value)}>${options.map((k) => html`<option key=${k} value=${k}>${k.toUpperCase()}</option>`)}</select></${Field}>
  </${Modal}>`;
}

export function CloneHole({ hole, tables: activityTables, onClose, onDone }) {
  const tables = [{ id: "coordinates", name: "Coordinates" }, ...activityTables];
  const [sel, setSel] = useState(tables.map((t) => t.id)); const [files, setFiles] = useState(true); const [busy, setBusy] = useState(false); const [num, setNum] = useState("");
  const go = async () => { setBusy(true); try { const h = await api.post(`/holes/${hole.id}/clone`, { tableIds: sel, cloneFiles: files, ...(num.trim() ? { holeNumber: num.trim() } : {}) }); toast(`Cloned to ${h.holeNumber}`); onClose(); onDone(h); } catch (e) { toastError(e); setBusy(false); } };
  return html`<${Modal} title="Clone" icon="copy" onClose=${onClose} footer=${html`<button class="btn text" onClick=${onClose}>Cancel</button><button class="btn primary" disabled=${busy} onClick=${go}>Clone</button>`}>
    <div>Select the tables you'd like to include from <b>${hole.holeNumber}</b> in the cloned drill hole</div>
    <${Field} label=${"Select Tables" + (sel.length > 1 ? " (Multiple)" : "")}>${tables.map((t) => html`<label key=${t.id} class="check"><input type="checkbox" checked=${sel.includes(t.id)}
      onChange=${(e) => setSel(e.target.checked ? [...sel, t.id] : sel.filter((x) => x !== t.id))} />${t.name}</label>`)}${!tables.length && html`<span class="muted small">No tables in this activity.</span>`}</${Field}>
    <label class="check"><input type="checkbox" checked=${files} onChange=${(e) => setFiles(e.target.checked)} />Clone files</label>
    <${Field} label="New Hole Number"><input placeholder="Leave empty: next number, or “-copy” when numbers are manual" value=${num} onInput=${(e) => setNum(e.target.value)} /></${Field}>
  </${Modal}>`;
}

/** Loads the activity's tables, then shows the Clone modal. */
export function CloneLoader({ hole, onClose, onDone }) {
  const ld = useLoad(() => api.get(`/holes/${hole.id}`), [hole.id]);
  if (!ld.data) return null;
  return html`<${CloneHole} hole=${hole} tables=${ld.data.bundle.tables} onClose=${onClose} onDone=${onDone} />`;
}

export function RenameHole({ hole, onClose, onDone }) {
  const [v, setV] = useState(hole.holeNumber);
  const go = () => api.post(`/holes/${hole.id}/rename`, { holeNumber: v }).then((h) => { toast("Name updated"); onDone(h); onClose(); }, toastError);
  return html`<${Modal} title="Edit Name" icon="edit" onClose=${onClose} footer=${html`<button class="btn text" onClick=${onClose}>Cancel</button><button class="btn primary" disabled=${!v.trim() || v === hole.holeNumber} onClick=${go}>Edit</button>`}>
    <${Field} label="Hole Number" required><input autofocus value=${v} onInput=${(e) => setV(e.target.value)} /></${Field}></${Modal}>`;
}

function CreateHole({ project, onClose }) {
  const [activityId, setA] = useState(project.activities[0]?.id || ""); const [busy, setBusy] = useState(false); const [num, setNum] = useState("");
  const act = project.activities.find((a) => a.id === activityId); const manual = act && act.auto_increment === false;
  const go = async () => { setBusy(true); try { const h = await api.post(`/projects/${project.id}/holes`, { activityId, ...(manual ? { holeNumber: num.trim() } : {}) }); onClose(); navigate(`/holes/${h.id}`); } catch (e) { toastError(e); setBusy(false); } };
  return html`<${Modal} title="Create Drill Hole" icon="plus" onClose=${onClose} footer=${html`<button class="btn text" onClick=${onClose}>Cancel</button><button class="btn primary" disabled=${!activityId || busy || (manual && !num.trim())} onClick=${go}>Create</button>`}>
    ${project.activities.length ? html`<${Field} label="Activity" required><select value=${activityId} onChange=${(e) => setA(e.target.value)}>${project.activities.map((a) => html`<option key=${a.id} value=${a.id}>${a.name}</option>`)}</select></${Field}>
      ${manual && html`<${Field} label="Hole Number" required><input autofocus value=${num} onInput=${(e) => setNum(e.target.value)} onKeyDown=${(e) => { if (e.key === "Enter" && num.trim()) go(); }} /></${Field}>`}`
      : html`<div class="notice">This project has no activities. An administrator must add one in Site Settings → Projects.</div>`}
  </${Modal}>`;
}

function MappingStep({ preview, mapping, setMapping }) {
  const opts = (fields, cur) => html`<option value="">Do not import</option>${fields.map((f) => html`<option key=${f.id} value=${f.id}>${f.name}${f.required ? " *" : ""}</option>`)}`;
  return html`<div style="display:flex;flex-direction:column;gap:14px">${preview.files.map((f) => {
    const m = mapping[f.name] || {}; const set = (patch) => setMapping({ ...mapping, [f.name]: { ...m, ...patch } });
    const target = preview.targets.find((t) => t.id === m.target);
    const isInterval = target && target.kind === "interval", isDepth = target && target.kind === "depth";
    const special = new Set([m.holeColumn, ...(isInterval ? [m.fromColumn, m.toColumn] : isDepth ? [m.fromColumn] : [])]);
    const col = (label, key) => html`<${Field} label=${label} required><select value=${m[key] || ""} onChange=${(e) => set({ [key]: e.target.value })}>
      <option value="">Choose…</option>${f.columns.map((c) => html`<option key=${c} value=${c}>${c}</option>`)}</select></${Field}>`;
    return html`<div class="section-block"><div class="row"><${Icon} name="file" /><b>${f.name}</b><span class="small muted">${f.rowCount} rows</span><span class="spacer"></span>
      <select aria-label=${"Target for " + f.name} value=${m.target} onChange=${(e) => set({ target: e.target.value })}>
        <option value="skip">Skip this file</option>${preview.targets.map((t) => html`<option key=${t.id} value=${t.id}>${t.kind === "header" ? "Header: " : "Table: "}${t.name}</option>`)}</select></div>
      ${f.error && html`<div class="errbox" style="margin-top:6px">${f.error}</div>`}
      ${m.target !== "skip" && target && html`<div class="row" style="margin-top:8px;gap:12px">${col("HoleID column", "holeColumn")}${isInterval && col("From column", "fromColumn")}${isInterval && col("To column", "toColumn")}${isDepth && col("Depth column", "fromColumn")}</div>
        <table class="deflist" style="margin-top:8px"><thead><tr><th>CSV column</th><th>Sample</th><th>Import into</th></tr></thead><tbody>
          ${f.columns.filter((c) => !special.has(c)).map((c) => html`<tr key=${c.id ?? c.code ?? c.value ?? c.name}><td>${c}</td><td class="muted small">${f.sample[0]?.[f.columns.indexOf(c)] ?? ""}</td>
            <td><select aria-label=${"Map " + c} value=${(m.columns || {})[c] || ""} onChange=${(e) => set({ columns: { ...(m.columns || {}), [c]: e.target.value } })}>${opts(target.fields, (m.columns || {})[c])}</select></td></tr>`)}</tbody></table>`}
    </div>`; })}</div>`;
}

const signature = (cols) => [...cols].map((c) => c.toLowerCase()).sort().join("|");
function loadPresets(activityId) { try { return JSON.parse(localStorage.getItem("corebase.mapping." + activityId) || "{}"); } catch { return {}; } }

function ImportDialog({ project, onClose, onDone }) {
  const [files, setFiles] = useState([]); const [over, setOver] = useState(false); const [activityId, setA] = useState(project.activities[0]?.id || "");
  const [step, setStep] = useState(1); const [preview, setPreview] = useState(null); const [mapping, setMapping] = useState({});
  const [existing, setExisting] = useState("create_only"); const [busy, setBusy] = useState(false); const [savePreset, setSavePreset] = useState(true);
  const input = useRef();
  const add = (list) => setFiles((f) => [...f, ...[...list].filter((x) => /\.(csv|xlsx)$/i.test(x.name))]);
  const form = () => { const fd = new FormData(); fd.append("activityId", activityId); files.forEach((f) => fd.append("files", f)); return fd; };
  const next = async () => {
    setBusy(true);
    try {
      const p = await api.post(`/projects/${project.id}/imports/preview`, form()); setPreview(p);
      const presets = loadPresets(activityId); let used = 0;
      setMapping(Object.fromEntries(p.files.map((f) => { const pre = presets[signature(f.columns)]; if (pre) used++; return [f.name, pre || f.mapping || { target: "skip" }]; })));
      if (used) toast(`Applied saved mapping to ${used} file(s)`);
      // OBS-021: one dialog — files whose columns all match go straight to the import job;
      // the mapping step only appears when a file or column could not be matched.
      const m = Object.fromEntries(p.files.map((f) => { const pre = presets[signature(f.columns)]; return [f.name, pre || f.mapping || { target: "skip" }]; }));
      const clean = p.files.every((f) => !f.error && m[f.name]?.target && m[f.name].target !== "skip" && Object.values(m[f.name].columns || {}).every((v) => v !== ""));
      // C3: never replace existing holes' rows without showing the "Existing drill holes" choice
      if (clean && !(p.existingHoles || []).length) { setBusy(false); return go(m, p); }
      setStep(2);
    }
    catch (e) { toastError(e); } finally { setBusy(false); }
  };
  const go = async (mapArg, prevArg) => {
    const mapping_ = mapArg || mapping;
    const preview_ = prevArg || preview;
    const fd = form(); fd.append("mapping", JSON.stringify(mapping_)); fd.append("existing", existing);
    if (savePreset) { const presets = loadPresets(activityId); preview_.files.forEach((f) => { presets[signature(f.columns)] = mapping_[f.name]; }); try { localStorage.setItem("corebase.mapping." + activityId, JSON.stringify(presets)); } catch { /* */ } }
    try { const j = await api.post(`/projects/${project.id}/imports`, fd, { headers: { "Idempotency-Key": crypto.randomUUID() } }); onClose(); await watchJob(j, "Import"); onDone(); }
    catch (e) { toastError(e); }
  };
  const footer = step === 1 ? html`<button class="btn text" onClick=${onClose}>Cancel</button><button class="btn primary" disabled=${!files.length || !activityId || busy} onClick=${next}>Import</button>`
    : html`<button class="btn text" onClick=${() => setStep(1)}>Back</button><button class="btn primary" onClick=${() => go()}>Import</button>`;
  return html`<${Modal} title="Import" icon="upload" wide onClose=${onClose} footer=${footer}>
    ${step === 1 ? html`
    <div class="row"><${Field} label="Type"><select disabled><option>Drill hole</option></select></${Field}>
      <${Field} label="Project"><select disabled><option>${project.name}</option></select></${Field}>
      <${Field} label="Activity" required><select value=${activityId} onChange=${(e) => setA(e.target.value)}>${project.activities.map((a) => html`<option key=${a.id} value=${a.id}>${a.name}</option>`)}</select></${Field}></div>
    <div class=${"dropzone" + (over ? " over" : "")} onDragOver=${(e) => { e.preventDefault(); setOver(true); }} onDragLeave=${() => setOver(false)}
      onDrop=${(e) => { e.preventDefault(); setOver(false); add(e.dataTransfer.files); }}>
      <${Icon} name="upload" size="28" /><div>Drag & Drop CSV file(s) here or <a onClick=${() => input.current.click()}>browse</a>.</div>
      <input ref=${input} type="file" accept=".csv,.xlsx" multiple hidden onChange=${(e) => add(e.target.files)} /></div>
    ${files.length > 0 && html`<div>${files.map((f, i) => html`<div class="row small" key=${f.name + i}><${Icon} name="file" />${f.name}<span class="muted">${(f.size / 1024).toFixed(1)} KB</span>
      <button class="iconbtn" aria-label="Remove" onClick=${() => setFiles(files.filter((_, j) => j !== i))}><${Icon} name="x" size="14" /></button></div>`)}</div>`}
    <div class="small muted">Nothing is imported if any row has an error — download the import log from Events → Jobs. If a file or column can't be matched you'll be asked how to map it.</div>`
    : html`${(preview.existingHoles || []).length > 0 && html`<div class="notice warn">${preview.existingHoles.length} drill hole${preview.existingHoles.length === 1 ? "" : "s"} already exist${preview.existingHoles.length === 1 ? "s" : ""}: ${preview.existingHoles.slice(0, 8).join(", ")}${preview.existingHoles.length > 8 ? "…" : ""}. Choose below what happens to them.</div>`}
      <${MappingStep} preview=${preview} mapping=${mapping} setMapping=${setMapping} />
      <${Field} label="Existing drill holes"><select value=${existing} onChange=${(e) => setExisting(e.target.value)}>
        <option value="create_only">Stop the import if a hole already exists</option><option value="update">Update them (header values merged, table rows of the imported tables replaced)</option></select></${Field}>
      <label class="check"><input type="checkbox" checked=${savePreset} onChange=${(e) => setSavePreset(e.target.checked)} />Save mapping as preset (reused for files with the same columns)</label>`}
  </${Modal}>`;
}

const BASE_FILTERS = [
  { field: "holeNumber", label: "Hole number", kind: "text" }, { field: "status", label: "Status", kind: "status" },
  { field: "updatedBy", label: "Last updated by", kind: "user" }, { field: "createdBy", label: "Created by", kind: "user" },
  { field: "updatedDate", label: "Last updated date", kind: "dates" }, { field: "createdDate", label: "Created date", kind: "dates" },
  { field: "isAssigned", label: "Is assigned", kind: "bool" }, { field: "assignedTo", label: "Is assigned to", kind: "user" },
  { field: "hasCoordinates", label: "Has coordinates", kind: "bool" }];

function FilterValue({ def, value, onChange, users, lists }) {
  if (def.kind === "status") return html`<select value=${value || "new"} onChange=${(e) => onChange(e.target.value)}>${Object.entries(STATUS).map(([k, v]) => html`<option key=${k} value=${k}>${v}</option>`)}</select>`;
  if (def.kind === "user") return html`<select value=${value || ""} onChange=${(e) => onChange(e.target.value)}><option value="">Choose…</option>${users.map((u) => html`<option key=${u.id} value=${u.id}>${u.name}</option>`)}</select>`;
  if (def.kind === "bool" || def.type === "checkbox") return html`<select value=${value ? "1" : "0"} onChange=${(e) => onChange(e.target.value === "1")}><option value="1">Yes</option><option value="0">No</option></select>`;
  if (def.kind === "dates") return html`<span class="row"><input type="date" aria-label="From date" value=${value?.from || ""} onInput=${(e) => onChange({ ...(value || {}), from: e.target.value })} />–<input type="date" aria-label="To date" value=${value?.to || ""} onInput=${(e) => onChange({ ...(value || {}), to: e.target.value })} /></span>`;
  if (def.type === "list") return html`<select value=${value || ""} onChange=${(e) => onChange(e.target.value)}><option value="">Choose…</option>${(lists[def.list_id] || []).map((o) => html`<option key=${o.value} value=${o.value}>${o.value}</option>`)}</select>`;
  return html`<input value=${value || ""} placeholder="Contains" onInput=${(e) => onChange(e.target.value)} />`;
}

function FilterPopover({ project, filters, onApply }) {
  const [open, setOpen] = useState(false); const [f, setF] = useState(filters); const [adding, setAdding] = useState(false); const [q, setQ] = useState("");
  useEffect(() => setF(filters), [filters, open]);
  const schema = useLoad(() => (open ? api.get(`/projects/${project.id}/schema`) : Promise.resolve(null)), [open, project.id]);
  const act = (schema.data?.activities || []).find((a) => a.activity.id === f.activityId) || schema.data?.activities?.[0];
  const headerDefs = (act?.header.fields || []).map((x) => ({ field: "header:" + x.id, label: x.name, kind: "header", type: x.type, list_id: x.list_id }));
  const defs = [...BASE_FILTERS, ...headerDefs];
  const users = project.members || [];
  const toggleState = (s) => setF({ ...f, states: f.states.includes(s) ? f.states.filter((x) => x !== s) : [...f.states, s] });
  const extra = f.extra || [];
  const setExtra = (i, p) => setF({ ...f, extra: extra.map((x, j) => (j === i ? { ...x, ...p } : x)) });
  return html`<span class="menu-wrap"><button class="btn" onClick=${() => setOpen(!open)}><${Icon} name="filter" />Filter<${Icon} name="chevd" size="14" /></button>
    ${open && html`<div class="menu" style="width:340px;padding:12px;display:flex;flex-direction:column;gap:10px">
      <${Field} label="Activities"><select value=${f.activityId} onChange=${(e) => setF({ ...f, activityId: e.target.value })}><option value="">All</option>${project.activities.map((a) => html`<option key=${a.id} value=${a.id}>${a.name}</option>`)}</select></${Field}>
      <${Field} label="State"><div class="fake-input">${f.states.length > 1 ? "Multiple" : f.states.length ? STATE[f.states[0]] : "None"}</div>${Object.entries(STATE).map(([k, v]) => html`<label class="check"><input type="checkbox" checked=${f.states.includes(k)} onChange=${() => toggleState(k)} />${v}</label>`)}</${Field}>
      ${extra.map((x, i) => { const def = defs.find((d) => d.field === x.field) || { label: x.field, kind: "text" }; return html`<${Field} label=${def.label}><div class="row">
        ${def.kind === "header" && def.type !== "checkbox" && html`<select aria-label="Condition" value=${x.op || ""} onChange=${(e) => setExtra(i, { op: e.target.value })}><option value="">is</option><option value="empty">is empty</option><option value="notEmpty">is not empty</option></select>`}
        ${!x.op && html`<${FilterValue} def=${def} value=${x.value} users=${users} lists=${act?.lists || {}} onChange=${(v) => setExtra(i, { value: v })} />`}
        <button class="iconbtn" aria-label="Remove filter" onClick=${() => setF({ ...f, extra: extra.filter((_, j) => j !== i) })}><${Icon} name="x" size="14" /></button></div></${Field}>`; })}
      ${adding ? html`<div class="section-block" style="padding:8px"><b class="small">Add New Filter</b><input placeholder="Search" value=${q} onInput=${(e) => setQ(e.target.value)} style="width:100%;margin:6px 0" />
          <div style="max-height:180px;overflow:auto">${defs.filter((d) => d.label.toLowerCase().includes(q.toLowerCase()) && !extra.some((x) => x.field === d.field)).map((d) => html`
            <button class="btn text" style="display:flex;width:100%;height:26px" onClick=${() => { setF({ ...f, extra: [...extra, { field: d.field, value: d.kind === "bool" ? true : d.kind === "status" ? "in_progress" : "" }] }); setAdding(false); setQ(""); }}>${d.label}</button>`)}</div></div>`
        : html`<a onClick=${() => setAdding(true)}>+ Add New</a>`}
      <div class="row"><button class="btn text" onClick=${() => setF({ activityId: project.activities.length === 1 ? project.activities[0].id : "", states: ["active", "locked"], extra: [] })}>Clear All</button><span class="spacer"></span>
        <button class="btn text" onClick=${() => setOpen(false)}>Cancel</button><button class="btn primary" onClick=${() => { onApply(f); setOpen(false); }}>Apply</button></div>
    </div>`}</span>`;
}

function AssignModal({ holes, project, onClose, onDone }) {
  const editors = (project.members || []).filter((m) => m.role === "editor");
  const [uid, setUid] = useState(holes[0]?.assignedTo?.id || editors[0]?.id || "");
  const go = (userId) => api.post("/holes/assign", { holeIds: holes.map((h) => h.id), userId }).then(() => { toast(userId ? "Assigned" : "Unassigned"); onDone(); onClose(); }, toastError);
  return html`<${Modal} title="Assign" icon="user" onClose=${onClose} footer=${html`<button class="btn text" onClick=${() => go(null)}>Unassign</button><span class="spacer"></span><button class="btn text" onClick=${onClose}>Cancel</button><button class="btn primary" disabled=${!uid} onClick=${() => go(uid)}>Assign</button>`}>
    <div>${holes.length === 1 ? html`Assign <b>${holes[0].holeNumber}</b> to a user.` : `Assign ${holes.length} drill holes to a user.`} Only the assignee (and administrators) can edit an assigned hole.</div>
    <${Field} label="User"><select value=${uid} onChange=${(e) => setUid(e.target.value)}><option value="">Choose…</option>${editors.map((m) => html`<option key=${m.id} value=${m.id}>${m.name}</option>`)}</select></${Field}>
    ${!editors.length && html`<div class="small muted">Add editors to this project in Site Settings → Projects.</div>`}
  </${Modal}>`;
}

export function HoleProperties({ hole, project, actions = [], onExport, onTemplate }) {
  // OBS-014: Map View; {hole}: Related Events/Posts (View), metadata; Export ▾; Actions ▾; Tables links
  const { data: ev } = useLoad(() => (hole ? api.get(`/events?holeId=${hole.id}&size=10`) : Promise.resolve(null)), [hole?.id]);
  const { data: posts } = useLoad(() => (hole ? api.get(`/posts?holeId=${hole.id}&size=10`) : Promise.resolve(null)), [hole?.id]);
  const { data: schema } = useLoad(() => api.get(`/projects/${project.id}/schema`), [project.id]);
  const [showEv, setShowEv] = useState(false); const [showPosts, setShowPosts] = useState(false);
  if (!hole) return html`<div class="contents"><${Section} title=${project.name}><div class="small muted">${project.description || ""}</div></${Section}>
    <div class="empty"><${Icon} name="folder" size="32" /><div>Select a drill hole to see more details.</div></div></div>`;
  const act = (schema?.activities || []).find((x) => x.activity.id === hole.activityId);
  const tables = act?.tables || [];
  return html`<div class="contents"><${Section} title="Map View"><${MapView} hole=${hole} /></${Section}>
    <${Section} title=${hole.holeNumber}><dl>
      <dt>Related Events</dt><dd><a href=${`#/events?tab=events&holeId=${hole.id}`}>View</a> <a class="small" onClick=${() => setShowEv(!showEv)}>${showEv ? "Hide" : "Preview"}</a></dd>
      <dt>Related Posts</dt><dd><a href=${`#/events?tab=posts&holeId=${hole.id}`}>View</a> <a class="small" onClick=${() => setShowPosts(!showPosts)}>${showPosts ? "Hide" : "Preview"}</a></dd>
      <dt>Created By</dt><dd>${hole.createdBy}</dd><dt>Created On</dt><dd>${fmtDateTime(hole.createdOn)}</dd>
      <dt>Modified By</dt><dd>${hole.modifiedBy}</dd><dt>Modified On</dt><dd>${fmtDateTime(hole.modifiedOn)}</dd></dl>
      ${showEv && html`<div class="related">${(ev?.items || []).map((e) => html`<div key=${e.id}><b>${e.description}</b><div class="muted small">${e.user} · ${fmtDateTime(e.date)}</div></div>`)}
        ${ev && !ev.items.length && html`<div class="muted small">No events.</div>`}</div>`}
      ${showPosts && html`<div class="related">${(posts?.items || []).map((p) => html`<div key=${p.id}><b>${p.title || p.body?.slice(0, 80)}</b><div class="muted small">${p.author || ""} · ${fmtDateTime(p.createdOn || p.date)}</div></div>`)}
        ${posts && !(posts.items || []).length && html`<div class="muted small">No posts.</div>`}</div>`}
      <div class="row" style="margin-top:8px">${onExport && html`<${ExportButton} projectId=${project.id} cls="btn outline" onOptions=${onExport} onTemplate=${onTemplate} />`}
        ${actions.length > 0 && html`<${Menu} left items=${actions} trigger=${(t) => html`<button class="btn outline" onClick=${(e) => { e.stopPropagation(); t(); }}>Actions ▾</button>`} />`}</div></${Section}>
    <${Section} title="Tables"><div class="links-col"><a href=${`#/holes/${hole.id}?sheet=header`}>Header</a><a href=${`#/holes/${hole.id}?sheet=coordinates`}>Coordinates</a>
      ${tables.map((t) => html`<a key=${t.id} href=${`#/holes/${hole.id}?sheet=${t.id}`}>${t.name}</a>`)}</div></${Section}></div>`;
}

export function DrillHolesPage({ projectId, user, tab = "holes" }) {
  const proj = useLoad(() => api.get(`/projects/${projectId}`), [projectId]);
  const [q, setQ] = useState(""); const [qd, setQd] = useState(""); const [page, setPage] = useState(1); const [size, setSize] = useState(20);
  const [filters, setFilters] = useState({ activityId: "", states: ["active", "locked"] });
  const [sel, setSel] = useState([]); const [focus, setFocus] = useState(null); const [panel, setPanel] = useState(true);
  const [modal, setModal] = useState(null);
  useEffect(() => { const t = setTimeout(() => { setQd(q); setPage(1); }, 250); return () => clearTimeout(t); }, [q]);
  const [sort, th] = useSort("holeNumber");
  // OBS-010: the Activities filter starts on the project's activity (when it has exactly one)
  const defaultAct = proj.data?.activities?.length === 1 ? proj.data.activities[0].id : "";
  useEffect(() => { if (defaultAct && !filters.activityId) setFilters((f) => ({ ...f, activityId: defaultAct })); }, [defaultAct]);
  // B10: the server sorts the whole register; B16: selection is cleared whenever the visible set changes
  const holes = useLoad(() => api.get(`/projects/${projectId}/holes?q=${encodeURIComponent(qd)}&page=${page}&size=${size}&activityId=${filters.activityId}&states=${filters.states.join(",")}&sort=${sort.key}&dir=${sort.dir}&filters=${encodeURIComponent(JSON.stringify((filters.extra || []).filter((x) => x.op || (x.value !== "" && x.value != null))))}`),
    [projectId, qd, page, size, filters, sort.key, sort.dir]);
  useEffect(() => setSel([]), [projectId, qd, page, size, filters, sort.key, sort.dir]);
  if (proj.loading && !proj.data) return html`<${Loading} />`;
  if (proj.error) return html`<div class="page-body"><${ErrorBox} error=${proj.error} /></div>`;
  const project = proj.data; const canEdit = project.role !== "reader";
  const items = holes.data?.items || []; const total = holes.data?.total || 0;
  const selected = items.filter((h) => sel.includes(h.id));
  const reload = () => { holes.reload(); setSel([]); };
  const focusHole = items.find((h) => h.id === focus) || null;
  const rowMenu = (h) => [
    { label: "Edit Name", icon: "edit", disabled: !canEdit || h.state !== "active", onClick: () => setModal({ type: "rename", hole: h }) },
    { label: "Change State", icon: "state", disabled: !canEdit, onClick: () => setModal({ type: "state", holes: [h] }) },
    { label: "Assign", icon: "user", disabled: !canEdit, onClick: () => setModal({ type: "assign", holes: [h] }) },
    { label: "Export", icon: "download", onClick: () => setModal({ type: "export", holes: [h] }) },
    { label: "Clone", icon: "copy", disabled: !canEdit, onClick: () => setModal({ type: "clone", hole: h }) },
    { label: "Delete", icon: "trash", disabled: !canEdit || h.state === "locked", onClick: () => setModal({ type: "delete", hole: h }) }];
  return html`<div class="page"><div class="page-body">
    <${PageHead} crumbs=${[{ label: "Projects", href: "/projects" }, { label: project.name, href: `/projects/${projectId}/drillhole` }, { label: "Drill Holes" }]}
      title=${project.name} tabs=${[{ label: "Drill Holes", href: `/projects/${projectId}/drillhole`, active: tab !== "dispatch" }, { label: "Sample Dispatch", href: `/projects/${projectId}/drillhole?tab=dispatch`, active: tab === "dispatch" }]}
      right=${html`<button class="iconbtn" aria-label="Toggle properties" onClick=${() => setPanel(!panel)}><${Icon} name=${panel ? "chevr" : "chevl"} /></button>`} />
    ${tab === "dispatch" ? html`<${DispatchList} projectId=${projectId} />` : html`
    <div class="toolbar"><${Pager} page=${page} size=${size} total=${total} onPage=${setPage} onSize=${(s) => { setSize(s); setPage(1); }} />
      ${sel.length > 0 && html`<span class="small muted">${sel.length}/${total} Drill Holes Selected</span>`}
      <span class="spacer"></span><${Search} value=${q} onInput=${setQ} /><${FilterPopover} project=${project} filters=${filters} onApply=${(f) => { setFilters(f); setPage(1); }} />
      ${canEdit && html`<button class="btn outline" onClick=${() => setModal({ type: "import" })}><${Icon} name="upload" />Import</button>
        <button class="btn primary" onClick=${() => setModal({ type: "new" })}><${Icon} name="plus" />New</button>`}</div>
    ${sel.length > 0 && html`<div class="bulkbar">
      <button class="btn" disabled=${sel.length !== 1 || !canEdit} onClick=${() => setModal({ type: "rename", hole: selected[0] })}><${Icon} name="edit" />Edit Name</button>
      <button class="btn" disabled=${!canEdit} onClick=${() => setModal({ type: "state", holes: selected })}><${Icon} name="state" />Change State</button>
      <button class="btn" disabled=${!canEdit} onClick=${() => setModal({ type: "assign", holes: selected })}><${Icon} name="user" />Assign</button>
      <${ExportButton} projectId=${projectId} onOptions=${() => setModal({ type: "export", holes: selected })}
        onTemplate=${(tid) => exportHoles(projectId, selected.map((h) => h.id), { templateId: tid })} />
      <button class="btn" disabled=${sel.length !== 1 || !canEdit} onClick=${() => setModal({ type: "clone", hole: selected[0] })}><${Icon} name="copy" />Clone</button>
      <button class="btn" disabled=${sel.length !== 1 || !canEdit} onClick=${() => setModal({ type: "delete", hole: selected[0] })}><${Icon} name="trash" />Delete</button></div>`}
    <div class="card">${holes.error ? html`<${ErrorBox} error=${holes.error} />` : !items.length && !holes.loading ?
      (qd || (filters.activityId && filters.activityId !== defaultAct) || (filters.extra || []).length || filters.states.join(",") !== "active,locked" ? html`<${Empty} title="No Drill Holes Matched Your Search." text="There are no results for the search." />`
        : html`<${Empty} icon="db" title="There Are No Drill Holes in This Project" text="Create some drill holes to get started." />`) :
      html`<table class="grid"><thead><tr>
        <th class="chk"><input type="checkbox" aria-label="Select all" checked=${items.length > 0 && sel.length === items.length} onChange=${(e) => setSel(e.target.checked ? items.map((h) => h.id) : [])} /></th>
        ${th("holeNumber", "Hole Number")}${th("activity", "Activity")}${th("assignedTo", "Assigned To")}${th("progress", "Progress")}${th("status", "Status")}${th("createdOn", "Created On")}${th("modifiedOn", "Modified On")}<th class="menu"></th></tr></thead>
        <tbody>${items.map((h) => html`<tr key=${h.id} class=${focus === h.id ? "sel" : ""} onClick=${() => setFocus(h.id)}>
          <td class="chk" onClick=${(e) => e.stopPropagation()}><input type="checkbox" aria-label=${"Select " + h.holeNumber} checked=${sel.includes(h.id)} onChange=${(e) => setSel(e.target.checked ? [...sel, h.id] : sel.filter((x) => x !== h.id))} /></td>
          <td><a href=${"#/holes/" + h.id}>${h.holeNumber}</a> ${h.state !== "active" && html`<span class=${"badge " + h.state}>${h.state.toUpperCase()}</span>`}</td>
          <td>${h.activityName}</td><td>${h.assignedTo ? html`<span class="row" title=${h.assignedTo.name}><span class="avatar">${initials(h.assignedTo.name)}</span>${h.assignedTo.name}</span>` : html`<span class="muted">—</span>`}</td>
          <td><span class="progress" title=${h.progress + "%"}><i style=${`width:${h.progress}%`} /></span></td>
          <td><span class=${"status " + h.status}>${STATUS[h.status]}</span></td><td>${fmtDate(h.createdOn)}</td><td>${fmtDate(h.modifiedOn)}</td>
          <td class="menu"><${Menu} items=${rowMenu(h)} /></td></tr>`)}</tbody></table>`}</div>
    `}
  </div>
  <${Panel} open=${panel}>${tab === "dispatch" ? html`<${Section} title=${project.name}><div class="small muted">${project.description || ""}</div></${Section}>
    <div class="empty"><${Icon} name="folder" size="32" /><div>Select a sample dispatch to see more details.</div></div>`
    : html`<${HoleProperties} hole=${focusHole} project=${project} actions=${focusHole ? rowMenu(focusHole).filter((x) => ["Edit Name", "Change State", "Clone", "Delete"].includes(x.label)) : []}
      onExport=${() => setModal({ type: "export", holes: [focusHole] })} onTemplate=${(tid) => exportHoles(projectId, [focusHole.id], { templateId: tid })} />`}</${Panel}>
  ${modal?.type === "new" && html`<${CreateHole} project=${project} onClose=${() => setModal(null)} />`}
  ${modal?.type === "import" && html`<${ImportDialog} project=${project} onClose=${() => setModal(null)} onDone=${reload} />`}
  ${modal?.type === "state" && html`<${ChangeState} holes=${modal.holes} onClose=${() => setModal(null)} onDone=${reload} />`}
  ${modal?.type === "assign" && html`<${AssignModal} holes=${modal.holes} project=${project} onClose=${() => setModal(null)} onDone=${reload} />`}
  ${modal?.type === "clone" && html`<${CloneLoader} hole=${modal.hole} onClose=${() => setModal(null)} onDone=${(h) => navigate(`/holes/${h.id}`)} />`}
  ${modal?.type === "rename" && html`<${RenameHole} hole=${modal.hole} onClose=${() => setModal(null)} onDone=${reload} />`}
  ${modal?.type === "export" && html`<${ExportOptions} projectId=${projectId} count=${modal.holes.length} onClose=${() => setModal(null)} onExport=${(o) => exportHoles(projectId, modal.holes.map((h) => h.id), o)} />`}
  ${modal?.type === "delete" && html`<${TypedDelete} title="Delete Drill Hole" what="drill hole" name=${modal.hole.holeNumber} onClose=${() => setModal(null)}
    onConfirm=${() => api.del(`/holes/${modal.hole.id}?confirm=${encodeURIComponent(modal.hole.holeNumber)}`).then(() => { toast(`Deleted ${modal.hole.holeNumber}`); reload(); })} />`}
  </div>`;
}
