// SCR-30/31 Export Templates: collection + two-step editor (Name Your / Configure Your Export Template).
import { html, useState, useEffect, api, useLoad, Loading, ErrorBox, Icon, Pager, Search, PageHead, Empty, Menu, Modal, Field, Panel, Section,
  TypedDelete, fmtDate, navigate, toast, toastError, useSort, sortBy } from "../lib.js";
import { DATE_FORMATS, QUOTING, ENCODINGS, datePreview, DestinationPicker, GridSelect } from "./drillholes.js";

const allCols = (f) => f.allColumns !== false && !(f.columns || []).length;

function NewTemplate({ onClose }) {
  const projects = useLoad(() => api.get("/projects?size=100"), []);
  const [pid, setPid] = useState(""); const [name, setName] = useState("");
  useEffect(() => { if (!pid && projects.data?.items[0]) setPid(projects.data.items[0].id); }, [projects.data]);
  const go = () => api.post("/export-templates", { projectId: pid, name }).then((t) => { onClose(); navigate(`/data/export-templates/${t.id}`); }, toastError);
  return html`<${Modal} title="New Export Template" icon="file" onClose=${onClose} footer=${html`<button class="btn text" onClick=${onClose}>Cancel</button><button class="btn primary" disabled=${!pid || !name.trim()} onClick=${go}>Create</button>`}>
    <${Field} label="Project" required><select value=${pid} onChange=${(e) => setPid(e.target.value)}>${(projects.data?.items || []).map((p) => html`<option key=${p.id} value=${p.id}>${p.name}</option>`)}</select></${Field}>
    <${Field} label="Type" required><select disabled><option>Drill Hole</option></select></${Field}>
    <${Field} label="Name" required><input autofocus value=${name} onInput=${(e) => setName(e.target.value)} /></${Field}>
  </${Modal}>`;
}

function Collection() {
  const [q, setQ] = useState(""); const [page, setPage] = useState(1); const [size, setSize] = useState(20);
  const [modal, setModal] = useState(null); const [focus, setFocus] = useState(null);
  const ld = useLoad(() => api.get(`/export-templates?q=${encodeURIComponent(q)}&page=${page}&size=${size}`), [q, page, size]);
  const [sort, th] = useSort("name");
  const items = ld.data?.items || []; const f = items.find((t) => t.id === focus);
  return html`<div class="page"><div class="page-body">
    <${PageHead} crumbs=${[{ label: "Export" }, { label: "Export Templates" }]} title="Export" tabs=${[{ label: "Export Templates", href: "/data/export-templates", active: true }]} />
    <div class="toolbar"><${Pager} page=${page} size=${size} total=${ld.data?.total || 0} onPage=${setPage} onSize=${(s) => { setSize(s); setPage(1); }} /><span class="spacer"></span>
      <${Search} value=${q} onInput=${(v) => { setQ(v); setPage(1); }} /><button class="btn primary" onClick=${() => setModal("new")}><${Icon} name="plus" />New</button></div>
    <div class="card">${ld.error ? html`<${ErrorBox} error=${ld.error} />` : !ld.data ? html`<${Loading} />` : !items.length ? html`<${Empty} icon="file" title="No Export Templates Matched Your Search." text="There are no results for the search." />`
      : html`<table class="grid"><thead><tr>${th("name", "Name")}${th("description", "Description")}${th("projectName", "Project")}<th>Type</th>${th("createdOn", "Created On")}${th("modifiedOn", "Modified On")}<th class="menu"></th></tr></thead>
        <tbody>${sortBy(items, sort.key, sort.dir).map((t) => html`<tr key=${t.id ?? t.code ?? t.value ?? t.name} class=${focus === t.id ? "sel" : ""} onClick=${() => setFocus(t.id)}>
          <td><a href=${"#/data/export-templates/" + t.id}>${t.name}</a> ${t.shared ? "" : html`<span class="badge">PRIVATE</span>`}</td><td>${t.description}</td><td>${t.projectName}</td>
          <td><span class="row"><${Icon} name="db" size="14" />Drill Hole</span></td><td>${fmtDate(t.createdOn)}</td><td>${fmtDate(t.modifiedOn)}</td>
          <td class="menu"><${Menu} items=${[{ label: "Edit", icon: "edit", onClick: () => navigate("/data/export-templates/" + t.id) },
            { label: "Delete", icon: "trash", disabled: !t.canEdit, onClick: () => setModal({ del: t }) }]} /></td></tr>`)}</tbody></table>`}</div>
  </div>
  <${Panel} open=${true}>${f ? html`<${Section} title=${f.name}><dl><dt>Project</dt><dd>${f.projectName}</dd><dt>Created By</dt><dd>${f.createdBy}</dd>
      <dt>Files</dt><dd>${f.files.map((x) => x.name).join(", ") || "—"}</dd></dl></${Section}>` : html`<div class="empty"><div>Select an export template to see more details.</div></div>`}</${Panel}>
  ${modal === "new" && html`<${NewTemplate} onClose=${() => setModal(null)} />`}
  ${modal?.del && html`<${TypedDelete} title="Delete Export Template" what="export template" name=${modal.del.name} onClose=${() => setModal(null)}
    onConfirm=${() => api.del(`/export-templates/${modal.del.id}`).then(() => { toast("Export template deleted"); ld.reload(); })} />`}
  </div>`;
}

