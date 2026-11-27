// Site Settings → Validations and Workflows → Validations: formula rules with Inputs/Functions panels and live checks.
import { html, useState, useEffect, useRef, api, useLoad, Loading, ErrorBox, Icon, PageHead, Empty, Menu, Field, Search, TypedDelete, fmtDate, navigate, toast, toastError } from "../lib.js";

const SEV = { block: "Block", error: "Error", warning: "Warning" };

export function ValidationsList() {
  const ld = useLoad(() => api.get("/config/validations"), []);
  const [q, setQ] = useState(""); const [del, setDel] = useState(null);
  const items = (ld.data?.items || []).filter((r) => !q || (r.name + r.description + r.targetName).toLowerCase().includes(q.toLowerCase()));
  return html`<div class="page-body">
    <${PageHead} crumbs=${[{ label: "Site Settings", href: "/configuration" }, { label: "Validations and Workflows" }]} title="Validations and Workflows" tabs=${[{ label: "Validations", href: "/configuration/validations", active: true }]} />
    <div class="toolbar"><span class="muted small">${items.length} Validations</span><span class="spacer"></span><${Search} value=${q} onInput=${setQ} />
      <button class="btn primary" onClick=${() => navigate("/configuration/validations/new")}><${Icon} name="plus" />New</button></div>
    <div class="card">${ld.error ? html`<${ErrorBox} error=${ld.error} />` : !ld.data ? html`<${Loading} />` : !items.length ? html`<${Empty} title="No Validations Matched Your Search." text="Create a rule to check data with a formula, e.g. {RQD} >= 0 and {RQD} <= 100." />`
      : html`<table class="grid"><thead><tr><th>Name</th><th>Applies To</th><th>Severity</th><th>Formula</th><th>Active</th><th>Modified On</th><th class="menu"></th></tr></thead><tbody>
        ${items.map((r) => html`<tr key=${r.id ?? r.code ?? r.value ?? r.name}><td><a href=${"#/configuration/validations/" + r.id}>${r.name}</a></td><td>${r.scope === "header" ? "Header" : "Table"}: ${r.targetName}</td>
          <td><span class="badge" style=${r.severity === "warning" ? "background:var(--c-warning)" : "background:var(--c-error)"}>${SEV[r.severity].toUpperCase()}</span></td>
          <td class="small"><code>${r.formula}</code></td><td>${r.active ? "Yes" : "No"}</td><td>${fmtDate(r.updated_at)}</td>
          <td class="menu"><${Menu} items=${[{ label: "Edit", icon: "edit", onClick: () => navigate("/configuration/validations/" + r.id) }, { label: "Delete", icon: "trash", onClick: () => setDel(r) }]} /></td></tr>`)}</tbody></table>`}</div>
    ${del && html`<${TypedDelete} title="Delete Validation" what="validation" name=${del.name} onClose=${() => setDel(null)} onConfirm=${() => api.del(`/config/validations/${del.id}`).then(() => { toast("Validation deleted"); ld.reload(); })} />`}
  </div>`;
}

