// SCR-50 Site Settings + library collections and builders (Lists, Tables, Headers, Activities, Projects, Users).
import { BoundariesPage } from "./boundaries.js";
import { AiSettings } from "./ai.js";
import { SamplingSettings } from "./sampling.js";
import { ValidationsList, ValidationEditor } from "./validations.js";
import { html, useState, useEffect, useRef, session, api, useLoad, Loading, ErrorBox, Icon, PageHead, Empty, Menu, Modal, Field, Search, Section, Panel, Pager,
  TypedDelete, fmtDate, fmtDateTime, initials, download, downloadCsv, navigate, toast, toastError, useSort, sortBy , AuthImage } from "../lib.js";

const KINDS = {
  lists: { group: "Logging", label: "Lists", one: "List", api: "/config/lists" },
  tables: { group: "Logging", label: "Tables", one: "Table", api: "/config/tables" },
  fields: { group: "Logging", label: "Fields", one: "Field", api: "/config/fields" },
  headers: { group: "Logging", label: "Headers", one: "Header", api: "/config/headers" },
  activities: { group: "Activities and Projects", label: "Activities", one: "Activity", api: "/config/activities" },
  projects: { group: "Activities and Projects", label: "Projects", one: "Project", api: "/projects?size=100" },
  grids: { group: "Activities and Projects", label: "Grids", one: "Grid", api: "/grids" },
  groups: { group: "Activities and Projects", label: "Activity Groups", one: "Group", api: "/config/groups" },
  users: { group: "Account", label: "Users", one: "User", api: "/users" },
  categories: { group: "Account", label: "Categories", one: "Category", api: "/config/categories" },
};
const GROUP_TABS = { Logging: ["lists", "tables", "fields", "headers"], "Activities and Projects": ["activities", "groups", "projects", "grids"], Account: ["users", "categories"] };
const TYPES = [["text", "Text"], ["numeric", "Numeric"], ["checkbox", "Checkbox"], ["list", "List"], ["date", "Date"], ["file", "File"]];
const RULES = { interval: "Interval", depth: "Depth", data: "Data" };

function Cards() {
  const ai = useLoad(() => api.get("/ai/status").catch(() => ({ online: false })), []);
  const card = (title, desc, links, disabled) => html`<div class=${"card" + (disabled ? " disabled" : "")}><div class="card-title">${title}</div>
    <div class="card-body"><div class="muted small">${desc}</div><div class="links small">${links.map(([l, h]) => (h ? html`<a href=${"#" + h}>${l}</a>` : html`<a class="muted" title="Planned" onClick=${() => toast(`${l} is planned for a later milestone.`)}>${l}</a>`))}</div></div></div>`;
  return html`<div class="page-body"><${PageHead} crumbs=${[{ label: "Site Settings" }]} title="Site Settings" />
    <div class="cards6">
      ${card("Logging", "Configure your site lists, tables, fields, and headers.", [["Lists", "/configuration/lists"], ["Tables", "/configuration/tables"], ["Fields", "/configuration/fields"], ["Headers", "/configuration/headers"]])}
      ${card("Sampling", "Configure your site sampling workflows.", [["Sample Lists", "/configuration/sampling?tab=analytes"], ["Dispatch Fields", "/configuration/fields?scope=dispatch"], ["Lab Services", "/configuration/sampling?tab=services"], ["Reference Material", "/configuration/sampling?tab=crms"], ["Analysis Workflows", "/configuration/sampling?tab=workflows"]])}
      ${card("Validations and Workflows", "Configure your site validations and workflows.", [["Validations", "/configuration/validations"]])}
      ${card("Activities and Projects", "Configure your site activities and projects.", [["Activities", "/configuration/activities"], ["Activity Groups", "/configuration/groups"], ["Projects", "/configuration/projects"], ["Grids", "/configuration/grids"]])}
      <div class="card"><div class="card-title">Integrations</div><div class="card-body"><div class="muted small">Configure your site integrations.</div>
        <div class="links small"><a href="#/configuration/ai">AI Assistant</a> <span class=${"badge " + (ai.data?.online ? "ok" : ai.data?.enabled ? "bad" : "")}>${ai.data?.online ? "CONNECTED" : ai.data?.enabled ? "DISCONNECTED" : "NOT CONFIGURED"}</span></div></div></div>
      ${card("Account", "Configure your site users and categories.", [["Users", "/configuration/users"], ["Categories", "/configuration/categories"], ["Feedback", "/configuration/feedback"], ["Tech Previews"]])}
    </div></div>`;
}