const typeBadge = (src, tables) => (src === "header" ? "HEADER" : src === "coordinates" ? "COORDINATES" : (tables.find((t) => t.id === src)?.special_type || "").toUpperCase() || "TABLE");

function Editor({ id }) {
  const ld = useLoad(() => api.get(`/export-templates/${id}`), [id]);
  const [d, setD] = useState(null); const [saving, setSaving] = useState(false);
  useEffect(() => { if (ld.data) setD(structuredClone(ld.data)); }, [ld.data]);
  const sources = useLoad(() => (ld.data ? api.get(`/projects/${ld.data.projectId}/schema`) : Promise.resolve(null)), [ld.data?.projectId]);
  if (ld.error) return html`<div class="page-body"><${ErrorBox} error=${ld.error} /></div>`;
  if (!d) return html`<${Loading} />`;
  const set = (p) => setD({ ...d, ...p });
  const bundles = sources.data?.activities || [];
  const headerFields = bundles.flatMap((b) => b.header.fields).filter((f, i, a) => a.findIndex((x) => x.id === f.id) === i);
  const tables = bundles.flatMap((b) => b.tables).filter((t, i, a) => a.findIndex((x) => x.id === t.id) === i);
  // OBS-024: merged "{Table}.{Column}" columns from other interval tables, and <sample_result_columns> on samples files
  const extraFor = (src) => {
    const t = tables.find((x) => x.id === src);
    if (!t || t.rule_type !== "interval") return [];
    return [...(t.special_type === "samples" ? [{ id: "<sample_result_columns>", name: "<sample_result_columns>", type: "grid" }] : []),
      ...tables.filter((o) => o.id !== src && o.rule_type === "interval").flatMap((o) => o.columns.map((c) => ({ id: `${o.id}.${c.id}`, name: `${o.name}.${c.name}`, type: c.type })))];
  };
  const defsFor = (src) => (src === "coordinates" ? [] : src === "header" ? headerFields : tables.find((t) => t.id === src)?.columns || []);
  const setFile = (i, p) => set({ files: d.files.map((f, j) => (j === i ? { ...f, ...p } : f)) });
  const dirty = JSON.stringify(d) !== JSON.stringify(ld.data);
  const save = async () => { setSaving(true); try { await api.put(`/export-templates/${id}`, d); toast("Export template saved"); ld.reload(); } catch (e) { toastError(e); } finally { setSaving(false); } };
  const addSource = (src, name) => set({ files: [...d.files, { name, source: src, columns: [] }] });
  const dropCol = (i, from, to) => {   // OBS-024 drag handles
    if (!from || from === to) return;
    const cols = [...(allCols(d.files[i]) ? defsFor(d.files[i].source).map((x) => x.id) : d.files[i].columns)].filter((x) => x !== from);
    cols.splice(cols.indexOf(to), 0, from); setFile(i, { columns: cols, allColumns: false });
  };
  const moveCol = (i, c, dir) => { const cols = [...(allCols(d.files[i]) ? defsFor(d.files[i].source).map((x) => x.id) : d.files[i].columns)]; const k = cols.indexOf(c), j = k + dir; if (j < 0 || j >= cols.length) return; [cols[k], cols[j]] = [cols[j], cols[k]]; setFile(i, { columns: cols, allColumns: false }); };
  return html`<div class="page-body">
    <${PageHead} crumbs=${[{ label: "Export", href: "/data/export-templates" }, { label: "Export Templates", href: "/data/export-templates" }, { label: d.name }]} title=${d.name}
      right=${html`<div class="row" style="margin-left:auto"><button class="btn primary" disabled=${!dirty || saving || !d.canEdit || !d.name.trim()} onClick=${save}>${saving ? "Saving…" : "Save"}</button></div>`} />
    <div class="banner"><a href="#/data/export-templates">‹ Back to Export Templates</a><span class="spacer"></span><b>Name Your Export Template</b> › <span>Configure Your Export Template</span></div>
    ${!d.canEdit && html`<div class="notice">Only the owner or an administrator can change this template.</div>`}
    <div class="editor"><div class="card"><div class="card-body">
      <${Field} label="Project"><input disabled value=${d.projectName} /></${Field}>
      <${Field} label="Type" required><input disabled value="Drill Hole" /></${Field}>
      <${Field} label="Name" required><input value=${d.name} onInput=${(e) => set({ name: e.target.value })} /></${Field}>
      <${Field} label="Code"><input value=${d.code} onInput=${(e) => set({ code: e.target.value })} /></${Field}>
      <${Field} label="Description"><textarea rows="2" value=${d.description} onInput=${(e) => set({ description: e.target.value })} /></${Field}>
      <label class="check"><input type="checkbox" checked=${d.shared} onChange=${(e) => set({ shared: e.target.checked })} />Make shared template</label>
      <${Field} label="Destination" required><${DestinationPicker} value=${d.destinations || ["csv"]} onChange=${(v) => set({ destinations: v })} /></${Field}>
      <${Field} label="File encoding"><select value=${d.encoding || "utf-8"} onChange=${(e) => set({ encoding: e.target.value })}>${Object.entries(ENCODINGS).map(([k, v]) => html`<option key=${k} value=${k}>${v}</option>`)}</select></${Field}>
      <${Field} label="CSV quoting"><select value=${d.quoting} onChange=${(e) => set({ quoting: e.target.value })}>${Object.entries(QUOTING).map(([k, v]) => html`<option key=${k} value=${k}>${v}</option>`)}</select></${Field}>
      <${Field} label="Grid" required><${GridSelect} value=${d.grid || "default"} onChange=${(v) => set({ grid: v })} /></${Field}>
      <${Field} label="Date Format"><select value=${d.dateFormat} onChange=${(e) => set({ dateFormat: e.target.value })}>${Object.entries(DATE_FORMATS).map(([k, v]) => html`<option key=${k} value=${k}>${v}</option>`)}</select>
        <span class="small muted">Please specify the format that dates are stored in the CSV files. Preview: ${datePreview(d.dateFormat)}</span></${Field}>
      <div class="section-title">Export Options</div>
      <label class="check"><input type="checkbox" checked=${d.includeFiles} onChange=${(e) => set({ includeFiles: e.target.checked })} />Include files</label>
      <label class="check"><input type="checkbox" checked=${d.includeMetadata} onChange=${(e) => set({ includeMetadata: e.target.checked })} />Include metadata</label>
      <label class="check"><input type="checkbox" checked=${d.includeChildFiles} onChange=${(e) => set({ includeChildFiles: e.target.checked })} />Include child table files</label>
      <label class="check"><input type="checkbox" checked=${d.includeSystemFields} onChange=${(e) => set({ includeSystemFields: e.target.checked })} />Include system fields</label>
      <label class="check"><input type="checkbox" checked=${d.includeId} onChange=${(e) => set({ includeId: e.target.checked })} />Include ID column</label>
    </div></div>
    <div class="card"><div class="card-body">
      <div class="row"><${Menu} left items=${[{ label: "Header", onClick: () => addSource("header", "Header") }, { label: "Coordinates", onClick: () => addSource("coordinates", "Coordinates") }, ...tables.map((t) => ({ label: t.name, onClick: () => addSource(t.id, t.name) }))]}
        trigger=${(o) => html`<button class="btn text" onClick=${o}><${Icon} name="plus" />Select Tables</button>`} />
        ${sources.loading && html`<span class="small muted">Loading tables…</span>`}
        ${!sources.loading && !bundles.length && html`<span class="small muted">This project has no activities yet.</span>`}</div>
      ${!d.files.length && html`<div class="muted small">No files yet — the default export (all tables, all columns) is used until you select tables.</div>`}
      ${d.files.map((f, i) => { const own = defsFor(f.source); const defs = [...own, ...extraFor(f.source)]; const cols = allCols(f) ? own.map((x) => x.id) : f.columns; const lab = f.labels || {};
        const relabel = (k, v) => setFile(i, { labels: { ...lab, [k]: v } });
        const keys = [["hole", "Hole Number"], ...(f.source === "coordinates" ? [["grid", "Grid"], ["x", "Easting"], ["y", "Northing"], ["z", "Elevation"]] :
          tables.find((t) => t.id === f.source)?.rule_type === "interval" ? [["from", "From"], ["to", "To"]] : tables.find((t) => t.id === f.source)?.rule_type === "depth" ? [["depth", "Depth"]] : [])];
        return html`<div class="section-block"><div class="row"><${Icon} name="file" /><input aria-label="File name" value=${f.name} onInput=${(e) => setFile(i, { name: e.target.value })} />
          <span class="badge special">${typeBadge(f.source, tables)}</span><span class="spacer"></span>
          <${Menu} items=${[{ label: "Remove file", icon: "trash", onClick: () => set({ files: d.files.filter((_, j) => j !== i) }) }]} /></div>
          ${keys.map(([k, n]) => html`<div class="row small" key=${k}><span class="muted" style="width:76px">${n}</span>
            <input aria-label=${`Label for ${n}`} placeholder=${n} value=${lab[k] || ""} onInput=${(e) => relabel(k, e.target.value)} /></div>`)}
          ${cols.map((c) => { const def = defs.find((x) => x.id === c); return def && html`<div class="row small dragrow" key=${c}
            onDragOver=${(e) => e.preventDefault()} onDrop=${(e) => { e.preventDefault(); dropCol(i, e.dataTransfer.getData("text/col"), c); }}>
            <span class="drag" draggable="true" aria-hidden="true" title="Drag to reorder" onDragStart=${(e) => e.dataTransfer.setData("text/col", c)}>⠿</span><button class="iconbtn" aria-label="Move up" onClick=${() => moveCol(i, c, -1)}>▲</button><button class="iconbtn" aria-label="Move down" onClick=${() => moveCol(i, c, 1)}>▼</button>
            <span class="muted" style="width:32px">${def.type === "numeric" ? "123" : def.type === "list" ? "≣" : def.type === "grid" ? "▦" : "ABC"}</span>
            <input aria-label=${`Label for ${def.name}`} placeholder=${def.name} value=${lab[c] || ""} onInput=${(e) => relabel(c, e.target.value)} /><span class="spacer"></span>
            <button class="iconbtn" aria-label="Remove column" onClick=${() => setFile(i, { columns: cols.filter((x) => x !== c), allColumns: false })}><${Icon} name="x" size="14" /></button></div>`; })}
          <${Menu} left items=${defs.filter((x) => !cols.includes(x.id)).map((x) => ({ label: x.name, onClick: () => setFile(i, { columns: [...cols, x.id], allColumns: false }) }))}
            trigger=${(o) => html`<button class="btn text" onClick=${o}><${Icon} name="plus" />Select Columns</button>`} /></div>`; })}
    </div></div></div>
    <div class="card" style="margin-top:12px"><div class="card-title">Properties</div><div class="card-body"><dl class="small">
      <dt>Destination</dt><dd>${(d.destinations || ["csv"]).map((x) => (x === "csv" ? "CSV Files" : "Excel Files")).join(", ")}</dd>
      <dt>File encoding</dt><dd>${ENCODINGS[d.encoding || "utf-8"]}</dd><dt>CSV quoting</dt><dd>${QUOTING[d.quoting] || d.quoting}</dd>
      <dt>Date Format</dt><dd>${DATE_FORMATS[d.dateFormat] || d.dateFormat}</dd>
      <dt>Options</dt><dd>${[["includeFiles", "Files"], ["includeMetadata", "Metadata"], ["includeChildFiles", "Child table files"], ["includeSystemFields", "System fields"], ["includeId", "ID column"]].filter(([k]) => d[k]).map(([, l]) => l).join(", ") || "None"}</dd>
      <dt>Files</dt><dd>${d.files.length}</dd><dt>Shared</dt><dd>${d.shared ? "Yes" : "No"}</dd></dl></div></div></div>`;
}

export function ExportTemplatesPage({ path }) {
  const id = path.split("/")[3];
  return id ? html`<${Editor} key=${id} id=${id} />` : html`<${Collection} />`;
}