export function ValidationEditor({ id }) {
  const isNew = id === "new";
  const rule = useLoad(() => (isNew ? Promise.resolve(null) : api.get("/config/validations").then((r) => r.items.find((x) => x.id === id) || Promise.reject(new Error("Not found")))), [id]);
  const tables = useLoad(() => api.get("/config/tables"), []); const headers = useLoad(() => api.get("/config/headers"), []);
  const [d, setD] = useState(null); const [check, setCheck] = useState(null); const [saving, setSaving] = useState(false); const checkSeq = useRef(0);
  useEffect(() => { if (isNew) setD({ name: "", description: "", scope: "table", targetId: "", formula: "", severity: "error", message: "", field: "", active: true }); else if (rule.data) setD({ ...rule.data }); }, [rule.data]);
  const targets = d?.scope === "header" ? headers.data?.items || [] : tables.data?.items || [];
  useEffect(() => { if (d && !d.targetId && targets[0]) setD((x) => ({ ...x, targetId: targets[0].id })); }, [targets.length, d?.scope, !!d, d?.targetId]);
  useEffect(() => {
    if (!d?.targetId) return;
    // C5: ignore out-of-order answers — only the latest formula's check is shown
    const seq = ++checkSeq.current;
    const t = setTimeout(() => api.post("/config/validations/check", { scope: d.scope, targetId: d.targetId, formula: d.formula })
      .then((r) => { if (seq === checkSeq.current) setCheck({ ...r, formula: d.formula }); }, () => {}), 250);
    return () => clearTimeout(t);
  }, [d?.formula, d?.targetId, d?.scope]);
  if (rule.error) return html`<div class="page-body"><${ErrorBox} error=${rule.error} /></div>`;
  if (!d) return html`<${Loading} />`;
  const set = (p) => setD({ ...d, ...p });
  const target = targets.find((t) => t.id === d.targetId);
  const flagOptions = d.scope === "header" ? target?.fields || [] : [...(target && target.rule_type !== "data" ? [{ id: "from", name: "From" }, ...(target.rule_type === "interval" ? [{ id: "to", name: "To" }] : [])] : []), ...(target?.columns || [])];
  const insert = (txt) => set({ formula: (d.formula ? d.formula + " " : "") + txt });
  const save = async () => {
    setSaving(true);
    try { const r = isNew ? await api.post("/config/validations", d) : await api.put(`/config/validations/${id}`, d); toast("Validation saved"); if (isNew) navigate("/configuration/validations/" + r.id); else rule.reload(); }
    catch (e) { toastError(e); } finally { setSaving(false); }
  };
  const ok = check && check.formula === d.formula && !check.problems.length && d.formula.trim();
  return html`<div class="page-body">
    <${PageHead} crumbs=${[{ label: "Site Settings", href: "/configuration" }, { label: "Validations", href: "/configuration/validations" }, { label: d.name || "New Validation" }]} title=${d.name || "New Validation"}
      right=${html`<div class="row" style="margin-left:auto"><button class="btn primary" disabled=${!d.name.trim() || !ok || saving} onClick=${save}>${saving ? "Saving…" : "Save"}</button></div>`} />
    <div class="banner"><a href="#/configuration/validations">‹ Back to Validations</a></div>
    <div class="editor"><div class="card"><div class="card-body">
      <${Field} label="Name" required><input value=${d.name} onInput=${(e) => set({ name: e.target.value })} /></${Field}>
      <${Field} label="Description"><textarea rows="2" value=${d.description} onInput=${(e) => set({ description: e.target.value })} /></${Field}>
      <${Field} label="Applies to"><select value=${d.scope} onChange=${(e) => set({ scope: e.target.value, targetId: "", field: "" })}><option value="table">Table rows</option><option value="header">Header</option></select></${Field}>
      <${Field} label=${d.scope === "header" ? "Header" : "Table"} required><select value=${d.targetId} onChange=${(e) => set({ targetId: e.target.value, field: "" })}>${targets.map((t) => html`<option key=${t.id} value=${t.id}>${t.name}</option>`)}</select></${Field}>
      <${Field} label="Severity"><select value=${d.severity} onChange=${(e) => set({ severity: e.target.value })}>${Object.entries(SEV).map(([k, v]) => html`<option key=${k} value=${k}>${v}</option>`)}</select>
        <span class="small muted">Block rejects the change. Error and Warning save it and flag it.</span></${Field}>
      <${Field} label="Message"><input value=${d.message} placeholder="Shown on the flagged cell" onInput=${(e) => set({ message: e.target.value })} /></${Field}>
      <${Field} label="Flag on"><select value=${d.field} onChange=${(e) => set({ field: e.target.value })}><option value="">${d.scope === "header" ? "First field" : "From"}</option>${flagOptions.map((f) => html`<option key=${f.id} value=${f.id}>${f.name}</option>`)}</select></${Field}>
      <label class="check"><input type="checkbox" checked=${d.active} onChange=${(e) => set({ active: e.target.checked })} />Active</label>
    </div></div>
    <div class="card"><div class="card-body">
      <${Field} label="Formula (true when the data is valid)" required error=${check?.problems?.[0] || ""}><textarea rows="5" style="font-family:monospace" value=${d.formula} onInput=${(e) => set({ formula: e.target.value })}
        placeholder="ifThen({Lithology} = 'OTH', isNotEmpty({Comments}), true)" /></${Field}>
      ${ok && html`<div class="small" style="color:var(--c-success)">✓ Formula is valid</div>`}
      <div class="row" style="align-items:flex-start;gap:16px">
        <div style="flex:1"><div class="section-title">Inputs</div>${(check?.inputs || []).map((n) => html`<button class="btn text" style="height:24px" onClick=${() => insert(`{${n}}`)}>{${n}}</button>`)}</div>
        <div style="flex:1"><div class="section-title">Functions</div>${(check?.functions || []).map((n) => html`<button class="btn text" style="height:24px" onClick=${() => insert(`${n}()`)}>${n}()</button>`)}</div></div>
      <div class="small muted">Text in single quotes ('BAS'), {Input} for a column or field, and / or / not, = != ${"<"} ${"<="} ${">"} ${">="}, + - * /, ( ) or [ ]. Use prevRow({To}) and nextRow({From}) for neighbouring intervals, headerValue('Field') for header values.</div>
    </div></div></div></div>`;
}
