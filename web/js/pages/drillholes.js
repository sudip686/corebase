// SCR-04 Drill Holes register: filters, New, Import, bulk Export / Change State, row menu, properties.
import { html, useState, useEffect, useRef, api, useLoad, Loading, ErrorBox, Icon, Pager, Search, PageHead, Panel, Section, Menu, Modal, Field,
  TypedDelete, Empty, fmtDate, fmtDateTime, navigate, toast, toastError, STATUS, STATE, fileUrl, useSort, sortBy } from "../lib.js";

export async function watchJob(job, label) {
  toast("Your job has been successfully submitted. Please visit the Jobs page.");
  for (let i = 0; i < 120; i++) {
    await new Promise((r) => setTimeout(r, 1500));
    const j = await api.get(`/jobs/${job.id}`);
    if (j.status === "succeeded") { toast(`${j.name}: ${j.summary || "done"}`); if (j.outputFileId) window.location.href = fileUrl(j.outputFileId); return j; }
    if (j.status === "failed") { toast(`${j.name}: ${j.summary}`, "error"); return j; }
  }
  return null;
}

export function exportHoles(projectId, holeIds, opts) {
  return api.post(`/projects/${projectId}/exports`, { holeIds, ...opts }, { headers: { "Idempotency-Key": crypto.randomUUID() } })
    .then((j) => watchJob(j, "Export"), toastError);
}

export function ExportOptions({ count, onClose, onExport }) {
  const [quoting, setQuoting] = useState("minimal"); const [dateFormat, setDateFormat] = useState("iso");
  return html`<${Modal} title="Export Options" icon="download" onClose=${onClose} footer=${html`<button class="btn text" onClick=${onClose}>Cancel</button>
    <button class="btn primary" onClick=${() => { onExport({ quoting, dateFormat }); onClose(); }}>Export</button>`}>
    <div class="muted">${count} drill hole${count === 1 ? "" : "s"} will be exported as CSV files in a ZIP.</div>
    <${Field} label="CSV quoting"><select value=${quoting} onChange=${(e) => setQuoting(e.target.value)}><option value="minimal">Only when needed</option><option value="all">All values</option></select></${Field}>
    <${Field} label="Date Format"><select value=${dateFormat} onChange=${(e) => setDateFormat(e.target.value)}><option value="iso">yyyy-MM-dd</option><option value="mdy">MM/dd/yyyy</option></select>
      <span class="small muted">Preview: ${dateFormat === "iso" ? new Date().toISOString().slice(0, 10) : new Date().toLocaleDateString("en-US", { month: "2-digit", day: "2-digit", year: "numeric" })}</span></${Field}>
    <div class="small muted">Download links expire after 3 days.</div>
  </${Modal}>`;
}

export function ChangeState({ holes, onClose, onDone }) {
  const cur = holes.length === 1 ? holes[0].state : null;
  const options = Object.keys(STATE).filter((k) => k !== cur);
  const [state, setState] = useState(options[0]);
  const go = () => api.post("/holes/state", { holeIds: holes.map((h) => h.id), state }).then(() => { toast(`State changed to ${STATE[state]}`); onDone(); onClose(); }, toastError);
  return html`<${Modal} title="Change State" icon="state" onClose=${onClose} footer=${html`<button class="btn text" onClick=${onClose}>Cancel</button><button class="btn primary" onClick=${go}>Change</button>`}>
    <div>${holes.length === 1 ? html`<b>${holes[0].holeNumber}</b> is set to ${cur.toUpperCase()}` : `${holes.length} drill holes selected`}</div>
    <${Field} label="New State"><select value=${state} onChange=${(e) => setState(e.target.value)}>${options.map((k) => html`<option value=${k}>${k.toUpperCase()}</option>`)}</select></${Field}>
  </${Modal}>`;
}

