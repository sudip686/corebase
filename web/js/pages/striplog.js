// SCR-09 Striplog: per-activity layout of columns (Show values / Show colours), legend, depth ruler, export.
import { html, useState, useRef, api, useLoad, Loading, ErrorBox, Icon, Menu, Modal, Field, PageHead, toast, toastError } from "../lib.js";

const TRACK_W = 130, RULER_W = 60, TOP = 34;

function Builder({ data, onClose, onSave }) {
  const [cols, setCols] = useState(data.layout.columns.map((c) => ({ ...c })));
  const add = (tableId, columnId) => !cols.some((c) => c.tableId === tableId && c.columnId === columnId) && setCols([...cols, { tableId, columnId, mode: "values" }]);
  return html`<${Modal} title="Customize striplog columns" icon="striplog" wide onClose=${onClose} footer=${html`<button class="btn text" onClick=${onClose}>Cancel</button><button class="btn primary" onClick=${() => onSave(cols)}>Save</button>`}>
    ${data.tables.map((t) => html`<div class="section-block"><div class="row"><b>${t.name}</b>${t.special_type !== "none" && html`<span class="badge special">${t.special_type.toUpperCase()}</span>`}
      <span class="small muted">${t.rule_type === "interval" ? "Interval" : "Depth"}</span><span class="spacer"></span>
      <${Menu} items=${t.columns.map((c) => ({ label: c.name, onClick: () => add(t.id, c.id) }))} trigger=${(o) => html`<button class="iconbtn" aria-label="Choose column(s)" title="Choose column(s)" onClick=${o}><${Icon} name="plus" /></button>`} /></div>
      ${cols.filter((c) => c.tableId === t.id).map((c) => { const def = t.columns.find((x) => x.id === c.columnId); return def && html`<div class="row small" style="margin-top:6px">${def.name}<span class="spacer"></span>
        <select aria-label=${"Display mode for " + def.name} value=${c.mode} onChange=${(e) => setCols(cols.map((x) => (x === c ? { ...x, mode: e.target.value } : x)))}>
          <option value="values">Show values</option><option value="colours" disabled=${def.type !== "list"}>Show colours</option></select>
        <button class="iconbtn" aria-label="Remove column" onClick=${() => setCols(cols.filter((x) => x !== c))}><${Icon} name="x" size="14" /></button></div>`; })}</div>`)}
  </${Modal}>`;
}

function ExportDialog({ kind, defName, onClose, onExport }) {
  const [name, setName] = useState(defName); const [size, setSize] = useState("A4"); const [orient, setOrient] = useState("portrait");
  return html`<${Modal} title=${kind === "pdf" ? "Export as PDF" : "Export as Image"} icon="download" onClose=${onClose} footer=${html`<button class="btn text" onClick=${onClose}>Cancel</button><button class="btn primary" disabled=${!name.trim()} onClick=${() => { onExport({ name, size, orient }); onClose(); }}>Export</button>`}>
    <${Field} label="Name" required><input value=${name} onInput=${(e) => setName(e.target.value)} /></${Field}>
    ${kind === "pdf" && html`<${Field} label="Page size"><select value=${size} onChange=${(e) => setSize(e.target.value)}>${["A4", "A3", "A2", "A1", "A0", "LETTER", "LEGAL", "TABLOID"].map((s) => html`<option>${s}</option>`)}</select></${Field}>
      <${Field} label="Orientation"><select value=${orient} onChange=${(e) => setOrient(e.target.value)}><option value="portrait">Portrait</option><option value="landscape">Landscape</option></select></${Field}>`}
  </${Modal}>`;
}

function colourOf(lists, def, v) { return (lists[def.list_id] || []).find((o) => o.value === v)?.colour || ""; }

