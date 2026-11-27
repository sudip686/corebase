// SCR-05 Hole header + SCR-07 interval/depth/data table grid (AG Grid Community).
import { html, useState, useEffect, useRef, useCallback, api, useLoad, Loading, ErrorBox, Icon, PageHead, Panel, Section, Menu, Modal, Field,
  TypedDelete, navigate, toast, toastError, STATUS, STATE, downloadFile, fmtDateTime, ListPicker, DateInput } from "../lib.js";
import { CoordinatesForm } from "./coords.js";
import { AssaySheet } from "./sampling.js";
import { ChangeState, RenameHole, ExportOptions, exportHoles, HoleProperties, CloneHole } from "./drillholes.js";

const issueFor = (issues, fid) => (issues || []).filter((i) => i.field === fid);

// ------------------------------------------------------------------ header form
function HeaderField({ def, value, issues, lists, disabled, onCommit, file, holeId, onFile }) {
  const [local, setLocal] = useState(value ?? "");
  const focused = useRef(false);
  const pick = useRef();
  useEffect(() => { if (!focused.current) setLocal(value ?? ""); }, [value]);
  const err = issues.map((i) => i.message).join(" · ");
  const commit = (v) => { focused.current = false; if ((v ?? "") !== (value ?? "")) onCommit(def.id, v); };
  const common = { disabled: disabled || def.read_only || !!def.formula, title: def.formula ? `Calculated: ${def.formula}` : undefined, "aria-label": def.name, onFocus: () => { focused.current = true; } };
  let input;
  if (def.type === "list") {
    const opts = (lists[def.list_id] || []).filter((o) => o.active || o.value === value);
    input = html`<${ListPicker} label=${def.name} placeholder=${def.name} value=${local} options=${opts} disabled=${common.disabled} onPick=${(v) => { setLocal(v); commit(v); }} />`;
  } else if (def.type === "checkbox") {
    input = html`<label class="check"><input type="checkbox" ...${common} checked=${!!value} onChange=${(e) => commit(e.target.checked)} />${def.name}</label>`;
  } else if (def.type === "date") {
    input = html`<${DateInput} label=${def.name} value=${value} disabled=${common.disabled} onCommit=${(v) => { focused.current = false; onCommit(def.id, v); }} />`;
  } else if (def.type === "file") {
    input = html`<div class="row">${file ? html`<a onClick=${() => downloadFile(file.id)}><${Icon} name="file" size="14" /> ${file.filename}</a>
        ${!disabled && html`<button class="iconbtn" aria-label="Remove file" onClick=${() => onFile(def.id, null)}><${Icon} name="x" size="14" /></button>`}`
      : html`<button class="btn" disabled=${disabled} onClick=${() => pick.current.click()}><${Icon} name="upload" />Add file(s)</button>`}
      <input type="file" hidden ref=${pick} onChange=${(e) => e.target.files[0] && onFile(def.id, e.target.files[0])} /></div>`;
  } else {
    input = html`<input type="text" inputmode=${def.type === "numeric" ? "decimal" : "text"} placeholder=${def.name} ...${common} value=${local}
      onInput=${(e) => setLocal(e.target.value)} onBlur=${(e) => commit(e.target.value)} onKeyDown=${(e) => e.key === "Enter" && e.target.blur()} />`;
  }
  return html`<${Field} label=${def.type === "checkbox" ? "" : def.name} required=${def.required} error=${err}>${input}</${Field}>`;
}

function HeaderForm({ hole, setHole, editable }) {
  const [saving, setSaving] = useState("");
  const fields = hole.bundle.header.fields;
  const queue = useRef(Promise.resolve());
  const ver = useRef(hole.version);
  useEffect(() => { ver.current = hole.version; }, [hole.version]);
  const commit = (fid, v) => {
    setSaving("Saving…");
    queue.current = queue.current.then(() => api.patch(`/holes/${hole.id}/header`, { values: { [fid]: v }, version: ver.current })
      .then((r) => { ver.current = r.hole.version; setHole((h) => ({ ...h, ...r.hole, headerIssues: r.headerIssues })); setSaving("All changes saved"); },
        (e) => { setSaving(""); toastError(e); if (e.status === 409) location.reload(); }));
  };
  const onFile = async (fid, f) => {
    try {
      if (f) { const fd = new FormData(); fd.append("file", f); await api.post(`/holes/${hole.id}/files/${fid}`, fd); }
      else await api.del(`/holes/${hole.id}/files/${fid}`);
      setHole(await api.get(`/holes/${hole.id}`));
    } catch (e) { toastError(e); }
  };
  const sections = [];
  for (const f of fields) { const s = f.section || "Section"; let g = sections.find((x) => x.name === s); if (!g) sections.push(g = { name: s, fields: [] }); g.fields.push(f); }
  return html`<div style="display:flex;flex-direction:column;gap:12px">
    <div class="saving sr-only" aria-live="polite">${saving}</div>
    ${sections.map((s) => html`<div><div class="section-title">${s.name}</div><div class="section-block"><div class="form-grid">
      ${s.fields.map((f) => html`<${HeaderField} key=${f.id} def=${f} value=${hole.headerValues[f.id]} issues=${issueFor(hole.headerIssues, f.id)}
        lists=${hole.bundle.lists} disabled=${!editable} onCommit=${commit} file=${hole.files[f.id]} holeId=${hole.id} onFile=${onFile} />`)}</div></div></div>`)}
    ${!fields.length && html`<div class="muted">This activity has no header fields.</div>`}
  </div>`;
}