export function CloneHole({ hole, tables, onClose, onDone }) {
  const [sel, setSel] = useState(tables.map((t) => t.id)); const [files, setFiles] = useState(true); const [busy, setBusy] = useState(false);
  const go = async () => { setBusy(true); try { const h = await api.post(`/holes/${hole.id}/clone`, { tableIds: sel, cloneFiles: files }); toast(`Cloned to ${h.holeNumber}`); onClose(); onDone(h); } catch (e) { toastError(e); setBusy(false); } };
  return html`<${Modal} title="Clone" icon="copy" onClose=${onClose} footer=${html`<button class="btn text" onClick=${onClose}>Cancel</button><button class="btn primary" disabled=${busy} onClick=${go}>Clone</button>`}>
    <div>Select the tables you'd like to include from <b>${hole.holeNumber}</b> in the cloned drill hole</div>
    <${Field} label=${"Select Tables" + (sel.length > 1 ? " (Multiple)" : "")}>${tables.map((t) => html`<label class="check"><input type="checkbox" checked=${sel.includes(t.id)}
      onChange=${(e) => setSel(e.target.checked ? [...sel, t.id] : sel.filter((x) => x !== t.id))} />${t.name}</label>`)}${!tables.length && html`<span class="muted small">No tables in this activity.</span>`}</${Field}>
    <label class="check"><input type="checkbox" checked=${files} onChange=${(e) => setFiles(e.target.checked)} />Clone files</label>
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
  const [activityId, setA] = useState(project.activities[0]?.id || ""); const [busy, setBusy] = useState(false);
  const go = async () => { setBusy(true); try { const h = await api.post(`/projects/${project.id}/holes`, { activityId }); onClose(); navigate(`/holes/${h.id}`); } catch (e) { toastError(e); setBusy(false); } };
  return html`<${Modal} title="Create Drill Hole" icon="plus" onClose=${onClose} footer=${html`<button class="btn text" onClick=${onClose}>Cancel</button><button class="btn primary" disabled=${!activityId || busy} onClick=${go}>Create</button>`}>
    ${project.activities.length ? html`<${Field} label="Activity" required><select value=${activityId} onChange=${(e) => setA(e.target.value)}>${project.activities.map((a) => html`<option value=${a.id}>${a.name}</option>`)}</select></${Field}>
      <div class="small muted">The hole number is assigned automatically (for example ${project.activities.find((a) => a.id === activityId)?.prefix || "MX"}-000). You can rename it later.</div>`
      : html`<div class="notice">This project has no activities. An administrator must add one in Site Settings → Projects.</div>`}
  </${Modal}>`;
}

function ImportDialog({ project, onClose, onDone }) {
  const [files, setFiles] = useState([]); const [over, setOver] = useState(false); const [activityId, setA] = useState(project.activities[0]?.id || "");
  const input = useRef();
  const add = (list) => setFiles((f) => [...f, ...[...list].filter((x) => x.name.toLowerCase().endsWith(".csv"))]);
  const go = async () => {
    const fd = new FormData(); fd.append("activityId", activityId); files.forEach((f) => fd.append("files", f));
    try { const j = await api.post(`/projects/${project.id}/imports`, fd, { headers: { "Idempotency-Key": crypto.randomUUID() } }); onClose(); await watchJob(j, "Import"); onDone(); }
    catch (e) { toastError(e); }
  };
  return html`<${Modal} title="Import" icon="upload" wide onClose=${onClose} footer=${html`<button class="btn text" onClick=${onClose}>Cancel</button><button class="btn primary" disabled=${!files.length || !activityId} onClick=${go}>Import</button>`}>
    <div class="row"><${Field} label="Type"><select disabled><option>Drill hole</option></select></${Field}>
      <${Field} label="Project"><select disabled><option>${project.name}</option></select></${Field}>
      <${Field} label="Activity" required><select value=${activityId} onChange=${(e) => setA(e.target.value)}>${project.activities.map((a) => html`<option value=${a.id}>${a.name}</option>`)}</select></${Field}></div>
    <div class=${"dropzone" + (over ? " over" : "")} onDragOver=${(e) => { e.preventDefault(); setOver(true); }} onDragLeave=${() => setOver(false)}
      onDrop=${(e) => { e.preventDefault(); setOver(false); add(e.dataTransfer.files); }}>
      <${Icon} name="upload" size="28" /><div>Drag & Drop CSV file(s) here or <a onClick=${() => input.current.click()}>browse</a>.</div>
      <input ref=${input} type="file" accept=".csv" multiple hidden onChange=${(e) => add(e.target.files)} /></div>
    ${files.length > 0 && html`<div>${files.map((f, i) => html`<div class="row small"><${Icon} name="file" />${f.name}<span class="muted">${(f.size / 1024).toFixed(1)} KB</span>
      <button class="iconbtn" aria-label="Remove" onClick=${() => setFiles(files.filter((_, j) => j !== i))}><${Icon} name="x" size="14" /></button></div>`)}</div>`}
    <div class="small muted">Header file: <code>HoleID</code> + header field names. Interval file: <code>HoleID, From, To</code> + column names. Columns are matched by name; nothing is imported if any row has an error — download the log from Events → Jobs.</div>
  </${Modal}>`;
}

function FilterPopover({ project, filters, onApply }) {
  const [open, setOpen] = useState(false); const [f, setF] = useState(filters);
  useEffect(() => setF(filters), [filters, open]);
  const toggleState = (s) => setF({ ...f, states: f.states.includes(s) ? f.states.filter((x) => x !== s) : [...f.states, s] });
  return html`<span class="menu-wrap"><button class="btn" onClick=${() => setOpen(!open)}><${Icon} name="filter" />Filter<${Icon} name="chevd" size="14" /></button>
    ${open && html`<div class="menu" style="width:280px;padding:12px;display:flex;flex-direction:column;gap:10px">
      <${Field} label="Activities"><select value=${f.activityId} onChange=${(e) => setF({ ...f, activityId: e.target.value })}><option value="">All</option>${project.activities.map((a) => html`<option value=${a.id}>${a.name}</option>`)}</select></${Field}>
      <${Field} label=${"State" + (f.states.length > 1 ? " (Multiple)" : "")}>${Object.entries(STATE).map(([k, v]) => html`<label class="check"><input type="checkbox" checked=${f.states.includes(k)} onChange=${() => toggleState(k)} />${v}</label>`)}</${Field}>
      <div class="row"><button class="btn text" onClick=${() => setF({ activityId: "", states: ["active", "locked"] })}>Clear All</button><span class="spacer"></span>
        <button class="btn text" onClick=${() => setOpen(false)}>Cancel</button><button class="btn primary" onClick=${() => { onApply(f); setOpen(false); }}>Apply</button></div>
    </div>`}</span>`;
}

export function HoleProperties({ hole, project }) {
  const { data: ev } = useLoad(() => (hole ? api.get(`/events?holeId=${hole.id}&size=10`) : Promise.resolve(null)), [hole?.id]);
  if (!hole) return html`<${Section} title=${project.name}><div class="small muted">${project.description || ""}</div></${Section}>
    <div class="empty"><${Icon} name="folder" size="32" /><div>Select a drill hole to see more details.</div></div>`;
  return html`<${Section} title="Map View"><div class="muted small">No Coordinates</div></${Section}>
    <${Section} title=${hole.holeNumber}><dl>
      <dt>Activity</dt><dd>${hole.activityName}</dd><dt>Status</dt><dd>${STATUS[hole.status]}</dd><dt>State</dt><dd>${STATE[hole.state]}</dd>
      <dt>Created By</dt><dd>${hole.createdBy}</dd><dt>Created On</dt><dd>${fmtDateTime(hole.createdOn)}</dd>
      <dt>Modified By</dt><dd>${hole.modifiedBy}</dd><dt>Modified On</dt><dd>${fmtDateTime(hole.modifiedOn)}</dd></dl></${Section}>
    <${Section} title="Related Events" initial=${false}>${(ev?.items || []).map((e) => html`<div><b>${e.description}</b><div class="muted">${e.user} · ${fmtDateTime(e.date)}</div></div>`)}
      ${ev && !ev.items.length && html`<div class="muted">No events.</div>`}</${Section}>`;
}

export function DrillHolesPage({ projectId, user }) {
  const proj = useLoad(() => api.get(`/projects/${projectId}`), [projectId]);
  const [q, setQ] = useState(""); const [qd, setQd] = useState(""); const [page, setPage] = useState(1); const [size, setSize] = useState(20);
  const [filters, setFilters] = useState({ activityId: "", states: ["active", "locked"] });
  const [sel, setSel] = useState([]); const [focus, setFocus] = useState(null); const [panel, setPanel] = useState(true);
  const [modal, setModal] = useState(null);
  useEffect(() => { const t = setTimeout(() => { setQd(q); setPage(1); }, 250); return () => clearTimeout(t); }, [q]);
  const holes = useLoad(() => api.get(`/projects/${projectId}/holes?q=${encodeURIComponent(qd)}&page=${page}&size=${size}&activityId=${filters.activityId}&states=${filters.states.join(",")}`),
    [projectId, qd, page, size, filters]);
  const [sort, th] = useSort("holeNumber");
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
    { label: "Export", icon: "download", onClick: () => setModal({ type: "export", holes: [h] }) },
    { label: "Clone", icon: "copy", disabled: !canEdit, onClick: () => setModal({ type: "clone", hole: h }) },
    { label: "Delete", icon: "trash", disabled: !canEdit || h.state === "locked", onClick: () => setModal({ type: "delete", hole: h }) }];
  return html`<div class="page"><div class="page-body">
    <${PageHead} crumbs=${[{ label: "Projects", href: "/projects" }, { label: project.name, href: `/projects/${projectId}/drillhole` }, { label: "Drill Holes" }]}
      title=${project.name} tabs=${[{ label: "Drill Holes", href: `/projects/${projectId}/drillhole`, active: true }, { label: "Sample Dispatch", href: `/projects/${projectId}/drillhole?tab=dispatch` }]}
      right=${html`<button class="iconbtn" aria-label="Toggle properties" onClick=${() => setPanel(!panel)}><${Icon} name=${panel ? "chevr" : "chevl"} /></button>`} />
    <div class="toolbar"><${Pager} page=${page} size=${size} total=${total} onPage=${setPage} onSize=${(s) => { setSize(s); setPage(1); }} />
      ${sel.length > 0 && html`<span class="small muted">${sel.length}/${total} Drill Holes Selected</span>`}
      <span class="spacer"></span><${Search} value=${q} onInput=${setQ} /><${FilterPopover} project=${project} filters=${filters} onApply=${(f) => { setFilters(f); setPage(1); }} />
      ${canEdit && html`<button class="btn outline" onClick=${() => setModal({ type: "import" })}><${Icon} name="upload" />Import</button>
        <button class="btn primary" onClick=${() => setModal({ type: "new" })}><${Icon} name="plus" />New</button>`}</div>
    ${sel.length > 0 && html`<div class="bulkbar">
      <button class="btn" disabled=${sel.length !== 1 || !canEdit} onClick=${() => setModal({ type: "rename", hole: selected[0] })}><${Icon} name="edit" />Edit Name</button>
      <button class="btn" disabled=${!canEdit} onClick=${() => setModal({ type: "state", holes: selected })}><${Icon} name="state" />Change State</button>
      <button class="btn" onClick=${() => setModal({ type: "export", holes: selected })}><${Icon} name="download" />Export</button>
      <button class="btn" disabled=${sel.length !== 1 || !canEdit} onClick=${() => setModal({ type: "clone", hole: selected[0] })}><${Icon} name="copy" />Clone</button>
      <button class="btn" disabled=${sel.length !== 1 || !canEdit} onClick=${() => setModal({ type: "delete", hole: selected[0] })}><${Icon} name="trash" />Delete</button></div>`}
    <div class="card">${holes.error ? html`<${ErrorBox} error=${holes.error} />` : !items.length && !holes.loading ?
      (qd || filters.activityId ? html`<${Empty} title="No Drill Holes Matched Your Search." text="There are no results for the search." />`
        : html`<${Empty} icon="db" title="There Are No Drill Holes in This Project" text="Create some drill holes to get started." />`) :
      html`<table class="grid"><thead><tr>
        <th class="chk"><input type="checkbox" aria-label="Select all" checked=${items.length > 0 && sel.length === items.length} onChange=${(e) => setSel(e.target.checked ? items.map((h) => h.id) : [])} /></th>
        ${th("holeNumber", "Hole Number")}${th("activityName", "Activity")}<th>Assigned To</th>${th("progress", "Progress")}${th("status", "Status")}${th("createdOn", "Created On")}${th("modifiedOn", "Modified On")}<th class="menu"></th></tr></thead>
        <tbody>${sortBy(items, sort.key, sort.dir).map((h) => html`<tr class=${focus === h.id ? "sel" : ""} onClick=${() => setFocus(h.id)}>
          <td class="chk" onClick=${(e) => e.stopPropagation()}><input type="checkbox" aria-label=${"Select " + h.holeNumber} checked=${sel.includes(h.id)} onChange=${(e) => setSel(e.target.checked ? [...sel, h.id] : sel.filter((x) => x !== h.id))} /></td>
          <td><a href=${"#/holes/" + h.id}>${h.holeNumber}</a> ${h.state !== "active" && html`<span class=${"badge " + h.state}>${h.state.toUpperCase()}</span>`}</td>
          <td>${h.activityName}</td><td class="muted">—</td>
          <td><span class="progress" title=${h.progress + "%"}><i style=${`width:${h.progress}%`} /></span></td>
          <td><span class=${"status " + h.status}>${STATUS[h.status]}</span></td><td>${fmtDate(h.createdOn)}</td><td>${fmtDate(h.modifiedOn)}</td>
          <td class="menu"><${Menu} items=${rowMenu(h)} /></td></tr>`)}</tbody></table>`}</div>
  </div>
  <${Panel} open=${panel}><${HoleProperties} hole=${focusHole} project=${project} /></${Panel}>
  ${modal?.type === "new" && html`<${CreateHole} project=${project} onClose=${() => setModal(null)} />`}
  ${modal?.type === "import" && html`<${ImportDialog} project=${project} onClose=${() => setModal(null)} onDone=${reload} />`}
  ${modal?.type === "state" && html`<${ChangeState} holes=${modal.holes} onClose=${() => setModal(null)} onDone=${reload} />`}
  ${modal?.type === "clone" && html`<${CloneLoader} hole=${modal.hole} onClose=${() => setModal(null)} onDone=${(h) => navigate(`/holes/${h.id}`)} />`}
  ${modal?.type === "rename" && html`<${RenameHole} hole=${modal.hole} onClose=${() => setModal(null)} onDone=${reload} />`}
  ${modal?.type === "export" && html`<${ExportOptions} count=${modal.holes.length} onClose=${() => setModal(null)} onExport=${(o) => exportHoles(projectId, modal.holes.map((h) => h.id), o)} />`}
  ${modal?.type === "delete" && html`<${TypedDelete} title="Delete Drill Hole" what="drill hole" name=${modal.hole.holeNumber} onClose=${() => setModal(null)}
    onConfirm=${() => api.del(`/holes/${modal.hole.id}?confirm=${encodeURIComponent(modal.hole.holeNumber)}`).then(() => { toast(`Deleted ${modal.hole.holeNumber}`); reload(); })} />`}
  </div>`;
}