function StripSvg({ data, scale, svgRef }) {
  const cols = data.layout.columns.map((c) => { const t = data.tables.find((x) => x.id === c.tableId); return t && { ...c, table: t, def: t.columns.find((x) => x.id === c.columnId) }; }).filter((c) => c && c.def);
  let maxD = 0;
  for (const rows of Object.values(data.rows)) for (const r of rows) maxD = Math.max(maxD, parseFloat(r.to ?? r.from) || 0);
  maxD = Math.max(10, Math.ceil(maxD / 10) * 10);
  const H = TOP + maxD * scale + 20, W = RULER_W + cols.length * TRACK_W + 10;
  const y = (d) => TOP + d * scale;
  const tick = maxD * scale > 1500 ? 50 : scale >= 8 ? 5 : 10;
  const ticks = []; for (let d = 0; d <= maxD; d += tick) ticks.push(d);
  return html`<svg ref=${svgRef} xmlns="http://www.w3.org/2000/svg" width=${W} height=${H} viewBox=${`0 0 ${W} ${H}`} style="background:#fff;font-family:Inter,Arial,sans-serif">
    <text x="4" y="20" font-size="11" font-weight="600" fill="#5B6576">Depth</text>
    ${ticks.map((d) => html`<g><line x1=${RULER_W - 10} x2=${RULER_W} y1=${y(d)} y2=${y(d)} stroke="#8A93A3" /><text x=${RULER_W - 14} y=${y(d) + 4} font-size="10" text-anchor="end" fill="#5B6576">${d}</text></g>`)}
    <line x1=${RULER_W} x2=${RULER_W} y1=${TOP} y2=${y(maxD)} stroke="#8A93A3" />
    ${cols.map((c, i) => { const x0 = RULER_W + 6 + i * TRACK_W, w = TRACK_W - 10; const rows = data.rows[c.table.id] || [];
      return html`<g><text x=${x0 + w / 2} y="14" font-size="11" font-weight="600" text-anchor="middle" fill="#1A1F2B">${c.def.name}</text>
        <text x=${x0 + w / 2} y="27" font-size="9" text-anchor="middle" fill="#8A93A3">${c.table.name}</text>
        <rect x=${x0} y=${TOP} width=${w} height=${maxD * scale} fill="none" stroke="#DDE2EA" />
        ${rows.map((r) => { const v = r.values[c.columnId]; const f = parseFloat(r.from), t = parseFloat(r.to);
          if (!isFinite(f)) return null;
          if (c.table.rule_type === "depth" || !isFinite(t)) return html`<g><line x1=${x0} x2=${x0 + w} y1=${y(f)} y2=${y(f)} stroke="#1F6FEB" /><text x=${x0 + 4} y=${y(f) - 2} font-size="10" fill="#1A1F2B">${v ?? ""}</text></g>`;
          const h = Math.max(1, (t - f) * scale); const fill = c.mode === "colours" ? colourOf(data.lists, c.def, v) || "#EEF1F5" : "#fff";
          const label = v === undefined || v === null ? "" : String(v);
          return html`<g><rect x=${x0} y=${y(f)} width=${w} height=${h} fill=${fill} stroke="#5B6576" stroke-width="0.6"><title>${`${r.from} - ${r.to}: ${label}`}</title></rect>
            ${(c.mode === "values" || !colourOf(data.lists, c.def, v)) && h >= 11 && html`<text x=${x0 + 4} y=${y(f) + Math.min(h / 2 + 4, 14)} font-size="10" fill="#1A1F2B">${label.slice(0, 18)}</text>`}</g>`; })}</g>`; })}
  </svg>`;
}

function Legend({ data }) {
  const [open, setOpen] = useState(true);
  const items = data.layout.columns.map((c) => { const t = data.tables.find((x) => x.id === c.tableId); const def = t?.columns.find((x) => x.id === c.columnId); return def && def.type === "list" && { def, opts: data.lists[def.list_id] || [] }; }).filter(Boolean);
  if (!items.length) return null;
  return html`<div class="card" style="min-width:200px;align-self:flex-start"><div class="card-title" style="cursor:pointer" onClick=${() => setOpen(!open)}>LEGEND<span style="margin-left:auto"><${Icon} name=${open ? "chevd" : "chevr"} /></span></div>
    ${open && html`<div class="card-body">${items.map(({ def, opts }) => html`<div style="margin-bottom:8px"><b class="small">${def.name}</b>${opts.map((o) => html`<div class="row small"><span style=${`width:14px;height:14px;border:1px solid #999;background:${o.colour || "#fff"}`}></span>${o.value}<span class="muted">${o.description}</span></div>`)}</div>`)}</div>`}</div>`;
}

