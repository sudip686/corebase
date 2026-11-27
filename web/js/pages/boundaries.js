// OBS-040 Project boundaries: "{Project} / Boundaries", Upload KML File, map with drawing tools,
// floating Grid panel (WGS 84, Decimal / Degree) and a collapsible BOUNDARIES list.
import { html, useState, useEffect, useRef, api, useLoad, Loading, ErrorBox, Icon, PageHead, navigate, toast, toastError } from "../lib.js";

const dms = (v, pos, neg) => {
  const a = Math.abs(v), d = Math.floor(a), m = Math.floor((a - d) * 60), s = ((a - d) * 60 - m) * 60;
  return `${d}°${String(m).padStart(2, "0")}′${s.toFixed(1).padStart(4, "0")}″${v >= 0 ? pos : neg}`;
};
export const fmtLatLng = (lat, lng, mode) => (mode === "degree" ? `${dms(lat, "N", "S")} ${dms(lng, "E", "W")}` : `${lat.toFixed(6)}, ${lng.toFixed(6)}`);

const COLORS = ["#1F6FEB", "#D9480F", "#2B8A3E", "#9C36B5", "#C92A2A", "#0B7285"];

export function BoundariesPage({ projectId }) {
  const ld = useLoad(() => api.get(`/projects/${projectId}/boundaries`), [projectId]);
  const [items, setItems] = useState(null); const [dirty, setDirty] = useState(false); const [saving, setSaving] = useState(false);
  const [tool, setTool] = useState("select"); const [sel, setSel] = useState(null); const [draft, setDraft] = useState([]);
  const [mode, setMode] = useState("decimal"); const [cursor, setCursor] = useState(null); const [open, setOpen] = useState(true);
  const el = useRef(); const map = useRef(); const layer = useRef(); const kml = useRef(); const st = useRef({});
  useEffect(() => { if (ld.data) { setItems(ld.data.items); setDirty(false); } }, [ld.data]);
  st.current = { tool, draft, items };
  const change = (next) => { setItems(next); setDirty(true); };

  // map set-up once the container exists
  useEffect(() => {
    if (!window.L || !el.current || map.current) return;
    const m = window.L.map(el.current, { doubleClickZoom: false });
    window.L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}", { maxZoom: 19, attribution: "Imagery © Esri" }).addTo(m);
    window.L.control.scale?.().addTo(m);
    layer.current = window.L.layerGroup().addTo(m);
    m.setView([0, 0], 2);
    m.on("mousemove", (e) => setCursor(e.latlng));
    m.on("click", (e) => {
      const { tool: t, draft: d } = st.current;
      const p = [e.latlng.lat, e.latlng.lng];
      if (t === "polygon") setDraft([...d, p]);
      if (t === "rectangle") {
        if (!d.length) setDraft([p]);
        else { const [a] = d; finish([[a[0], a[1]], [a[0], p[1]], [p[0], p[1]], [p[0], a[1]]]); }
      }
    });
    m.on("dblclick", () => { const { tool: t, draft: d } = st.current; if (t === "polygon" && d.length >= 3) finish(d); });
    map.current = m;
    return () => { m.remove(); map.current = null; };
  }, [!!items]);

  const finish = (pts) => {
    const cur = st.current.items || [];
    const b = { id: crypto.randomUUID(), name: `Boundary ${cur.length + 1}`, points: pts };
    setItems([...cur, b]); setDirty(true); setDraft([]); setSel(b.id); setTool("select");
  };

  // redraw polygons and the in-progress draft
  useEffect(() => {
    const m = map.current, g = layer.current; if (!m || !g || !items) return;
    g.clearLayers();
    items.forEach((b, i) => {
      const poly = window.L.polygon(b.points, { color: COLORS[i % COLORS.length], weight: sel === b.id ? 4 : 2, fillOpacity: sel === b.id ? 0.3 : 0.15 });
      poly.bindTooltip(b.name);
      poly.on("click", (e) => {
        if (st.current.tool === "erase") { change(st.current.items.filter((x) => x.id !== b.id)); setSel(null); }
        else if (st.current.tool === "select") { setSel(b.id); }
        window.L.DomEvent.stopPropagation(e);
      });
      poly.addTo(g);
    });
    if (draft.length) window.L.polyline(draft, { color: "#FAB005", dashArray: "4 4" }).addTo(g);
    draft.forEach((p) => window.L.circleMarker(p, { radius: 4, color: "#FAB005" }).addTo(g));
  }, [items, sel, draft]);

  // fit to boundaries the first time they load
  const fitted = useRef(false);
  useEffect(() => {
    const m = map.current; if (!m || !items || fitted.current) return;
    const all = items.flatMap((b) => b.points);
    if (all.length) { m.fitBounds(all, { padding: [30, 30] }); fitted.current = true; }
    setTimeout(() => m.invalidateSize(), 50);
  }, [items, map.current]);

  useEffect(() => {
    const k = (e) => { if (e.key === "Escape") { setDraft([]); } if (e.key === "Enter" && st.current.tool === "polygon" && st.current.draft.length >= 3) finish(st.current.draft); };
    document.addEventListener("keydown", k); return () => document.removeEventListener("keydown", k);
  }, []);

  if (ld.error) return html`<div class="page-body"><${ErrorBox} error=${ld.error} /></div>`;
  if (!items) return html`<${Loading} />`;
  const name = ld.data.project.name;
  const save = () => { setSaving(true); api.put(`/projects/${projectId}/boundaries`, { items }).then((r) => { setItems(r.items); setDirty(false); toast("Boundaries saved"); }, toastError).finally(() => setSaving(false)); };
  const upload = (f) => { if (!f) return; const fd = new FormData(); fd.append("file", f);
    api.post(`/projects/${projectId}/boundaries/kml`, fd).then((r) => { change([...items, ...r.items]); toast(`${r.items.length} boundar${r.items.length === 1 ? "y" : "ies"} added from KML — Save to keep them`);
      const all = r.items.flatMap((b) => b.points); if (all.length) map.current?.fitBounds(all, { padding: [30, 30] }); }, toastError); };
  const toolBtn = (k, icon, label) => html`<button class=${"iconbtn" + (tool === k ? " on" : "")} title=${label} aria-label=${label} aria-pressed=${tool === k} onClick=${() => { setTool(k); setDraft([]); }}><${Icon} name=${icon} /></button>`;
  const selB = items.find((b) => b.id === sel);
  return html`<div class="page-body">
    <${PageHead} crumbs=${[{ label: "Site Settings", href: "/configuration" }, { label: "Projects", href: "/configuration/projects" }, { label: name, href: `/configuration/projects/${projectId}` }, { label: "Boundaries" }]}
      title=${`${name} / Boundaries`}
      right=${html`<div class="row" style="margin-left:auto">
        <button class="btn outline" onClick=${() => kml.current.click()}><${Icon} name="upload" />Upload KML File</button>
        <input ref=${kml} type="file" accept=".kml,application/vnd.google-earth.kml+xml" hidden onChange=${(e) => { upload(e.target.files[0]); e.target.value = ""; }} />
        <button class="btn primary" disabled=${!dirty || saving} onClick=${save}>${saving ? "Saving…" : "Save"}</button></div>`} />
    <div class="banner"><a onClick=${() => (!dirty || confirmLeave()) && navigate(`/configuration/projects/${projectId}`)}>‹ Back to ${name}</a></div>
    <div class="boundary-page">
      ${window.L ? html`<div ref=${el} class="mapbox big" role="application" aria-label="Boundary map"></div>` : html`<div class="muted">Map unavailable (map library did not load).</div>`}
      <div class="boundary-panel">
        <div class="section-title">Grid</div>
        <div class="row"><select aria-label="Grid" value="wgs84"><option value="wgs84">WGS 84</option></select>
          <div class="seg" role="group" aria-label="Coordinate format">
            <button class=${"btn small" + (mode === "decimal" ? " primary" : "")} onClick=${() => setMode("decimal")}>Decimal</button>
            <button class=${"btn small" + (mode === "degree" ? " primary" : "")} onClick=${() => setMode("degree")}>Degree</button></div></div>
        <div class="small muted" aria-live="polite">${cursor ? fmtLatLng(cursor.lat, cursor.lng, mode) : "Move over the map to see coordinates"}</div>
        <div class="section-title" style="cursor:pointer" onClick=${() => setOpen(!open)}>${open ? "▾" : "▸"} BOUNDARIES (${items.length})</div>
        ${open && html`<div class="links-col">${!items.length && html`<div class="small muted">No boundaries yet. Draw one with the tools on the right, or upload a KML file.</div>`}
          ${items.map((b) => html`<div key=${b.id} class=${"row small" + (sel === b.id ? " sel" : "")}>
            <input aria-label="Boundary name" value=${b.name} onFocus=${() => setSel(b.id)} onInput=${(e) => change(items.map((x) => (x.id === b.id ? { ...x, name: e.target.value } : x)))} />
            <button class="iconbtn" title="Zoom to" aria-label=${"Zoom to " + b.name} onClick=${() => { setSel(b.id); map.current?.fitBounds(b.points, { padding: [30, 30] }); }}><${Icon} name="search" size="14" /></button>
            <button class="iconbtn" title="Delete" aria-label=${"Delete " + b.name} onClick=${() => { change(items.filter((x) => x.id !== b.id)); if (sel === b.id) setSel(null); }}><${Icon} name="trash" size="14" /></button></div>`)}</div>`}
        ${selB && html`<div class="small muted">${selB.points.length} points · first ${fmtLatLng(selB.points[0][0], selB.points[0][1], mode)}</div>`}
        ${tool === "polygon" && html`<div class="small">Click to add points; double-click or press Enter to finish (${draft.length} point${draft.length === 1 ? "" : "s"}). Esc cancels.</div>`}
        ${tool === "rectangle" && html`<div class="small">${draft.length ? "Click the opposite corner." : "Click the first corner."}</div>`}
        ${tool === "erase" && html`<div class="small">Click a boundary to delete it.</div>`}
      </div>
      <div class="boundary-tools" role="toolbar" aria-label="Drawing tools">
        ${toolBtn("select", "eye", "Select")}${toolBtn("rectangle", "grid", "Draw rectangle")}${toolBtn("polygon", "edit", "Draw polygon")}${toolBtn("erase", "trash", "Erase")}
      </div>
    </div></div>`;
}

function confirmLeave() {
  toast("You have unsaved boundary changes — Save them first.", "error");
  return false;
}