function Collection({ kind, scope = "" }) {
  const k = KINDS[kind]; const { data, error, loading, reload } = useLoad(() => api.get(k.api), [kind]);
  // C22: Sampling → Dispatch Fields = fields used by the analysis workflows' dispatch headers
  const sc = useLoad(() => (scope === "dispatch" ? api.get("/sampling/config") : Promise.resolve(null)), [scope]);
  const dispatchIds = scope === "dispatch" ? new Set((sc.data?.workflows || []).flatMap((w) => (w.header?.fields || []).map((f) => f.id))) : null;
  const [q, setQ] = useState(""); const [focus, setFocus] = useState(null); const [del, setDel] = useState(null); const [newUser, setNewUser] = useState(false); const [newGrid, setNewGrid] = useState(false); const [newGroup, setNewGroup] = useState(false); const [membersOf, setMembersOf] = useState(null); const [renameCat, setRenameCat] = useState(null);
  const [sort, th] = useSort("name");
  const tabs = GROUP_TABS[k.group].map((t) => ({ label: KINDS[t].label, href: `/configuration/${t}`, active: t === kind }));
  const [cat, setCat] = useState(""); const [page, setPage] = useState(1); const [size, setSize] = useState(20); const [checked, setChecked] = useState([]);
  const items = (data?.items || []).filter((x) => (!dispatchIds || dispatchIds.has(x.id)) && (!q || (x.name + " " + (x.description || "") + " " + (x.email || "")).toLowerCase().includes(q.toLowerCase())) && (!cat || x.category === cat));
  const cats = [...new Set((data?.items || []).map((x) => x.category).filter(Boolean))].sort();
  // OBS-029: Show/pager over the sorted collection
  const pageItems = sortBy(items, sort.key, sort.dir).slice((page - 1) * size, page * size);
  const open = (x) => navigate(`/configuration/${kind}/${x.id}`);
  const remove = (x) => api.del(kind === "categories" ? `/config/categories/${encodeURIComponent(x.name)}` : kind === "groups" ? `/config/groups/${x.id}` : kind === "grids" ? `/config/grids/${x.id}` : kind === "projects" ? `/projects/${x.id}?confirm=${encodeURIComponent(x.name)}` : `${k.api}/${x.id}`).then(() => { toast(`Deleted ${x.name}`); reload(); });
  const f = items.find((x) => x.id === focus);
  const clone = (x) => api.post(kind === "projects" ? `/projects/${x.id}/clone` : `/config/${kind}/${x.id}/clone`).then((r) => { toast(`Cloned to ${r.name}`); reload(); }, toastError);
  return html`<div class="page"><div class="page-body">
    <${PageHead} crumbs=${[{ label: "Site Settings", href: "/configuration" }, { label: k.group }]} title=${k.group} tabs=${tabs} />
    <div class="toolbar"><${Pager} page=${page} size=${size} total=${items.length} onPage=${setPage} onSize=${(x) => { setSize(x); setPage(1); }} />
      <span class="spacer"></span>${checked.length > 0 && html`<span class="small">${checked.length} selected</span><button class="btn outline" onClick=${() => downloadCsv(`${k.label}.csv`,
        [["Name", "Description", "Category", "Modified On"], ...(data?.items || []).filter((x) => checked.includes(x.id)).map((x) => [x.name, x.description || "", x.category || "", x.modifiedOn || ""])])}><${Icon} name="download" />Export Selected</button>`}
      <${Search} value=${q} onInput=${(v) => { setQ(v); setPage(1); }} />
      ${cats.length > 0 && html`<${Menu} left items=${[{ label: (cat ? "" : "✓ ") + "All categories", onClick: () => { setCat(""); setPage(1); } }, "-", ...cats.map((c) => ({ label: (cat === c ? "✓ " : "") + c, onClick: () => { setCat(c); setPage(1); } }))]}
        trigger=${(t) => html`<button class=${"btn outline" + (cat ? " on" : "")} onClick=${(e) => { e.stopPropagation(); t(); }}><${Icon} name="filter" />Filter${cat ? `: ${cat}` : ""}<${Icon} name="chevd" size="14" /></button>`} />`}
      ${kind !== "fields" && html`<button class="btn primary" onClick=${() => (kind === "users" ? setNewUser(true) : kind === "grids" ? setNewGrid(true) : kind === "groups" ? setNewGroup(true) : kind === "categories" ? setRenameCat({ name: "", isNew: true }) : navigate(`/configuration/${kind}/new`))}><${Icon} name="plus" />New</button>
        ${["lists", "tables", "headers", "activities"].includes(kind) && html`<${Menu} items=${[{ label: "New Category", icon: "plus", onClick: () => setRenameCat({ name: "", isNew: true }) }]}
          trigger=${(t) => html`<button class="btn primary split" aria-label="More New options" onClick=${(e) => { e.stopPropagation(); t(); }}><${Icon} name="chevd" size="14" /></button>`} />`}`}</div>
    <div class="card">${loading && !data ? html`<${Loading} />` : error ? html`<${ErrorBox} error=${error} />` : !items.length ? html`<${Empty} title=${`No ${k.label} Matched Your Search.`} />` :
      kind === "categories" ? html`<table class="grid"><thead><tr>${th("name", "Name")}${th("used", "Used by")}<th class="menu"></th></tr></thead>
        <tbody>${pageItems.map((c) => html`<tr key=${c.id ?? c.code ?? c.value ?? c.name}><td>${c.name}</td><td>${c.used} item(s)</td>
          <td class="menu"><${Menu} items=${[{ label: "Rename", icon: "edit", onClick: () => setRenameCat(c) }, { label: "Delete", icon: "trash", disabled: c.used > 0, onClick: () => setDel(c) }]} /></td></tr>`)}</tbody></table>`
      : kind === "groups" ? html`<table class="grid"><thead><tr>${th("name", "Name")}<th>Users</th><th>Tables</th><th class="menu"></th></tr></thead>
        <tbody>${pageItems.map((gr) => html`<tr key=${gr.id ?? gr.code ?? gr.value ?? gr.name}><td>${gr.name}</td><td>${gr.members.map((m) => m.name).join(", ") || html`<span class="muted">—</span>`}</td>
          <td class="small">${gr.tables.map((t) => `${t.name} (${t.access.toUpperCase()})`).join(", ") || html`<span class="muted">—</span>`}</td>
          <td class="menu"><${Menu} items=${[{ label: "Users", icon: "user", onClick: () => setMembersOf(gr) }, { label: "Delete", icon: "trash", onClick: () => setDel(gr) }]} /></td></tr>`)}</tbody></table>`
      : kind === "grids" ? html`<table class="grid"><thead><tr>${th("name", "Name")}${th("code", "Code")}<th>Type</th><th>Definition</th><th class="menu"></th></tr></thead>
        <tbody>${pageItems.map((g) => html`<tr key=${g.id ?? g.code ?? g.value ?? g.name}><td>${g.name}</td><td>${g.code}</td><td>${g.geographic ? "Geographic (lat/long)" : "Projected"}</td>
          <td class="small muted">${g.proj4}</td><td class="menu"><${Menu} items=${[{ label: "Delete", icon: "trash", onClick: () => setDel(g) }]} /></td></tr>`)}</tbody></table>`
      : kind === "fields" ? html`<table class="grid"><thead><tr>${th("name", "Name")}${th("type", "Type")}<th>Required</th><th>List</th><th>Bounds</th><th>Used In</th></tr></thead>
        <tbody>${pageItems.map((f) => html`<tr key=${f.id ?? f.code ?? f.value ?? f.name}><td>${f.name}</td><td>${TYPES.find(([t]) => t === f.type)?.[1] || f.type}</td><td>${f.required ? "Yes" : ""}</td><td>${f.list}</td>
          <td class="muted">${f.min != null || f.max != null ? `${f.min ?? "…"} – ${f.max ?? "…"}` : ""}</td>
          <td><a href=${`#/configuration/${f.usedIn.type === "header" ? "headers" : "tables"}/${f.usedIn.id}`}>${f.usedIn.type === "header" ? "Header" : "Table"}: ${f.usedIn.name}</a></td></tr>`)}</tbody></table>`
      : kind === "users" ? html`<table class="grid"><thead><tr><th class="chk"><input type="checkbox" aria-label="Select all" checked=${pageItems.length > 0 && pageItems.every((x) => checked.includes(x.id))} onChange=${(e) => setChecked(e.target.checked ? pageItems.map((x) => x.id) : [])} /></th><th></th>${th("name", "Name")}${th("email", "Email")}${th("subscription", "Subscription")}${th("period", "Period")}${th("expires", "Expires")}<th class="menu"></th></tr></thead>
        <tbody>${pageItems.map((u) => html`<tr key=${u.id} class=${focus === u.id ? "sel" : ""} onClick=${() => setFocus(u.id)}>
          <td class="chk" onClick=${(e) => e.stopPropagation()}><input type="checkbox" aria-label=${"Select " + u.name} checked=${checked.includes(u.id)} onChange=${(e) => setChecked(e.target.checked ? [...checked, u.id] : checked.filter((i) => i !== u.id))} /></td>
          <td><span class="avatar">${initials(u.name)}</span></td>
          <td><a onClick=${() => open(u)}>${u.name}</a> ${u.isAdmin && html`<span class="badge admin">ADMIN</span>`} ${u.expired && html`<span class="badge expired">EXPIRED</span>`}</td>
          <td>${u.email}</td><td>${u.subscription}</td><td>${u.periodLabel}</td><td>${u.expires ? fmtDate(u.expires) : ""}</td>
          <td class="menu"><${Menu} items=${[{ label: "Edit", icon: "edit", onClick: () => open(u) }]} /></td></tr>`)}</tbody></table>`
      : html`<table class="grid"><thead><tr><th class="chk"><input type="checkbox" aria-label="Select all" checked=${pageItems.length > 0 && pageItems.every((x) => checked.includes(x.id))} onChange=${(e) => setChecked(e.target.checked ? pageItems.map((x) => x.id) : [])} /></th>${th("name", "Name")}${th("description", "Description")}${kind !== "projects" ? th("category", "Category") : th("location", "Location")}
          ${kind === "tables" ? th("rule_type", "Type") : ""}${th(kind === "projects" ? "createdOn" : "created_at", "Created On")}${th(kind === "projects" ? "lastUpdated" : "updated_at", "Modified On")}<th class="menu"></th></tr></thead>
        <tbody>${pageItems.map((x) => html`<tr key=${x.id} class=${focus === x.id ? "sel" : ""} onClick=${() => setFocus(x.id)}>
          <td class="chk" onClick=${(e) => e.stopPropagation()}><input type="checkbox" aria-label=${"Select " + x.name} checked=${checked.includes(x.id)} onChange=${(e) => setChecked(e.target.checked ? [...checked, x.id] : checked.filter((i) => i !== x.id))} /></td>
          <td><a onClick=${() => open(x)}>${x.name}</a> ${x.special_type && x.special_type !== "none" && html`<span class="badge special">${x.special_type.toUpperCase()}</span>`}</td>
          <td>${x.description}</td><td>${kind === "projects" ? x.location : x.category}</td>${kind === "tables" && html`<td>${RULES[x.rule_type]}</td>`}
          <td>${fmtDate(x.created_at || x.createdOn)}</td><td>${fmtDate(x.updated_at || x.lastUpdated || x.modifiedOn)}</td>
          <td class="menu"><${Menu} items=${[{ label: "Edit", icon: "edit", onClick: () => open(x) }, { label: "Clone", icon: "copy", onClick: () => clone(x) }, { label: "Delete", icon: "trash", onClick: () => setDel(x) }]} /></td></tr>`)}</tbody></table>`}</div>
  </div>
  <${Panel} open=${true}>${f ? html`<${Section} title=${f.name}><dl><dt>Description</dt><dd>${f.description || "—"}</dd>${f.email && html`<dt>Email</dt><dd>${f.email}</dd>`}
      <dt>Created On</dt><dd>${fmtDate(f.created_at || f.createdOn)}</dd></dl><a onClick=${() => open(f)}>Open</a></${Section}>`
    : html`<div class="empty"><div>Select ${/^[aeiou]/i.test(k.one) ? "an" : "a"} ${k.one.toLowerCase()} to see more details.</div></div>`}</${Panel}>
  ${del && html`<${TypedDelete} title=${`Delete ${k.one}`} what=${k.one.toLowerCase()} name=${del.name} onClose=${() => setDel(null)} onConfirm=${() => remove(del)} />`}
  ${newUser && html`<${NewUser} onClose=${() => setNewUser(false)} onDone=${reload} />`}
  ${newGrid && html`<${NewGrid} onClose=${() => setNewGrid(false)} onDone=${reload} />`}
  ${newGroup && html`<${NewGroup} onClose=${() => setNewGroup(false)} onDone=${reload} />`}
  ${renameCat && html`<${CategoryModal} cat=${renameCat} onClose=${() => setRenameCat(null)} onDone=${reload} />`}
  ${membersOf && html`<${GroupMembers} group=${membersOf} onClose=${() => setMembersOf(null)} onDone=${reload} />`}
  </div>`;
}

// ------------------------------------------------------------------ shared builder frame
function Builder({ kind, title, step2, left, right, onSave, dirty, saving, usedIn, onDelete }) {
  const k = KINDS[kind];
  const cats = useLoad(() => api.get("/config/categories"), []);
  return html`<div class="page-body">
    <${PageHead} crumbs=${[{ label: "Site Settings", href: "/configuration" }, { label: k.group, href: `/configuration/${kind}` }, { label: title }]}
      title=${title} right=${html`<div class="row" style="margin-left:auto">
        ${onDelete && html`<button class="btn" onClick=${onDelete}><${Icon} name="trash" />Delete</button>`}
        <button class="btn primary" disabled=${!dirty || saving} onClick=${onSave}>${saving ? "Saving…" : "Save"}</button></div>`} />
    <datalist id="cb-categories">${(cats.data?.items || []).map((c) => html`<option key=${c.name} value=${c.name} />`)}</datalist>
    <div class="banner"><a href=${`#/configuration/${kind}`}>‹ Back to ${k.label}</a><span class="spacer"></span><b>Name Your ${k.one}</b> › <span>${step2}</span></div>
    <div class="editor"><div class="card"><div class="card-body">${left}
      ${usedIn && usedIn.length > 0 && html`<div><div class="section-title">Used In</div>${usedIn.map((u) => html`<div class="small">${u.type}: ${u.name}${u.detail ? " / " + u.detail : ""}</div>`)}</div>`}</div></div>
      <div class="card"><div class="card-body">${right}</div></div></div></div>`;
}

function useEditor(kind, id, blank) {
  const isNew = id === "new"; const k = KINDS[kind];
  const base = kind === "projects" ? "/projects" : k.api;
  const ld = useLoad(() => (isNew ? Promise.resolve(blank) : api.get(`${base}/${id}`)), [kind, id]);
  const [draft, setDraft] = useState(null); const [saving, setSaving] = useState(false);
  useEffect(() => { if (ld.data) setDraft(structuredClone(ld.data)); }, [ld.data]);
  const set = (patch) => setDraft((d) => ({ ...d, ...patch }));
  const dirty = draft && JSON.stringify(draft) !== JSON.stringify(ld.data);
  const save = async (body) => {
    setSaving(true);
    try {
      const r = isNew ? await api.post(base, body) : await api[kind === "projects" ? "patch" : "put"](`${base}/${id}`, body);
      toast(`${k.one} saved`); if (isNew) navigate(`/configuration/${kind}/${r.id}`); else ld.reload();
      return r;
    } catch (e) { toastError(e); } finally { setSaving(false); }
  };
  return { ld, draft, set, dirty, save, saving, isNew };
}

// ------------------------------------------------------------------ field/column definitions editor
function DefsEditor({ defs, onChange, lists, kind }) {
  const upd = (i, patch) => onChange(defs.map((d, j) => (j === i ? { ...d, ...patch } : d)));
  const move = (i, dir) => { const a = [...defs]; const j = i + dir; if (j < 0 || j >= a.length) return; [a[i], a[j]] = [a[j], a[i]]; onChange(a); };
  const types = kind === "column" ? TYPES.filter(([t]) => t !== "file") : TYPES;
  return html`<table class="deflist"><thead><tr><th></th><th>Name *</th><th>Type</th><th>Req.</th><th>List</th><th>Min</th><th>Max</th>${kind === "field" && html`<th>Section</th>`}<th title="Calculated value, e.g. {Thickness} * 2">Formula</th><th></th></tr></thead>
    <tbody>${defs.map((d, i) => html`<tr key=${d.id || i} class="dragrow" onDragOver=${(x) => x.preventDefault()}
      onDrop=${(x) => { x.preventDefault(); const from = +x.dataTransfer.getData("text/def"); if (Number.isNaN(from) || from === i) return; const a = [...defs]; const [m] = a.splice(from, 1); a.splice(i, 0, m); onChange(a); }}>
      <td><span class="drag" draggable="true" aria-hidden="true" title="Drag to reorder" onDragStart=${(x) => x.dataTransfer.setData("text/def", String(i))}>⠿</span><button class="iconbtn" aria-label="Move up" onClick=${() => move(i, -1)}>▲</button><button class="iconbtn" aria-label="Move down" onClick=${() => move(i, 1)}>▼</button></td>
      <td><input type="text" aria-label="Name" value=${d.name} onInput=${(e) => upd(i, { name: e.target.value })} /></td>
      <td><select aria-label="Type" value=${d.type} onChange=${(e) => upd(i, { type: e.target.value })}>${types.map(([v, l]) => html`<option key=${v} value=${v}>${l}</option>`)}</select></td>
      <td><input type="checkbox" aria-label="Required" checked=${!!d.required} onChange=${(e) => upd(i, { required: e.target.checked })} /></td>
      <td>${d.type === "list" ? html`<select aria-label="List" value=${d.list_id || ""} onChange=${(e) => upd(i, { list_id: e.target.value })}><option value="">Choose…</option>${lists.map((l) => html`<option key=${l.id} value=${l.id}>${l.name}</option>`)}</select>` : ""}</td>
      <td>${d.type === "numeric" ? html`<input class="n" aria-label="Min" value=${d.min ?? ""} onInput=${(e) => upd(i, { min: e.target.value })} />` : ""}</td>
      <td>${d.type === "numeric" ? html`<input class="n" aria-label="Max" value=${d.max ?? ""} onInput=${(e) => upd(i, { max: e.target.value })} />` : ""}</td>
      ${kind === "field" && html`<td><input type="text" aria-label="Section" value=${d.section || ""} onInput=${(e) => upd(i, { section: e.target.value })} /></td>`}
      <td><input type="text" aria-label="Formula" placeholder="—" value=${d.formula || ""} onInput=${(e) => upd(i, { formula: e.target.value })} /></td>
      <td><button class="iconbtn" aria-label="Remove" onClick=${() => onChange(defs.filter((_, j) => j !== i))}><${Icon} name="trash" /></button></td></tr>`)}</tbody></table>
    <div><button class="btn text" onClick=${() => onChange([...defs, { name: "", type: "text", required: false }])}><${Icon} name="plus" />Add New ${kind === "field" ? "Field" : "Column"}</button></div>`;
}

const cleanDefs = (defs) => defs.map((d) => ({ ...d, min: d.min === "" ? undefined : d.min, max: d.max === "" ? undefined : d.max }));

// ------------------------------------------------------------------ list editor
function ListEditor({ id }) {
  const e = useEditor("lists", id, { name: "", description: "", category: "", values: [] });
  const listFile = useRef();
  const importCsv = (file) => { const fd = new FormData(); fd.append("file", file); api.post(`/config/lists/${id}/import`, fd).then((r) => { toast(`${r.added} added, ${r.updated} updated`); e.ld.reload(); }, toastError); };
  if (!e.draft) return e.ld.error ? html`<${ErrorBox} error=${e.ld.error} />` : html`<${Loading} />`;
  const d = e.draft; const vals = d.values || [];
  const setV = (i, p) => e.set({ values: vals.map((v, j) => (j === i ? { ...v, ...p } : v)) });
  const save = async () => { if (e.isNew) { const r = await e.save({ name: d.name, description: d.description, category: d.category }); if (r && vals.length) await api.put(`/config/lists/${r.id}`, { values: vals }); } else e.save(d); };
  return html`<${Builder} kind="lists" title=${e.isNew ? "New List" : d.name} step2="Configure Your List" dirty=${e.dirty && d.name.trim()} saving=${e.saving} onSave=${save} usedIn=${d.usedIn}
    left=${html`<${Field} label="Name" required><input value=${d.name} onInput=${(x) => e.set({ name: x.target.value })} /></${Field}>
      <${Field} label="Description"><textarea rows="2" value=${d.description} onInput=${(x) => e.set({ description: x.target.value })} /></${Field}>
      <${Field} label="Category"><input list="cb-categories" value=${d.category} onInput=${(x) => e.set({ category: x.target.value })} /></${Field}>`}
    right=${html`<div class="row"><div class="section-title">Edit List</div><span class="spacer"></span>
      ${!e.isNew && html`<button class="btn" onClick=${() => listFile.current.click()}><${Icon} name="upload" />Import CSV</button>
        <button class="btn" onClick=${() => download(`/api/config/lists/${id}/export`)}><${Icon} name="download" />Export</button>
        <input type="file" accept=".csv" hidden ref=${listFile} onChange=${(x) => x.target.files[0] && importCsv(x.target.files[0])} />`}</div><table class="deflist"><thead><tr><th>#</th><th>Active</th><th>Colour</th><th>Value *</th><th>Description</th><th></th></tr></thead>
      <tbody>${vals.map((v, i) => html`<tr key=${i} class="dragrow" onDragOver=${(x) => x.preventDefault()}
        onDrop=${(x) => { x.preventDefault(); const from = +x.dataTransfer.getData("text/row"); if (Number.isNaN(from) || from === i) return; const a = [...vals]; const [m] = a.splice(from, 1); a.splice(i, 0, m); e.set({ values: a }); }}>
        <td class="muted"><span class="drag" draggable="true" aria-hidden="true" title="Drag to reorder" onDragStart=${(x) => x.dataTransfer.setData("text/row", String(i))}>⠿</span>${i + 1}</td><td><input type="checkbox" aria-label="Active" checked=${v.active !== false} onChange=${(x) => setV(i, { active: x.target.checked })} /></td>
        <td><input type="color" class="swatch" aria-label="Colour" value=${v.colour || "#ffffff"} onInput=${(x) => setV(i, { colour: x.target.value })} /></td>
        <td><input type="text" aria-label="Value" value=${v.value} onInput=${(x) => setV(i, { value: x.target.value })} /></td>
        <td><input type="text" aria-label="Description" value=${v.description || ""} onInput=${(x) => setV(i, { description: x.target.value })} /></td>
        <td><button class="iconbtn" aria-label="Remove" onClick=${() => e.set({ values: vals.filter((_, j) => j !== i) })}><${Icon} name="trash" /></button></td></tr>`)}</tbody></table>
      <div><button class="btn text" onClick=${() => e.set({ values: [...vals, { value: "", description: "", colour: "", active: true }] })}><${Icon} name="plus" />Add New Value</button></div>`} />`;
}

// ------------------------------------------------------------------ table builder
function TableEditor({ id }) {
  const e = useEditor("tables", id, { name: "", label: "", description: "", category: "", rule_type: "interval", special_type: "none", allow_gaps: false, allow_overlaps: false, allow_duplicates: false, link_lithology: false, determines_depth: false, overlap_policy: "error", columns: [] });
  const lists = useLoad(() => api.get("/config/lists"), []);
  if (!e.draft) return e.ld.error ? html`<${ErrorBox} error=${e.ld.error} />` : html`<${Loading} />`;
  const d = e.draft; const locked = (d.usedIn || []).length > 0;
  return html`<${Builder} kind="tables" title=${e.isNew ? "New Table" : d.name} step2="Configure Your Table" dirty=${e.dirty && d.name.trim()} saving=${e.saving}
    onSave=${() => e.save({ ...d, label: d.label || d.name, columns: cleanDefs(d.columns) })} usedIn=${d.usedIn}
    left=${html`<${Field} label="Name" required><input value=${d.name} onInput=${(x) => e.set({ name: x.target.value })} /></${Field}>
      <${Field} label="Label" required><input value=${d.label} placeholder=${d.name} onInput=${(x) => e.set({ label: x.target.value })} /></${Field}>
      <${Field} label="Description"><textarea rows="2" value=${d.description} onInput=${(x) => e.set({ description: x.target.value })} /></${Field}>
      <${Field} label="Category"><input list="cb-categories" value=${d.category} onInput=${(x) => e.set({ category: x.target.value })} /></${Field}>
      <${Field} label="Type" required><select disabled=${locked} title=${locked ? "Type can't be changed for tables used in activities." : ""} value=${d.rule_type} onChange=${(x) => e.set({ rule_type: x.target.value })}>
        ${Object.entries(RULES).map(([v, l]) => html`<option key=${v} value=${v}>${l}</option>`)}</select></${Field}>
      <${Field} label="Special type"><select value=${d.special_type} onChange=${(x) => e.set({ special_type: x.target.value })}>${["none", "lithology", "survey", "samples"].map((v) => html`<option key=${v} value=${v}>${v === "none" ? "None" : v[0].toUpperCase() + v.slice(1)}</option>`)}</select></${Field}>
      <div class="section-title">Validations</div>
      <label class="check"><input type="checkbox" checked=${d.allow_gaps} onChange=${(x) => e.set({ allow_gaps: x.target.checked })} />Allow Gaps</label>
      <label class="check"><input type="checkbox" checked=${d.allow_overlaps} onChange=${(x) => e.set({ allow_overlaps: x.target.checked })} />Allow Overlaps</label>
      <label class="check"><input type="checkbox" checked=${d.allow_duplicates} onChange=${(x) => e.set({ allow_duplicates: x.target.checked })} />Allow Duplicates</label>
      ${d.special_type !== "lithology" && d.rule_type !== "data" && html`<label class="check" title="Every boundary must equal a lithology boundary (warning)"><input type="checkbox" checked=${d.link_lithology} onChange=${(x) => e.set({ link_lithology: x.target.checked })} />Linked to Lithology</label>`}
      ${d.rule_type !== "data" && html`<label class="check" title="The hole's actual depth is the deepest To/Depth of this table"><input type="checkbox" checked=${d.determines_depth} onChange=${(x) => e.set({ determines_depth: x.target.checked })} />Determines Actual Depth</label>`}
      <${Field} label="When an overlap is entered"><select value=${d.overlap_policy} onChange=${(x) => e.set({ overlap_policy: x.target.value })}>
        <option value="error">Save the row and flag it as an error</option><option value="reject">Reject the row</option></select></${Field}>
      ${!e.isNew && html`<${TableGroups} tableId=${id} />`}`}
    right=${html`<div class="section-title">Columns</div>${d.rule_type === "interval" && html`<div class="small muted">From, To and Thickness are added automatically.</div>`}
      <${DefsEditor} kind="column" defs=${d.columns} lists=${lists.data?.items || []} onChange=${(c) => e.set({ columns: c })} />`} />`;
}

// ------------------------------------------------------------------ header builder
function HeaderEditor({ id }) {
  const e = useEditor("headers", id, { name: "", category: "", description: "", fields: [] });
  const lists = useLoad(() => api.get("/config/lists"), []);
  if (!e.draft) return e.ld.error ? html`<${ErrorBox} error=${e.ld.error} />` : html`<${Loading} />`;
  const d = e.draft;
  return html`<${Builder} kind="headers" title=${e.isNew ? "New Header" : d.name} step2="Configure Your Header" dirty=${e.dirty && d.name.trim()} saving=${e.saving}
    onSave=${() => e.save({ ...d, fields: cleanDefs(d.fields) })} usedIn=${d.usedIn}
    left=${html`<${Field} label="Name" required><input value=${d.name} onInput=${(x) => e.set({ name: x.target.value })} /></${Field}>
      <${Field} label="Description"><textarea rows="2" value=${d.description} onInput=${(x) => e.set({ description: x.target.value })} /></${Field}>
      <${Field} label="Category"><input list="cb-categories" value=${d.category} onInput=${(x) => e.set({ category: x.target.value })} /></${Field}>`}
    right=${html`<div class="section-title">Fields</div><${DefsEditor} kind="field" defs=${d.fields} lists=${lists.data?.items || []} onChange=${(f) => e.set({ fields: f })} />`} />`;
}

// ------------------------------------------------------------------ activity builder
function ActivityEditor({ id }) {
  const e = useEditor("activities", id, { name: "", category: "", description: "", type: "drillhole", target_depth: "", header_id: "", table_ids: [], auto_increment: true, prefix: "MX", negative_dip_down: false });
  const headers = useLoad(() => api.get("/config/headers"), []); const tables = useLoad(() => api.get("/config/tables"), []);
  if (!e.draft) return e.ld.error ? html`<${ErrorBox} error=${e.ld.error} />` : html`<${Loading} />`;
  const d = e.draft; const all = tables.data?.items || [];
  const toggle = (tid) => e.set({ table_ids: d.table_ids.includes(tid) ? d.table_ids.filter((x) => x !== tid) : [...d.table_ids, tid] });
  return html`<${Builder} kind="activities" title=${e.isNew ? "New Activity" : d.name} step2="Logging & Sampling" dirty=${e.dirty && d.name.trim()} saving=${e.saving} onSave=${() => e.save(d)} usedIn=${d.usedIn}
    left=${html`<${Field} label="Type" required><select disabled><option>Drill Hole</option></select></${Field}>
      <${Field} label="Name" required><input value=${d.name} onInput=${(x) => e.set({ name: x.target.value })} /></${Field}>
      <${Field} label="Description"><textarea rows="2" value=${d.description} onInput=${(x) => e.set({ description: x.target.value })} /></${Field}>
      <${Field} label="Category"><input list="cb-categories" value=${d.category} onInput=${(x) => e.set({ category: x.target.value })} /></${Field}>
      <${Field} label="Target Depth"><input inputmode="decimal" value=${d.target_depth} onInput=${(x) => e.set({ target_depth: x.target.value })} /></${Field}>
      <div class="section-title">Options</div>
      <label class="check"><input type="checkbox" checked=${d.negative_dip_down} onChange=${(x) => e.set({ negative_dip_down: x.target.checked })} />Negative survey dip points down</label>
      <label class="check"><input type="checkbox" checked=${d.auto_increment} onChange=${(x) => e.set({ auto_increment: x.target.checked })} />Auto-number new holes</label>
      <${Field} label="Hole number prefix"><input value=${d.prefix} onInput=${(x) => e.set({ prefix: x.target.value })} /></${Field}>`}
    right=${html`<div class="section-title">Logging</div>
      <${Field} label="Header"><select value=${d.header_id || ""} onChange=${(x) => e.set({ header_id: x.target.value })}><option value="">None</option>${(headers.data?.items || []).map((h) => html`<option key=${h.id} value=${h.id}>${h.name}</option>`)}</select></${Field}>
      <div class="field"><label>Tables (in order)</label>
        ${d.header_id && html`<div class="row"><span class="muted">·</span>${(headers.data?.items || []).find((h) => h.id === d.header_id)?.name || "Header"}<span class="badge special">HEADER</span><span class="spacer"></span></div>
          <div class="row"><span class="muted">·</span>Coordinates<span class="badge special">COORDINATES</span><span class="spacer"></span></div>`}
        ${d.table_ids.map((tid, i) => { const t = all.find((x) => x.id === tid); const move = (dir) => { const ids = [...d.table_ids]; const j = i + dir; if (j < 0 || j >= ids.length) return; [ids[i], ids[j]] = [ids[j], ids[i]]; e.set({ table_ids: ids }); };
          return t && html`<div class="row" key=${tid}><span class="muted">${i + 1}.</span>${t.name} (${t.label})
          ${t.special_type !== "none" && html`<span class="badge special">${t.special_type.toUpperCase()}</span>`}<span class="small muted">${RULES[t.rule_type]}${t.allow_duplicates ? " · Duplicates" : ""}${t.allow_gaps ? " · Gaps" : ""}</span><span class="spacer"></span>
          <${Menu} items=${[{ label: "Move up", disabled: i === 0, onClick: () => move(-1) }, { label: "Move down", disabled: i === d.table_ids.length - 1, onClick: () => move(1) },
            t.special_type === "lithology" && { label: "Update Lithology Table", icon: "edit", onClick: () => navigate(`/configuration/tables/${t.id}`) },
            { label: "Configure Lists", icon: "list", onClick: () => navigate(`/configuration/tables/${t.id}`) },
            { label: "Assign Groups", icon: "user", onClick: () => navigate("/configuration/groups") }, "-",
            { label: "Remove", icon: "trash", onClick: () => toggle(tid) }]} /></div>`; })}
        <${Menu} left items=${all.filter((t) => !d.table_ids.includes(t.id)).map((t) => ({ label: t.name, onClick: () => toggle(t.id) }))}
          trigger=${(o) => html`<button class="btn text" onClick=${o}><${Icon} name="plus" />Add Tables</button>`} /></div>
      <${SamplingSetup} d=${d} set=${(sm) => e.set({ sampling: sm })} tables=${all} />`} />`;
}

// OBS-034 Sampling: Sample Types, Control Sample Types, Primary / Secondary Sample Analysis Flows, Ranked Columns
function SamplingSetup({ d, set, tables }) {
  const sc = useLoad(() => api.get("/sampling/config"), []);
  const flows = sc.data?.workflows || [];
  const sm = { sampleTypes: [], controlTypes: [], primaryFlows: [], secondaryFlows: [], rankedColumns: [], ...(d.sampling || {}) };
  const put = (p) => set({ ...sm, ...p });
  const [tv, setTv] = useState({ sampleTypes: "", controlTypes: "" });
  const addType = (k) => { const v = tv[k].trim(); if (!v || sm[k].some((x) => x.toLowerCase() === v.toLowerCase())) return; put({ [k]: [...sm[k], v] }); setTv({ ...tv, [k]: "" }); };
  const typeBox = (k, label, ph, btn) => html`<div class="field"><label>${label}</label>
    <div class="chips">${sm[k].map((v) => html`<span class="chip" key=${v}>${v}<button class="iconbtn" aria-label=${"Remove " + v} onClick=${() => put({ [k]: sm[k].filter((x) => x !== v) })}><${Icon} name="x" size="12" /></button></span>`)}
      <input style="width:140px" placeholder=${ph} aria-label=${label} value=${tv[k]} onInput=${(x) => setTv({ ...tv, [k]: x.target.value })} onKeyDown=${(x) => x.key === "Enter" && addType(k)} />
      <button class="btn text" onClick=${() => addType(k)}><${Icon} name="plus" />${btn}</button></div></div>`;
  const used = [...sm.primaryFlows, ...sm.secondaryFlows];
  const flowBox = (k, label) => html`<div class="field"><label>${label}</label>
    ${sm[k].map((id) => html`<div class="row small" key=${id}>${flows.find((f) => f.id === id)?.name || "(deleted flow)"}<span class="spacer"></span>
      <button class="iconbtn" aria-label="Remove flow" onClick=${() => put({ [k]: sm[k].filter((x) => x !== id) })}><${Icon} name="x" size="14" /></button></div>`)}
    <${Menu} left items=${flows.filter((f) => !used.includes(f.id)).map((f) => ({ label: f.name, onClick: () => put({ [k]: [...sm[k], f.id] }) }))}
      trigger=${(o) => html`<button class="btn text" onClick=${o}><${Icon} name="plus" />${sm[k].length ? "Add Sample Analysis Flows" : "Click to add …"}</button>`} /></div>`;
  const actTables = tables.filter((t) => d.table_ids.includes(t.id));
  const colOpts = actTables.flatMap((t) => (t.columns || []).map((c) => ({ tableId: t.id, columnId: c.id, label: `${t.name}.${c.name}` })));
  return html`<div class="section-title">Sampling</div>
    ${typeBox("sampleTypes", "Sample Types", "e.g. Original", "Add Sample Types")}
    ${typeBox("controlTypes", "Control Sample Types", "e.g. CRM, Field Blank", "Add Control Types")}
    ${flowBox("primaryFlows", "Primary Sample Analysis Flows")}
    ${flowBox("secondaryFlows", "Secondary Sample Analysis Flows")}
    <div class="field"><label>Ranked Columns</label>
      ${sm.rankedColumns.map((r, i) => html`<div class="row small" key=${r.tableId + r.columnId}><span class="muted">${i + 1}.</span>${colOpts.find((o) => o.tableId === r.tableId && o.columnId === r.columnId)?.label || "(removed column)"}<span class="spacer"></span>
        <button class="iconbtn" aria-label="Move up" disabled=${i === 0} onClick=${() => { const a = [...sm.rankedColumns]; [a[i - 1], a[i]] = [a[i], a[i - 1]]; put({ rankedColumns: a }); }}>▲</button>
        <button class="iconbtn" aria-label="Remove ranked column" onClick=${() => put({ rankedColumns: sm.rankedColumns.filter((_, j) => j !== i) })}><${Icon} name="x" size="14" /></button></div>`)}
      <${Menu} left items=${colOpts.filter((o) => !sm.rankedColumns.some((r) => r.tableId === o.tableId && r.columnId === o.columnId)).map((o) => ({ label: o.label, onClick: () => put({ rankedColumns: [...sm.rankedColumns, { tableId: o.tableId, columnId: o.columnId }] }) }))}
        trigger=${(o) => html`<button class="btn text" onClick=${o}><${Icon} name="plus" />Add Ranked Column</button>`} /></div>
    <div class="small muted">Samples whose type isn't listed get a warning; dispatches of this activity's holes must use one of its analysis flows.</div>`;
}

// ------------------------------------------------------------------ project setup
// OBS-039: "Assign/Unassign Users" for one activity of a project (active users; emails may be typed)
function AssignUsers({ activity, users, onClose, onApply }) {
  const [sel, setSel] = useState((activity.users || []).map((u) => u.id)); const [emails, setEmails] = useState(""); const [q, setQ] = useState("");
  const shown = users.filter((u) => !sel.includes(u.id) && (!q || `${u.name} ${u.email}`.toLowerCase().includes(q.toLowerCase())));
  return html`<${Modal} title="Assign/Unassign Users" icon="user" onClose=${onClose} footer=${html`<button class="btn text" onClick=${onClose}>Cancel</button>
      <button class="btn primary" onClick=${() => onApply(sel, emails)}>Apply</button>`}>
    <div class="small">Choose the user(s) you want to assign/unassign for the activity <b>${activity.name}</b>. You may enter multiple email addresses separated by commas or semicolons.</div>
    <div class="chips">${sel.map((uid) => { const u = users.find((x) => x.id === uid) || (activity.users || []).find((x) => x.id === uid); return u && html`<span class="chip" key=${uid}>${u.name}
      <button class="iconbtn" aria-label=${"Unassign " + u.name} onClick=${() => setSel(sel.filter((x) => x !== uid))}><${Icon} name="x" size="12" /></button></span>`; })}</div>
    <input placeholder="Search users or type emails (a@x.com; b@x.com)" aria-label="Users or emails" value=${q || emails}
      onInput=${(e) => { const v = e.target.value; if (/[@;,]/.test(v)) { setEmails(v); setQ(""); } else { setQ(v); setEmails(""); } }} />
    <div class="links-col" style="max-height:200px;overflow:auto">${shown.slice(0, 50).map((u) => html`<a key=${u.id} onClick=${() => { setSel([...sel, u.id]); setQ(""); }}>${u.name} <span class="muted small">${u.email}</span></a>`)}</div>
  </${Modal}>`;
}

// OBS-037: Thumbnail — upload box, "File Type: JPG, JPEG, PNG", "Ratio: 16:9"
function ThumbnailField({ project, onChange }) {
  const input = useRef(); const [busy, setBusy] = useState(false);
  const up = (f) => { if (!f) return; const fd = new FormData(); fd.append("file", f); setBusy(true);
    api.post(`/projects/${project.id}/thumbnail`, fd).then((r) => { onChange(r); toast("Thumbnail updated"); }, toastError).finally(() => setBusy(false)); };
  return html`<${Field} label="Thumbnail"><div class="thumb-upload" role="button" tabindex="0" aria-label="Upload thumbnail" onClick=${() => input.current.click()}
      onKeyDown=${(e) => (e.key === "Enter" || e.key === " ") && input.current.click()}
      onDragOver=${(e) => e.preventDefault()} onDrop=${(e) => { e.preventDefault(); up(e.dataTransfer.files[0]); }}>
      ${project.hasThumbnail ? html`<${AuthImage} path=${`/projects/${project.id}/thumbnail`} version=${project.thumbnailVersion} alt=${project.name + " thumbnail"} />`
        : html`<div class="small muted" style="text-align:center"><${Icon} name="upload" size="22" /><div>${busy ? "Uploading…" : "Drag an image here or click to browse"}</div></div>`}</div>
    <input ref=${input} type="file" accept=".jpg,.jpeg,.png,image/jpeg,image/png" hidden onChange=${(e) => { up(e.target.files[0]); e.target.value = ""; }} />
    <div class="small muted">File Type: JPG, JPEG, PNG · Ratio: 16:9
      ${project.hasThumbnail && html` · <a onClick=${() => api.del(`/projects/${project.id}/thumbnail`).then((r) => { onChange(r); toast("Thumbnail removed"); }, toastError)}>Remove</a>`}</div></${Field}>`;
}

function ProjectEditor({ id }) {
  const e = useEditor("projects", id, { name: "", description: "", location: "", activities: [], members: [] });
  const acts = useLoad(() => api.get("/config/activities"), []); const users = useLoad(() => api.get("/users"), []);
  const [del, setDel] = useState(false); const [assign, setAssign] = useState(null); const [remove, setRemove] = useState(null);
  if (!e.draft) return e.ld.error ? html`<${ErrorBox} error=${e.ld.error} />` : html`<${Loading} />`;
  const d = e.draft;
  const call = (p) => p.then((r) => { e.ld.setData(r); toast("Project updated"); }, toastError);
  const setMembers = (m) => call(api.put(`/projects/${id}/members`, { members: m.map((x) => ({ userId: x.id, role: x.role })) }));
  const avail = (users.data?.items || []).filter((u) => u.active && !d.members.some((m) => m.id === u.id));
  return html`<${Builder} kind="projects" title=${e.isNew ? "New Project" : d.name} step2="Assign Activities" dirty=${e.dirty && d.name.trim()} saving=${e.saving}
    onSave=${() => e.save({ name: d.name, description: d.description, location: d.location })} onDelete=${!e.isNew && (() => setDel(true))}
    left=${html`<${Field} label="Name" required><input value=${d.name} onInput=${(x) => e.set({ name: x.target.value })} /></${Field}>
      <${Field} label="Description"><textarea rows="2" value=${d.description} onInput=${(x) => e.set({ description: x.target.value })} /></${Field}>
      ${!e.isNew && html`<${ThumbnailField} project=${d} onChange=${(r) => e.ld.setData({ ...e.ld.data, ...r })} />`}
      <${Field} label="Location"><input value=${d.location} onInput=${(x) => e.set({ location: x.target.value })} /></${Field}>
      ${del && html`<${TypedDelete} title="Delete Project" what="project" name=${d.name} onClose=${() => setDel(false)}
        onConfirm=${() => api.del(`/projects/${id}?confirm=${encodeURIComponent(d.name)}`).then(() => { toast("Project deleted"); navigate("/configuration/projects"); })} />`}`}
    right=${e.isNew ? html`<div class="muted">Save the project first, then assign activities and users.</div>` : html`
      <div class="row"><div class="section-title">Activities</div><span class="spacer"></span>
        <a href=${`#/configuration/projects/${id}/edit-boundaries`}>Edit Project Boundaries${d.boundaryCount ? ` (${d.boundaryCount})` : ""}</a></div>
      ${d.activities.map((a) => html`<div class="row" key=${a.id}>${a.name}<span class="spacer"></span>
        ${(a.users || []).map((u) => html`<span class="avatar" key=${u.id} title=${`${u.name} (${u.email})`}>${initials(u.name)}</span>`)}
        <${Menu} items=${[{ label: "Assign/Unassign Users", icon: "user", onClick: () => setAssign(a) }, "-",
          { label: "Remove", icon: "trash", onClick: () => setRemove(a) }]} /></div>`)}
      ${assign && html`<${AssignUsers} activity=${assign} users=${(users.data?.items || []).filter((u) => u.active)} onClose=${() => setAssign(null)}
        onApply=${(ids, emails) => api.put(`/projects/${id}/activities/${assign.id}/users`, { userIds: ids, emails }).then((r) => { e.ld.setData(r); setAssign(null); toast("Users updated"); }, toastError)} />`}
      ${remove && html`<${Modal} title="Remove Activity" icon="alert" onClose=${() => setRemove(null)} footer=${html`<button class="btn text" onClick=${() => setRemove(null)}>Cancel</button>
        <button class="btn primary" onClick=${() => { call(api.del(`/projects/${id}/activities/${remove.id}`)); setRemove(null); }}>Remove</button>`}>
        Are you sure you want to remove the Activity ${remove.name} from the Project ${d.name}?</${Modal}>`}
      <${Menu} left items=${(acts.data?.items || []).filter((a) => !d.activities.some((x) => x.id === a.id)).map((a) => ({ label: a.name, onClick: () => call(api.post(`/projects/${id}/activities`, { activityId: a.id })) }))}
        trigger=${(o) => html`<button class="btn text" onClick=${o}><${Icon} name="plus" />Click to add Activity</button>`} />
      <div class="section-title">Users</div>
      <table class="deflist"><thead><tr><th>User</th><th>Role</th><th></th></tr></thead><tbody>${d.members.map((m) => html`<tr key=${m.id ?? m.code ?? m.value ?? m.name}><td><span class="row"><span class="avatar">${m.name.split(" ").map((s) => s[0]).join("").slice(0, 2)}</span>${m.name}<span class="muted small">${m.email}</span></span></td>
        <td><select value=${m.role} onChange=${(x) => setMembers(d.members.map((y) => (y.id === m.id ? { ...y, role: x.target.value } : y)))}><option value="editor">Editor</option><option value="reader">Read only</option></select></td>
        <td><button class="iconbtn" aria-label="Unassign" onClick=${() => setMembers(d.members.filter((y) => y.id !== m.id))}><${Icon} name="x" /></button></td></tr>`)}</tbody></table>
      <${Menu} left items=${avail.map((u) => ({ label: `${u.name} (${u.email})`, onClick: () => setMembers([...d.members, { id: u.id, role: "editor" }]) }))}
        trigger=${(o) => html`<button class="btn text" onClick=${o}><${Icon} name="plus" />Assign Users</button>`} />
      <div class="small muted">Administrators can see every project without being assigned.</div>`} />`;
}

// ------------------------------------------------------------------ categories
function CategoryModal({ cat, onClose, onDone }) {
  const [name, setName] = useState(cat.name);
  const go = () => (cat.isNew ? api.post("/config/categories", { name }) : api.post("/config/categories/rename", { from: cat.name, to: name }))
    .then(() => { toast(cat.isNew ? "Category created" : "Category renamed"); onDone(); onClose(); }, toastError);
  return html`<${Modal} title=${cat.isNew ? "New Category" : "Rename Category"} icon="folder" onClose=${onClose} footer=${html`<button class="btn text" onClick=${onClose}>Cancel</button><button class="btn primary" disabled=${!name.trim() || name === cat.name} onClick=${go}>Save</button>`}>
    <${Field} label="Name" required><input autofocus value=${name} onInput=${(e) => setName(e.target.value)} /></${Field}>
    ${!cat.isNew && html`<div class="small muted">Lists, tables, headers and activities in this category move to the new name.</div>`}</${Modal}>`;
}

// ------------------------------------------------------------------ activity groups
function NewGroup({ onClose, onDone }) {
  const [name, setName] = useState("");
  const go = () => api.post("/config/groups", { name }).then(() => { toast("Group created"); onDone(); onClose(); }, toastError);
  return html`<${Modal} title="New Activity Group" icon="user" onClose=${onClose} footer=${html`<button class="btn text" onClick=${onClose}>Cancel</button><button class="btn primary" disabled=${!name.trim()} onClick=${go}>Add</button>`}>
    <${Field} label="Name" required><input autofocus value=${name} onInput=${(e) => setName(e.target.value)} /></${Field}>
    <div class="small muted">Assign groups to tables in the table builder. Users outside a table's groups cannot see that table.</div></${Modal}>`;
}

function GroupMembers({ group, onClose, onDone }) {
  const users = useLoad(() => api.get("/users"), []); const [sel, setSel] = useState(group.members.map((m) => m.id));
  const go = () => api.put(`/config/groups/${group.id}/members`, { userIds: sel }).then(() => { toast("Users updated"); onDone(); onClose(); }, toastError);
  return html`<${Modal} title=${`Users in ${group.name}`} icon="user" onClose=${onClose} footer=${html`<button class="btn text" onClick=${onClose}>Cancel</button><button class="btn primary" onClick=${go}>Save</button>`}>
    ${(users.data?.items || []).map((u) => html`<label class="check"><input type="checkbox" checked=${sel.includes(u.id)} onChange=${(e) => setSel(e.target.checked ? [...sel, u.id] : sel.filter((x) => x !== u.id))} />${u.name}<span class="muted small">${u.email}</span></label>`)}
  </${Modal}>`;
}

function TableGroups({ tableId }) {
  const all = useLoad(() => api.get("/config/groups"), []); const cur = useLoad(() => api.get(`/config/tables/${tableId}/groups`), [tableId]);
  const items = cur.data?.items || [];
  const save = (next) => api.put(`/config/tables/${tableId}/groups`, { groups: next.map((x) => ({ groupId: x.id, access: x.access })) }).then((r) => cur.setData(r), toastError);
  return html`<div class="section-title">Groups</div>
    ${!items.length && html`<div class="small muted">No groups: everyone with access to the project can use this table.</div>`}
    ${items.map((x) => html`<div class="row">${x.name}<span class="spacer"></span><select aria-label=${"Access for " + x.name} value=${x.access} onChange=${(e) => save(items.map((y) => (y.id === x.id ? { ...y, access: e.target.value } : e.target.value === "rw" ? { ...y, access: "ro" } : y)))}>
      <option value="rw">Read-write (RW)</option><option value="ro">Read-only (RO)</option></select><button class="iconbtn" aria-label="Remove group" onClick=${() => save(items.filter((y) => y.id !== x.id))}><${Icon} name="x" /></button></div>`)}
    <${Menu} left items=${(all.data?.items || []).filter((x) => !items.some((y) => y.id === x.id)).map((x) => ({ label: x.name, onClick: () => save([...items, { id: x.id, access: items.some((y) => y.access === "rw") ? "ro" : "rw" }]) }))}
      trigger=${(o) => html`<button class="btn text" onClick=${o}><${Icon} name="plus" />Assign Groups</button>`} />`;
}

// ------------------------------------------------------------------ grids
function NewGrid({ onClose, onDone }) {
  const [d, setD] = useState({ name: "", code: "", proj4: "", geographic: false });
  const go = () => api.post("/config/grids", d).then(() => { toast("Grid created"); onDone(); onClose(); }, toastError);
  return html`<${Modal} title="New Grid" icon="map" onClose=${onClose} footer=${html`<button class="btn text" onClick=${onClose}>Cancel</button><button class="btn primary" disabled=${!d.name.trim()} onClick=${go}>Create</button>`}>
    <${Field} label="Name" required><input value=${d.name} onInput=${(e) => setD({ ...d, name: e.target.value })} placeholder="WGS 84 / UTM zone 36S" /></${Field}>
    <${Field} label="Code"><input value=${d.code} onInput=${(e) => setD({ ...d, code: e.target.value })} placeholder="EPSG:32736" /></${Field}>
    <${Field} label="proj4 definition (for the map)"><input value=${d.proj4} onInput=${(e) => setD({ ...d, proj4: e.target.value })} placeholder="+proj=utm +zone=36 +south +datum=WGS84 +units=m +no_defs" /></${Field}>
    <label class="check"><input type="checkbox" checked=${d.geographic} onChange=${(e) => setD({ ...d, geographic: e.target.checked })} />Geographic (latitude / longitude)</label>
  </${Modal}>`;
}

// ------------------------------------------------------------------ users
function NewUser({ onClose, onDone }) {
  const [d, setD] = useState({ name: "", email: "", password: "", userType: "user", isAdmin: false, period: "annual", expires: "" });
  const go = () => api.post("/users", d).then(() => { toast("User created. Share the temporary password with them securely."); onDone(); onClose(); }, toastError);
  return html`<${Modal} title="New User" icon="user" onClose=${onClose} footer=${html`<button class="btn text" onClick=${onClose}>Cancel</button><button class="btn primary" disabled=${!d.name || !d.email || d.password.length < 8} onClick=${go}>Create</button>`}>
    <${Field} label="Name" required><input value=${d.name} onInput=${(e) => setD({ ...d, name: e.target.value })} /></${Field}>
    <${Field} label="Email" required><input type="email" value=${d.email} onInput=${(e) => setD({ ...d, email: e.target.value })} /></${Field}>
    <${Field} label="Temporary password" required error=${d.password && d.password.length < 8 ? "At least 8 characters" : ""}><input type="text" autocomplete="off" value=${d.password} onInput=${(e) => setD({ ...d, password: e.target.value })} /></${Field}>
    <${Field} label="User type"><select value=${d.userType} onChange=${(e) => setD({ ...d, userType: e.target.value, isAdmin: e.target.value === "reviewer" ? false : d.isAdmin })}>
      <option value="user">User</option><option value="reviewer">Reviewer (read only)</option><option value="cross_shifter">Cross-shifter</option></select></${Field}>
    <div class="row"><${Field} label="Period"><select value=${d.period} onChange=${(e) => setD({ ...d, period: e.target.value })}><option value="annual">Annual</option><option value="monthly">Monthly</option><option value="">—</option></select></${Field}>
      <${Field} label="Expires"><input type="date" value=${d.expires} onInput=${(e) => setD({ ...d, expires: e.target.value })} /></${Field}></div>
    <label class="check"><input type="checkbox" disabled=${d.userType === "reviewer"} checked=${d.isAdmin} onChange=${(e) => setD({ ...d, isAdmin: e.target.checked })} />Administrator</label>
  </${Modal}>`;
}

function UserEditor({ id }) {
  const all = useLoad(() => api.get("/users"), [id]); const [pw, setPw] = useState("");
  if (all.loading && !all.data) return html`<${Loading} />`;
  const u = all.data?.items.find((x) => x.id === id);
  if (!u) return html`<div class="page-body"><${ErrorBox} error=${{ message: "User not found." }} /></div>`;
  const patch = (b) => api.patch(`/users/${id}`, b).then(() => { toast("User updated"); all.reload(); setPw(""); }, toastError);
  return html`<div class="page-body"><${PageHead} crumbs=${[{ label: "Site Settings", href: "/configuration" }, { label: "Account", href: "/configuration/users" }, { label: u.name }]} title=${u.name} />
    <div class="card" style="max-width:520px"><div class="card-body" style="display:flex;flex-direction:column;gap:12px">
      <div class="muted">${u.email} ${u.expired && html`<span class="badge expired">EXPIRED</span>`}</div>
      <${Field} label="Subscription"><select value=${u.userType} onChange=${(e) => patch({ userType: e.target.value })}>
        <option value="user">Shift</option><option value="reviewer">Reviewer (read only)</option><option value="cross_shifter">Cross Shifter</option></select></${Field}>
      <div class="row"><${Field} label="Period"><select value=${u.period} onChange=${(e) => patch({ period: e.target.value })}><option value="annual">Annual</option><option value="monthly">Monthly</option><option value="">—</option></select></${Field}>
        <${Field} label="Expires"><input type="date" value=${u.expires} onChange=${(e) => patch({ expires: e.target.value })} /></${Field}></div>
      <label class="check"><input type="checkbox" disabled=${u.userType === "reviewer"} checked=${u.isAdmin} onChange=${(e) => patch({ isAdmin: e.target.checked })} />Administrator</label>
      <label class="check"><input type="checkbox" checked=${u.active} onChange=${(e) => patch({ active: e.target.checked })} />Active (can sign in)</label>
      <${Field} label="Set a new password"><div class="row"><input type="text" autocomplete="off" value=${pw} onInput=${(e) => setPw(e.target.value)} />
        <button class="btn" disabled=${pw.length < 8} onClick=${() => patch({ password: pw })}>Set Password</button></div></${Field}>
      <div><a href="#/configuration/users">‹ Back to Users</a></div></div></div></div>`;
}

const EDITORS = { lists: ListEditor, tables: TableEditor, headers: HeaderEditor, activities: ActivityEditor, projects: ProjectEditor, users: UserEditor };

function FeedbackList() {
  const { data, error, loading } = useLoad(() => api.get("/feedback"), []);
  return html`<div class="page-body"><${PageHead} crumbs=${[{ label: "Site Settings", href: "/configuration" }, { label: "Account" }]} title="Feedback" />
    <div class="card">${loading && !data ? html`<${Loading} />` : error ? html`<${ErrorBox} error=${error} />` : !data.items.length ? html`<${Empty} title="No Feedback Yet." text="Feedback that users leave appears here." />`
      : html`<table class="grid"><thead><tr><th>Date</th><th>User</th><th>Feedback</th><th>Page</th></tr></thead>
      <tbody>${data.items.map((f) => html`<tr key=${f.id}><td>${fmtDateTime(f.createdOn)}</td><td>${f.user}</td><td style="white-space:pre-wrap">${f.text}</td><td class="small muted">${f.page}</td></tr>`)}</tbody></table>`}</div></div>`;
}

export function SettingsRouter({ path, query = {} }) {
  const parts = path.split("/").filter(Boolean); // configuration, kind, id
  const kind = parts[1], id = parts[2];
  if (!kind) return html`<${Cards} />`;
  if (kind === "ai") return html`<${AiSettings} />`;
  if (kind === "feedback") return html`<${FeedbackList} />`;
  if (kind === "sampling") return html`<${SamplingSettings} tab=${query.tab || "analytes"} />`;
  if (kind === "validations") return id ? html`<${ValidationEditor} key=${id} id=${id} />` : html`<${ValidationsList} />`;
  if (!KINDS[kind]) return html`<div class="page-body"><${Empty} icon="alert" title="Page not found" /></div>`;
  if (kind === "projects" && id && parts[3] === "edit-boundaries") return html`<${BoundariesPage} key=${id} projectId=${id} />`;
  if (id && EDITORS[kind]) { const E = EDITORS[kind]; return html`<${E} key=${kind + id} id=${id} />`; }
  return html`<${Collection} key=${kind + (query?.scope || "")} kind=${kind} scope=${query?.scope || ""} />`;
}