export function StriplogPage({ holeId }) {
  const ld = useLoad(() => api.get(`/holes/${holeId}/striplog`), [holeId]);
  const [scale, setScale] = useState(8); const [modal, setModal] = useState(null); const svgRef = useRef();
  if (ld.loading && !ld.data) return html`<${Loading} />`;
  if (ld.error) return html`<div class="page-body"><${ErrorBox} error=${ld.error} /></div>`;
  const data = ld.data;
  const save = (cols) => api.put(`/holes/${holeId}/striplog`, { columns: cols }).then((r) => { ld.setData({ ...data, layout: r.layout }); setModal(null); toast("Striplog saved"); }, toastError);
  const svgText = () => new XMLSerializer().serializeToString(svgRef.current);
  const exportImage = ({ name }) => {
    const svg = svgRef.current; const img = new Image(); const url = URL.createObjectURL(new Blob([svgText()], { type: "image/svg+xml" }));
    img.onload = () => { const c = document.createElement("canvas"); c.width = svg.width.baseVal.value * 2; c.height = svg.height.baseVal.value * 2;
      const ctx = c.getContext("2d"); ctx.scale(2, 2); ctx.fillStyle = "#fff"; ctx.fillRect(0, 0, c.width, c.height); ctx.drawImage(img, 0, 0);
      c.toBlob((b) => { const a = document.createElement("a"); a.href = URL.createObjectURL(b); a.download = `${name}.png`; a.click(); }); URL.revokeObjectURL(url); };
    img.src = url;
  };
  const exportPdf = ({ name, size, orient }) => {
    const w = window.open("", "_blank");
    if (!w) return toast("Allow pop-ups to export the PDF.", "error");
    w.document.write(`<!DOCTYPE html><html><head><title>${name.replace(/</g, "")}</title><style>@page{size:${size} ${orient};margin:12mm}body{margin:0;font-family:Arial}h1{font-size:14px}svg{max-width:100%;height:auto}</style></head><body><h1>Striplog ${data.title.replace(/</g, "")}</h1>${svgText()}</body></html>`);
    w.document.close(); w.focus(); setTimeout(() => w.print(), 300);
  };
  const empty = !data.layout.columns.length;
  return html`<div class="page-body">
    <${PageHead} crumbs=${[{ label: "Projects", href: "/projects" }, { label: data.holeNumber, href: `/holes/${holeId}` }, { label: "Striplog" }]} title=${`Striplog ${data.title}`}
      right=${html`<div class="row" style="margin-left:auto">${data.canEdit && html`<button class="iconbtn" title="Edit Striplog" aria-label="Edit Striplog" onClick=${() => setModal("build")}><${Icon} name="edit" /></button>`}
        <${Menu} items=${[data.canEdit && { label: "Edit Striplog", icon: "edit", onClick: () => setModal("build") }, { label: "Export as PDF", icon: "file", disabled: empty, onClick: () => setModal("pdf") },
          { label: "Export as Image", icon: "download", disabled: empty, onClick: () => setModal("img") }]} />
        <label class="row small">Scale<input type="range" min="2" max="40" value=${scale} onInput=${(e) => setScale(+e.target.value)} aria-label="Scale" /></label></div>`} />
    ${empty ? html`<div class="card"><div class="empty"><${Icon} name="striplog" size="40" /><div class="big">You haven't built your striplog yet.</div><div>Get started by clicking the ✏ button above.</div></div></div>`
      : html`<div class="row" style="align-items:flex-start;gap:16px"><${Legend} data=${data} /><div class="card" style="overflow:auto;max-height:calc(100vh - 200px)"><${StripSvg} data=${data} scale=${scale} svgRef=${svgRef} /></div></div>`}
    ${modal === "build" && html`<${Builder} data=${data} onClose=${() => setModal(null)} onSave=${save} />`}
    ${(modal === "pdf" || modal === "img") && html`<${ExportDialog} kind=${modal} defName=${`Striplog ${data.holeNumber}`} onClose=${() => setModal(null)} onExport=${modal === "pdf" ? exportPdf : exportImage} />`}
  </div>`;
}