// ------------------------------------------------------------------ table grid
const BLANK = "__blank__";
let tmpSeq = 0;

function passes(f, r) {
  if (!f || r.blank) return !f;
  const iss = r.issues || [];
  if (f.mode === "errors") return iss.some((i) => i.severity === "error" || i.severity === "block");
  if (f.mode === "warnings") return iss.some((i) => i.severity === "warning");
  if (f.mode === "overlap") { const a = +f.row.from, b = +f.row.to, x = +r.from, y = +r.to; return r.id === f.row.id || (r.from !== "" && r.to !== "" && x < b && y > a); }
  return true;
}

function CreateRows({ table, hole, onClose, onDone }) {
  const actual = Object.entries(hole.headerValues).find(([k]) => /actual depth/i.test(hole.bundle.header.fields.find((f) => f.id === k)?.name || ""))?.[1] || "";
  const [s, setS] = useState("0"); const [e, setE] = useState(String(actual)); const [i, setI] = useState("1"); const [tgt, setTgt] = useState(false);
  const target = hole.bundle.activity?.target_depth || "";
  const valid = s !== "" && i !== "" && +i > 0 && (tgt ? target !== "" && +target > +s : e !== "" && +e > +s);
  const go = () => api.post(`/holes/${hole.id}/tables/${table.id}/rows/generate`, tgt ? { start: s, interval: i, useTargetDepth: true } : { start: s, end: e, interval: i })
    .then((r) => { onDone(r); onClose(); toast(r.skipped ? `Rows created; ${r.skipped} existing interval(s) skipped` : "Rows created"); }, toastError);
  return html`<${Modal} title="Create Rows" icon="rows" onClose=${onClose} footer=${html`<button class="btn text" onClick=${onClose}>Cancel</button><button class="btn primary" disabled=${!valid} onClick=${go}>Create Rows</button>`}>
    <${Field} label="Start Depth" required><input inputmode="decimal" value=${s} onInput=${(x) => setS(x.target.value)} /></${Field}>
    <${Field} label="End Depth" required><input inputmode="decimal" disabled=${tgt} value=${tgt ? target : e} onInput=${(x) => setE(x.target.value)} /></${Field}>
    <label class="check" title=${target ? `Target depth ${target}` : "The activity has no target depth"}><input type="checkbox" disabled=${!target} checked=${tgt} onChange=${(x) => setTgt(x.target.checked)} />Use target depth</label>
    <${Field} label="Interval" required><input inputmode="decimal" value=${i} onInput=${(x) => setI(x.target.value)} /></${Field}>
  </${Modal}>`;
}

function JumpToDepth({ onClose, onJump }) {
  const [d, setD] = useState("");
  return html`<${Modal} title="Jump to Depth" icon="jump" onClose=${onClose} footer=${html`<button class="btn text" onClick=${onClose}>Cancel</button><button class="btn primary" disabled=${d === ""} onClick=${() => { onJump(+d); onClose(); }}>Jump to Depth</button>`}>
    <${Field} label="Depth"><input autofocus inputmode="decimal" value=${d} onInput=${(e) => setD(e.target.value)} /></${Field}></${Modal}>`;
}

function MergeModal({ rows, onClose, onMerge }) {
  const [keep, setKeep] = useState(rows[0].id);
  return html`<${Modal} title="Merge Intervals" icon="rows" onClose=${onClose} footer=${html`<button class="btn text" onClick=${onClose}>Cancel</button><button class="btn primary" onClick=${() => { onMerge(keep); onClose(); }}>Merge Intervals</button>`}>
    <div>Select the interval that the final merged row will keep the data for. All other interval data will be removed.</div>
    <${Field} label="Select Interval"><select value=${keep} onChange=${(e) => setKeep(e.target.value)}>${rows.map((r) => html`<option key=${r.id} value=${r.id}>${r.from} - ${r.to}</option>`)}</select></${Field}>
  </${Modal}>`;
}

function SplitModal({ row, onClose, onSplit }) {
  const [d, setD] = useState("");
  const ok = d !== "" && +d > +row.from && +d < +row.to;
  return html`<${Modal} title="Split Interval" icon="rows" onClose=${onClose} footer=${html`<button class="btn text" onClick=${onClose}>Cancel</button><button class="btn primary" disabled=${!ok} onClick=${() => { onSplit(d); onClose(); }}>Split Interval</button>`}>
    <${Field} label="Enter Split Depth" error=${d !== "" && !ok ? `Enter a depth between ${row.from} and ${row.to}` : ""}><input autofocus inputmode="decimal" value=${d} onInput=${(e) => setD(e.target.value)} /></${Field}>
  </${Modal}>`;
}

function CopyRowsModal({ tables, onClose, onCopy }) {
  const [src, setSrc] = useState(tables[0]?.id || "");
  return html`<${Modal} title="Copy Rows" icon="copy" onClose=${onClose} footer=${html`<button class="btn text" onClick=${onClose}>Cancel</button><button class="btn primary" disabled=${!src} onClick=${() => { onCopy(src); onClose(); }}>Copy Rows</button>`}>
    ${tables.length ? html`<${Field} label="Table"><select value=${src} onChange=${(e) => setSrc(e.target.value)}>${tables.map((t) => html`<option key=${t.id} value=${t.id}>${t.name}</option>`)}</select></${Field}>
      <div class="small muted">Copies the From/To intervals of that table into this table. Existing identical intervals are skipped.</div>`
      : html`<div class="muted">There are no other interval tables in this drill hole.</div>`}
  </${Modal}>`;
}

function toCsv(rows) { return rows.map((r) => r.map((v) => (/[",\r\n]/.test(v ?? "") ? `"${String(v).replace(/"/g, '""')}"` : v ?? "")).join(",")).join("\r\n"); }

function TableGrid({ hole, table, editable, onState, state, onContext }) {
  const box = useRef(); const grid = useRef(); const latest = useRef(state); const rowFilter = useRef(null);
  latest.current = state;
  const interval = table.rule_type === "interval", depth = table.rule_type === "depth";
  const lists = hole.bundle.lists;

  const rowsWithBlank = (st) => {
    const rows = st.rows.map((r) => ({ ...r }));
    if (editable) {
      const last = rows[rows.length - 1];
      rows.push({ id: BLANK, from: interval && last ? last.to : "", to: "", values: {}, issues: [], blank: true });
    }
    return rows;
  };

  // Saves are serialised. Edits made to the blank row before its create returns are routed to the
  // row that create made (blankMap, keyed by the blank row object), so fast typing never creates duplicate rows.
  // The blank row's data object identifies "this" blank row: edits made to it before the grid redraws
  // (fast typing: From, Tab, To) update the row its first edit created instead of creating another.
  const queue = useRef(Promise.resolve()); const blankMap = useRef(new WeakMap()); const versions = useRef({});
  const save = useCallback((row) => {
    const snapshot = { from: row.from ?? "", to: row.to ?? "", values: { ...(row.values || {}) } };
    queue.current = queue.current.then(async () => {
      let id = row.id;
      if (id === BLANK && blankMap.current.has(row)) id = blankMap.current.get(row);
      const up = { ...snapshot };
      const tmp = "tmp" + ++tmpSeq;
      if (id === BLANK) up.id = tmp; else { up.id = id; if (versions.current[id] != null) up.version = versions.current[id]; }
      try {
        const st = await api.post(`/holes/${hole.id}/tables/${table.id}/rows/batch`, { upserts: [up] });
        st.rows.forEach((r) => { versions.current[r.id] = r.version; });
        if (id === BLANK && st.idMap?.[tmp]) blankMap.current.set(row, st.idMap[tmp]);
        onState(st);
      } catch (e) { toastError(e); onState({ ...latest.current }); }
    });
  }, [hole.id, table.id]);
  useEffect(() => { state.rows.forEach((r) => { if (versions.current[r.id] == null || versions.current[r.id] < r.version) versions.current[r.id] = r.version; }); }, [state]);

  useEffect(() => {
    const issueClass = (field, sev) => (p) => (p.data?.issues || []).some((i) => i.field === field && (sev === "error" ? i.severity !== "warning" : i.severity === "warning"));
    const tip = (field) => (p) => (p.data?.issues || []).filter((i) => i.field === field).map((i) => i.message).join("\n") || null;
    const depthCol = (field, name) => ({ headerName: name + " *", colId: field, field, pinned: "left", width: 100, editable, type: "rightAligned",
      cellClassRules: { "cell-error": issueClass(field, "error"), "cell-warning": issueClass(field, "warning") }, tooltipValueGetter: tip(field) });
    const fixed = [{ headerName: "", valueGetter: (p) => (p.data.blank ? "" : p.node.rowIndex + 1), width: 60, pinned: "left", editable: false,
      checkboxSelection: (p) => !p.data.blank && editable, cellClass: "cell-ro", suppressMovable: true }];
    if (interval) {
      fixed.push(depthCol("from", "From"), depthCol("to", "To"),
        { headerName: "Thickness", colId: "thickness", width: 100, pinned: "left", editable: false, cellClass: "cell-ro", type: "rightAligned",
          valueGetter: (p) => { const f = parseFloat(p.data.from), t = parseFloat(p.data.to); return isFinite(f) && isFinite(t) ? +(t - f).toFixed(6) : ""; } });
    } else if (depth) fixed.push(depthCol("from", "Depth"));
    const cols = table.columns.map((c) => {
      const d = { headerName: c.name + (c.required ? " *" : ""), colId: c.id, editable: editable && !c.read_only && !c.formula, minWidth: 130, flex: 1,
        valueGetter: (p) => p.data.values?.[c.id] ?? (c.type === "checkbox" ? false : ""),
        valueSetter: (p) => { p.data.values = { ...(p.data.values || {}), [c.id]: p.newValue }; return true; },
        cellClassRules: { "cell-error": issueClass(c.id, "error"), "cell-warning": issueClass(c.id, "warning"), "cell-ro": () => !!c.read_only || !!c.formula }, tooltipValueGetter: tip(c.id) };
      if (c.type === "list") {
        const opts = (lists[c.list_id] || []).filter((o) => o.active);
        Object.assign(d, { cellEditor: "agSelectCellEditor", cellEditorParams: { values: ["", ...opts.map((o) => o.value)] },
          cellStyle: (p) => { const o = opts.find((x) => x.value === p.value); return o?.colour ? { borderLeft: `4px solid ${o.colour}` } : null; } });
      } else if (c.type === "checkbox") Object.assign(d, { cellDataType: "boolean", cellEditor: "agCheckboxCellEditor", cellRenderer: "agCheckboxCellRenderer" });
      else if (c.type === "date") Object.assign(d, { cellDataType: "dateString", cellEditor: "agDateStringCellEditor" });
      else if (c.type === "numeric") Object.assign(d, { type: "rightAligned", cellDataType: "text" });
      else d.cellDataType = "text";
      return d;
    });
    const groups = interval || depth ? [...fixed, { headerName: table.label || table.name, children: cols }] : [...fixed, ...cols];
    grid.current = agGrid.createGrid(box.current, {
      columnDefs: groups, rowData: rowsWithBlank(latest.current), getRowId: (p) => p.data.id,
      defaultColDef: { resizable: true, sortable: false, suppressHeaderMenuButton: true },
      rowSelection: "multiple", suppressRowClickSelection: true, singleClickEdit: false, stopEditingWhenCellsLoseFocus: true,
      enterNavigatesVerticallyAfterEdit: true, tooltipShowDelay: 200, undoRedoCellEditing: true,
      rowClassRules: { "blank-row": (p) => !!p.data.blank },
      isExternalFilterPresent: () => !!rowFilter.current, doesExternalFilterPass: (n) => passes(rowFilter.current, n.data),
      onCellValueChanged: (p) => { if (p.oldValue === p.newValue) return; save(p.data); },
      preventDefaultOnContextMenu: true,
      onCellContextMenu: (p) => {
        if (!editable || p.data.blank) return;
        if (!p.node.isSelected()) { grid.current.deselectAll(); p.node.setSelected(true); }
        onContext({ x: p.event.clientX, y: p.event.clientY, rows: grid.current.getSelectedRows().filter((r) => !r.blank) });
      },
      onSelectionChanged: () => onState({ ...latest.current, _sel: grid.current.getSelectedRows().map((r) => r.id) }, true),
    });
    return () => grid.current?.destroy();
  }, [table.id, editable]);

  useEffect(() => { grid.current?.setGridOption("rowData", rowsWithBlank(state)); }, [state]);

  TableGrid.api = {
    filter(mode) {
      // OBS-056 Filters: Intervals Overlapping This Row / Rows With Errors / Rows With Warnings / Clear All
      if (mode === "overlap") {
        const focus = grid.current.getSelectedRows().find((r) => !r.blank) || grid.current.getDisplayedRowAtIndex(grid.current.getFocusedCell()?.rowIndex ?? -1)?.data;
        if (!focus || focus.blank) { toast("Select a row first."); return false; }
        rowFilter.current = { mode, row: focus };
      } else rowFilter.current = mode ? { mode } : null;
      grid.current.onFilterChanged(); return true;
    },
    nextError(dir) {
      const rows = []; grid.current.forEachNodeAfterFilterAndSort((n) => rows.push(n));
      const cur = grid.current.getFocusedCell()?.rowIndex ?? -1;
      const list = dir > 0 ? rows.filter((n) => n.rowIndex > cur) : rows.filter((n) => n.rowIndex < cur).reverse();
      const hit = list.find((n) => (n.data.issues || []).length);
      if (hit) { grid.current.ensureIndexVisible(hit.rowIndex, "middle"); grid.current.setFocusedCell(hit.rowIndex, hit.data.issues[0].field); } else toast("No more errors in this direction.");
    },
    jump(d) {
      let idx = -1; grid.current.forEachNode((n) => { if (idx < 0 && !n.data.blank && parseFloat(n.data.to || n.data.from) >= d) idx = n.rowIndex; });
      if (idx < 0) return toast("No interval at that depth.");
      grid.current.ensureIndexVisible(idx, "middle"); grid.current.setFocusedCell(idx, "from");
    },
    csv() {
      const head = ["Hole Number", ...(interval ? ["From", "To"] : depth ? ["Depth"] : []), ...table.columns.map((c) => c.name)];
      const rows = latest.current.rows.map((r) => [hole.holeNumber, ...(interval ? [r.from, r.to] : depth ? [r.from] : []), ...table.columns.map((c) => String(r.values[c.id] ?? ""))]);
      const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob(["﻿" + toCsv([head, ...rows])], { type: "text/csv" }));
      a.download = `${hole.holeNumber} - ${table.name}.csv`; a.click();
    },
  };
  // Paste from Excel/CSV: tab-separated cells starting at the focused cell; extra lines become new rows.
  const onPaste = (e) => {
    if (!editable || !grid.current) return;
    const text = e.clipboardData?.getData("text/plain"); const focus = grid.current.getFocusedCell();
    if (!text || !focus || (grid.current.getEditingCells?.() || []).length) return;
    e.preventDefault();
    const lines = text.replace(/\r/g, "").replace(/\n$/, "").split("\n").map((l) => l.split("\t"));
    const cols = grid.current.getAllDisplayedColumns().map((c) => c.getColId());
    const start = cols.indexOf(focus.column.getColId());
    const nodes = []; grid.current.forEachNodeAfterFilterAndSort((n) => nodes.push(n.data));
    const writable = new Set(table.columns.filter((c) => !c.formula && !c.read_only).map((c) => c.id));
    const upserts = lines.map((cells, i) => {
      const base = nodes[focus.rowIndex + i];
      const row = base && !base.blank ? { id: base.id, version: versions.current[base.id], from: base.from, to: base.to, values: { ...base.values } }
        : { id: "tmp" + ++tmpSeq, from: "", to: "", values: {} };
      cells.forEach((v, k) => { const cid = cols[start + k]; if (cid === "from" || cid === "to") row[cid] = v.trim(); else if (writable.has(cid)) row.values[cid] = v.trim(); });
      return row;
    });
    queue.current = queue.current.then(() => api.post(`/holes/${hole.id}/tables/${table.id}/rows/batch`, { upserts })
      .then((st) => { st.rows.forEach((r) => { versions.current[r.id] = r.version; }); onState(st); toast(`Pasted ${upserts.length} row(s)`); }, toastError));
  };
  return html`<div ref=${box} class="ag-theme-quartz gridbox" onPaste=${onPaste} title="Tip: paste cells copied from Excel"></div>`;
}

function TableView({ hole, table, editable, reason, panel }) {
  const st = useLoad(() => api.get(`/holes/${hole.id}/tables/${table.id}`), [hole.id, table.id]);
  const [modal, setModal] = useState(null); const [errorsOnly, setErrorsOnly] = useState(false);
  const [sel, setSel] = useState([]); const [ctx, setCtx] = useState(null);
  useEffect(() => { if (!ctx) return; const f = () => setCtx(null); setTimeout(() => document.addEventListener("click", f), 0); return () => document.removeEventListener("click", f); }, [ctx]);
  if (st.loading && !st.data) return html`<${Loading} />`;
  if (st.error) return html`<${ErrorBox} error=${st.error} />`;
  const onState = (s, selOnly) => { if (selOnly) { setSel(s._sel || []); return; } const { _sel, ...rest } = s; st.setData(rest); };
  const del = () => api.post(`/holes/${hole.id}/tables/${table.id}/rows/batch`, { deletes: sel }).then((s) => { st.setData(s); setSel([]); toast(`Deleted ${sel.length} row(s)`); }, toastError);
  const base = `/holes/${hole.id}/tables/${table.id}/rows`;
  const run = (path, body, msg) => api.post(base + path, body).then((s) => { st.setData(s); setSel([]); if (msg) toast(typeof msg === "function" ? msg(s) : msg); }, toastError);
  const isInterval = table.rule_type === "interval";
  const others = hole.bundle.tables.filter((t) => t.id !== table.id && t.rule_type === "interval");
  const ctxItems = ctx && [
    { label: "Delete Selected Row(s)", icon: "trash", onClick: () => run("/batch", { deletes: ctx.rows.map((r) => r.id) }) },
    isInterval && { label: "Merge", icon: "rows", disabled: ctx.rows.length < 2, onClick: () => setModal({ type: "merge", rows: ctx.rows }) },
    isInterval && { label: "Split Row", icon: "rows", disabled: ctx.rows.length !== 1, onClick: () => setModal({ type: "split", row: ctx.rows[0] }) },
    { label: "Insert Row Above", icon: "plus", disabled: ctx.rows.length !== 1, onClick: () => run("/insert", { rowId: ctx.rows[0].id, position: "above" }) },
    { label: "Insert Row Below", icon: "plus", disabled: ctx.rows.length !== 1, onClick: () => run("/insert", { rowId: ctx.rows[0].id, position: "below" }) },
  ].filter(Boolean);
  const sum = st.data.summary;
  const ga = { nextError: (d) => TableGrid.api?.nextError(d), filter: (m) => TableGrid.api?.filter(m), jump: (d) => TableGrid.api?.jump(d), csv: () => TableGrid.api?.csv() };
  const yes = (b) => (b ? "Yes" : "No");
  return html`<div class="page" style="gap:0">
    <div style="flex:1;display:flex;flex-direction:column;gap:8px;min-width:0">
      ${reason && html`<div class="notice">${reason}</div>`}
      <div class="toolbar">
        <button class="iconbtn" title="Previous error" aria-label="Previous error" onClick=${() => ga.nextError(-1)}><${Icon} name="chevl" /></button>
        <span class=${"small " + (sum.errors ? "req" : "muted")}>${sum.errors} error${sum.errors === 1 ? "" : "s"}</span>
        <button class="iconbtn" title="Next error" aria-label="Next error" onClick=${() => ga.nextError(1)}><${Icon} name="chevr" /></button>
        <${Menu} left items=${[["overlap", "Intervals Overlapping This Row"], ["errors", "Rows With Errors"], ["warnings", "Rows With Warnings"]].map(([k, l]) => ({ label: (errorsOnly === k ? "✓ " : "") + l, disabled: k === "overlap" && !isInterval, onClick: () => { if (ga.filter(k)) setErrorsOnly(k); } }))
          .concat(["-", { label: "Clear All Filters", onClick: () => { ga.filter(null); setErrorsOnly(null); } }])}
          trigger=${(t) => html`<button class=${"iconbtn" + (errorsOnly ? " on" : "")} title="Filters" aria-label="Filters" onClick=${(e) => { e.stopPropagation(); t(); }}><${Icon} name="filter" /></button>`} />
        <span class="spacer"></span>
        ${editable && sel.length > 0 && html`<button class="btn" onClick=${del}><${Icon} name="trash" />Delete ${sel.length} row${sel.length === 1 ? "" : "s"}</button>`}
      </div>
      <${TableGrid} hole=${hole} table=${table} editable=${editable} state=${st.data} onState=${onState} onContext=${setCtx} />
      ${ctx && html`<div class="menu" role="menu" style=${`position:fixed;left:${ctx.x}px;top:${ctx.y}px;right:auto`} onClick=${(e) => e.stopPropagation()}>
        ${ctxItems.map((it) => html`<button disabled=${it.disabled} onClick=${() => { setCtx(null); it.onClick(); }}><${Icon} name=${it.icon} />${it.label}</button>`)}</div>`}
    </div>
    <${Panel} title="TABLE PROPERTIES" open=${panel}>
      <${Section} title=${table.name}><dl><dt>Description</dt><dd>${table.description || "—"}</dd><dt>Table Type</dt><dd>${{ interval: "Interval", depth: "Depth", data: "Data" }[table.rule_type]}</dd></dl></${Section}>
      <${Section} title="Table Data"><dl><dt>Status</dt><dd>${STATUS[hole.status]}</dd><dt>Row Count</dt><dd>${sum.rowCount}</dd><dt>Total Depth</dt><dd>${sum.totalDepth || "—"}</dd></dl>
        <div class="row"><button class="iconbtn" title="Download" aria-label="Download" onClick=${() => ga.csv()}><${Icon} name="download" /></button>
          <button class="iconbtn" title="Create Rows" aria-label="Create Rows" disabled=${!editable || table.rule_type !== "interval"} onClick=${() => setModal("create")}><${Icon} name="rows" /></button>
          <button class="iconbtn" title="Copy Rows" aria-label="Copy Rows" disabled=${!editable || !isInterval} onClick=${() => setModal("copy")}><${Icon} name="copy" /></button>
          <button class="iconbtn" title="Jump to Depth" aria-label="Jump to Depth" disabled=${table.rule_type === "data"} onClick=${() => setModal("jump")}><${Icon} name="jump" /></button></div></${Section}>
      ${(() => { const r = sel.length === 1 && st.data.rows.find((x) => x.id === sel[0]); return r && html`<${Section} title="Row Data"><dl>
        ${isInterval ? html`<dt>From</dt><dd>${r.from}</dd><dt>To</dt><dd>${r.to}</dd>` : table.rule_type === "depth" ? html`<dt>Depth</dt><dd>${r.from}</dd>` : ""}
        <dt>Created By</dt><dd>${r.createdBy}</dd><dt>Created On</dt><dd>${fmtDateTime(r.createdOn)}</dd><dt>Modified By</dt><dd>${r.modifiedBy}</dd><dt>Modified On</dt><dd>${fmtDateTime(r.modifiedOn)}</dd><dt>Row ID</dt><dd class="small">${r.id}</dd></dl>
        ${r.issues.map((i, k) => html`<div key=${k} class=${"small " + (i.severity === "warning" ? "muted" : "req")}>${i.message}</div>`)}</${Section}>`; })()}
      <${Section} title="Table Validations"><dl><dt>Linked to Litho</dt><dd>${yes(table.link_lithology)}</dd><dt>Determines Actual Depth</dt><dd>${yes(table.determines_depth)}</dd><dt>Allow Gaps</dt><dd>${yes(table.allow_gaps)}</dd>
        <dt>Allow Overlaps</dt><dd>${yes(table.allow_overlaps)}</dd><dt>Allow Duplicates</dt><dd>${yes(table.allow_duplicates)}</dd>
        <dt>Errors</dt><dd class=${sum.errors ? "req" : ""}>${sum.errors}</dd><dt>Warnings</dt><dd>${sum.warnings}</dd></dl></${Section}>
    </${Panel}>
    ${modal === "create" && html`<${CreateRows} table=${table} hole=${hole} onClose=${() => setModal(null)} onDone=${(s) => st.setData(s)} />`}
    ${modal === "jump" && html`<${JumpToDepth} onClose=${() => setModal(null)} onJump=${(d) => ga.jump(d)} />`}
    ${modal === "copy" && html`<${CopyRowsModal} tables=${others} onClose=${() => setModal(null)} onCopy=${(src) => run("/copy", { sourceTableId: src }, (s) => `Copied ${s.copied} row(s)`)} />`}
    ${modal?.type === "merge" && html`<${MergeModal} rows=${modal.rows} onClose=${() => setModal(null)} onMerge=${(keep) => run("/merge", { rowIds: modal.rows.map((r) => r.id), keepRowId: keep }, "Intervals merged")} />`}
    ${modal?.type === "split" && html`<${SplitModal} row=${modal.row} onClose=${() => setModal(null)} onSplit=${(d) => run("/split", { rowId: modal.row.id, depth: d }, "Interval split")} />`}
  </div>`;
}

// ------------------------------------------------------------------ page
function SheetSwitcher({ hole, sheet, tables }) {
  const [open, setOpen] = useState(false); const [q, setQ] = useState("");
  const items = [{ id: "header", name: "Header" }, { id: "coordinates", name: "Coordinates" }, ...tables.map((t) => ({ id: t.id, name: t.name, badge: t.special_type !== "none" ? t.special_type.toUpperCase() : "" })), { id: "assays", name: "Assay Results" }];
  const cur = items.find((i) => i.id === sheet) || items[0];
  return html`<span class="menu-wrap"><button class="btn text" style="font-size:20px;font-weight:600;color:var(--c-text);padding:0 4px" onClick=${() => setOpen(!open)}>
    ${hole.holeNumber} / ${cur.name}<${Icon} name="chevd" /></button>
    ${open && html`<div class="menu left" style="min-width:260px"><div style="padding:6px 8px"><input placeholder="Search" style="width:100%" value=${q} onInput=${(e) => setQ(e.target.value)} autofocus /></div>
      ${items.filter((i) => i.name.toLowerCase().includes(q.toLowerCase())).map((i) => html`<button onClick=${() => { setOpen(false); navigate(`/holes/${hole.id}?sheet=${i.id}`); }}>
        ${i.name}${i.badge && html`<span class="badge special">${i.badge}</span>`}</button>`)}</div>`}</span>`;
}

export function HolePage({ holeId, sheet }) {
  const ld = useLoad(() => api.get(`/holes/${holeId}`), [holeId]);
  const [editMode, setEditMode] = useState(true); const [panel, setPanel] = useState(true); const [modal, setModal] = useState(null);
  if (ld.loading && !ld.data) return html`<${Loading} />`;
  if (ld.error) return html`<div class="page-body"><${ErrorBox} error=${ld.error} /></div>`;
  const hole = ld.data; const setHole = (h) => ld.setData(typeof h === "function" ? h : h);
  const tables = hole.bundle.tables; const table = tables.find((t) => t.id === sheet);
  const canWrite = hole.role !== "reader"; const active = hole.state === "active";
  const headerEditable = canWrite && active && editMode;
  const tableEditable = headerEditable && hole.status === "in_progress";
  const reason = !canWrite ? "You have read-only access to this project." : !active ? `This hole is ${STATE[hole.state]} and is read-only.`
    : hole.status !== "in_progress" ? "Set the Status to In Progress to edit tables." : !editMode ? "Turn on edit mode to make changes." : "";
  const headerOk = !(hole.headerIssues || []).filter((i) => i.severity !== "warning").length;
  const setStatus = (s) => api.post(`/holes/${hole.id}/status`, { status: s }).then((h) => { ld.setData({ ...hole, ...h }); toast(`Status changed to ${STATUS[s]}`); }, toastError);
  const project = { id: hole.projectId, name: hole.projectName };
  const holeActions = [{ label: "Edit Name", icon: "edit", disabled: !canWrite || !active, onClick: () => setModal("rename") },
    { label: "Change State", icon: "state", disabled: !canWrite, onClick: () => setModal("state") },
    { label: "Export", icon: "download", onClick: () => setModal("export") },
    { label: "Clone", icon: "copy", disabled: !canWrite, onClick: () => setModal("clone") },
    { label: "Delete", icon: "trash", disabled: !canWrite || hole.state === "locked", onClick: () => setModal("delete") }];
  return html`<div class="page"><div class="page-body">
    <${PageHead} crumbs=${[{ label: "Projects", href: "/projects" }, { label: hole.projectName, href: `/projects/${hole.projectId}/drillhole` }, { label: "Drill Holes", href: `/projects/${hole.projectId}/drillhole` },
      { label: hole.activityName }, { label: hole.holeNumber }]}
      title=${html`<${SheetSwitcher} hole=${hole} sheet=${table ? table.id : ["coordinates", "assays"].includes(sheet) ? sheet : "header"} tables=${tables} />
        ${hole.state !== "active" && html`<span class=${"badge " + hole.state}>${hole.state.toUpperCase()}</span>`}
        <${Menu} left items=${holeActions} />`}
      right=${html`<div class="row" style="margin-left:auto">
        ${!active || !canWrite ? html`<span class="iconbtn" title="Read only"><${Icon} name="eye" /></span>`
          : html`<button class=${"iconbtn" + (editMode ? " on" : "")} title="Edit mode" aria-pressed=${editMode} onClick=${() => setEditMode(!editMode)}><${Icon} name="edit" /></button>`}
        <button class="iconbtn" title="Open Striplog" aria-label="Open Striplog" onClick=${() => navigate(`/holes/${hole.id}/striplog`)}><${Icon} name="striplog" /></button>
        <${Menu} items=${[{ label: "New", onClick: () => setStatus("new"), disabled: hole.status === "new" },
          { label: "In Progress", onClick: () => setStatus("in_progress"), disabled: hole.status === "in_progress" || !headerOk,
            title: headerOk ? "" : "Complete the required header fields first" }]}
          trigger=${(t) => html`<button class="btn" disabled=${!canWrite || !active} onClick=${t}><span class=${"status " + hole.status}>${STATUS[hole.status]}</span><${Icon} name="chevd" size="14" /></button>`} />
        <button class="iconbtn" aria-label="Toggle properties" onClick=${() => setPanel(!panel)}><${Icon} name=${panel ? "chevr" : "chevl"} /></button></div>`} />
    ${table ? html`<${TableView} key=${table.id} hole=${hole} table=${table} editable=${tableEditable && table.access !== "ro"} reason=${table.access === "ro" ? "Your group has read-only access to this table." : reason} panel=${panel} />`
      : html`<div class="page" style="gap:0"><div style="flex:1;min-width:0">
          ${!headerEditable && reason && !reason.startsWith("Set the Status") && html`<div class="notice" style="margin-bottom:8px">${reason}</div>`}
          ${sheet === "assays" ? html`<${AssaySheet} hole=${hole} />` : sheet === "coordinates" ? html`<${CoordinatesForm} key=${hole.id} hole=${hole} editable=${headerEditable} onSaved=${(c) => ld.setData((h) => ({ ...h, coordinates: c }))} />`
            : html`<${HeaderForm} hole=${hole} setHole=${setHole} editable=${headerEditable} />`}</div>
        <${Panel} open=${panel}><${HoleProperties} hole=${hole} project=${project} actions=${holeActions.filter((x) => x.label !== "Export")}
          onExport=${() => setModal("export")} onTemplate=${(tid) => exportHoles(hole.projectId, [hole.id], { templateId: tid })} />
          <${Section} title="Tables"><a href=${`#/holes/${hole.id}?sheet=header`}>Header</a><a href=${`#/holes/${hole.id}?sheet=coordinates`}>Coordinates</a>${tables.map((t) => html`<a href=${`#/holes/${hole.id}?sheet=${t.id}`}>${t.name}</a>`)}<a href=${`#/holes/${hole.id}?sheet=assays`}>Assay Results</a></${Section}></${Panel}></div>`}
  </div>
  ${modal === "clone" && html`<${CloneHole} hole=${hole} tables=${tables} onClose=${() => setModal(null)} onDone=${(h) => navigate(`/holes/${h.id}`)} />`}
  ${modal === "rename" && html`<${RenameHole} hole=${hole} onClose=${() => setModal(null)} onDone=${() => ld.reload()} />`}
  ${modal === "state" && html`<${ChangeState} holes=${[hole]} onClose=${() => setModal(null)} onDone=${() => ld.reload()} />`}
  ${modal === "export" && html`<${ExportOptions} projectId=${hole.projectId} count=${1} onClose=${() => setModal(null)} onExport=${(o) => exportHoles(hole.projectId, [hole.id], o)} />`}
  ${modal === "delete" && html`<${TypedDelete} title="Delete Drill Hole" what="drill hole" name=${hole.holeNumber} onClose=${() => setModal(null)}
    onConfirm=${() => api.del(`/holes/${hole.id}?confirm=${encodeURIComponent(hole.holeNumber)}`).then(() => { toast(`Deleted ${hole.holeNumber}`); navigate(`/projects/${hole.projectId}/drillhole`); })} />`}
  </div>`;
}
