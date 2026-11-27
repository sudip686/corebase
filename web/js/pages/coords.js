// Collar coordinates: Map View (Leaflet + OSM tiles, proj4 reprojection) and the Coordinates sheet.
import { html, useState, useEffect, useRef, api, useLoad, Field, Icon, navigate, toastError } from "../lib.js";

/** Convert stored collar coordinates to [lat, lon] for the map, or null. */
export function toLatLon(c) {
  if (!c || !c.grid || c.x == null || c.y == null) return null;
  const x = parseFloat(c.x), y = parseFloat(c.y);
  if (!isFinite(x) || !isFinite(y)) return null;
  if (c.grid.geographic) return Math.abs(y) <= 90 && Math.abs(x) <= 180 ? [y, x] : null;
  if (!c.grid.proj4 || !window.proj4) return null;
  try { const [lon, lat] = window.proj4(c.grid.proj4, "WGS84", [x, y]); return isFinite(lat) && isFinite(lon) ? [lat, lon] : null; } catch { return null; }
}

export function MapBox({ points, big, polygons = [] }) {
  const el = useRef(); const map = useRef();
  useEffect(() => {
    if (!window.L || !el.current) return;
    map.current = window.L.map(el.current, { zoomControl: true, attributionControl: true, scrollWheelZoom: false });
    window.L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 18, attribution: "© OpenStreetMap contributors" }).addTo(map.current);
    return () => map.current?.remove();
  }, []);
  useEffect(() => {
    const m = map.current; if (!m) return;
    m.eachLayer((l) => { if (l instanceof window.L.CircleMarker || l instanceof window.L.Polygon) m.removeLayer(l); });
    polygons.forEach((b) => window.L.polygon(b.points, { color: "#D9480F", weight: 2, fillOpacity: 0.08 }).bindTooltip(b.name).addTo(m));   // project boundaries
    const ll = points.filter((p) => p.latlon);
    ll.forEach((p) => window.L.circleMarker(p.latlon, { radius: 6, color: "#1F6FEB", weight: 2, fillOpacity: 0.8 }).bindTooltip(p.label).addTo(m));
    const allPts = [...ll.map((p) => p.latlon), ...polygons.flatMap((b) => b.points)];
    if (ll.length === 1 && !polygons.length) m.setView(ll[0].latlon, 13); else if (allPts.length > 1) m.fitBounds(allPts, { padding: [20, 20] });
    else if (allPts.length === 1) m.setView(allPts[0], 13); else m.setView([0, 0], 1);
    setTimeout(() => m.invalidateSize(), 50);
  }, [JSON.stringify(points), JSON.stringify(polygons)]);
  if (!window.L) return html`<div class="muted small">Map unavailable (map library did not load).</div>`;
  return html`<div ref=${el} class=${"mapbox" + (big ? " big" : "")} role="img" aria-label="Map of drill hole collars"></div>`;
}

export function MapView({ hole }) {
  const ld = useLoad(() => api.get(`/holes/${hole.id}/coordinates`), [hole.id, hole.version]);
  const bd = useLoad(() => (hole.projectId ? api.get(`/projects/${hole.projectId}/boundaries`) : Promise.resolve({ items: [] })), [hole.projectId]);
  const ll = toLatLon(ld.data);
  if (ld.loading && !ld.data) return html`<div class="muted small">Loading…</div>`;
  if (!ll) return html`<div class="contents"><div class="muted small">No Coordinates</div><a onClick=${() => navigate(`/holes/${hole.id}?sheet=coordinates`)}>Add Coordinates</a></div>`;
  return html`<div class="contents"><${MapBox} points=${[{ latlon: ll, label: hole.holeNumber }]} polygons=${bd.data?.items || []} /><div class="small muted">${ld.data.grid.name}: ${ld.data.x}, ${ld.data.y}${ld.data.z ? ", " + ld.data.z : ""}</div></div>`;
}

export function CoordinatesForm({ hole, editable, onSaved }) {
  const grids = useLoad(() => api.get("/grids"), []);
  const [c, setC] = useState({ gridId: hole.coordinates?.gridId || "", x: hole.coordinates?.x ?? "", y: hole.coordinates?.y ?? "", z: hole.coordinates?.z ?? "" });
  const [issues, setIssues] = useState(hole.coordinateIssues || []); const [saving, setSaving] = useState("");
  const saved = useRef(JSON.stringify(c));
  const commit = (next) => {
    const body = JSON.stringify(next); if (body === saved.current) return;
    setSaving("Saving…");
    api.put(`/holes/${hole.id}/coordinates`, next).then((r) => { saved.current = body; setIssues(r.issues); setSaving("All changes saved"); onSaved?.(r.coordinates); },
      (e) => { setSaving(""); toastError(e); });
  };
  const grid = (grids.data?.items || []).find((g) => g.id === c.gridId);
  const geo = grid?.geographic;
  const err = (k) => issues.filter((i) => i.field === k).map((i) => i.message).join(" · ");
  const num = (k, label) => html`<${Field} label=${label} required=${k !== "z"} error=${err(k)}><input inputmode="decimal" disabled=${!editable} value=${c[k]} aria-label=${label}
    onInput=${(e) => setC({ ...c, [k]: e.target.value })} onBlur=${() => commit(c)} onKeyDown=${(e) => e.key === "Enter" && e.target.blur()} /></${Field}>`;
  const ll = toLatLon({ ...c, grid });
  return html`<div style="display:flex;flex-direction:column;gap:12px"><div class="saving sr-only" aria-live="polite">${saving}</div>
    <div class="section-block"><div class="form-grid">
      <${Field} label="Grid" required error=${err("grid")}><select disabled=${!editable} value=${c.gridId} onChange=${(e) => { const n = { ...c, gridId: e.target.value }; setC(n); commit(n); }}>
        <option value="">Grid</option>${(grids.data?.items || []).map((g) => html`<option key=${g.id} value=${g.id}>${g.name}${g.code ? ` (${g.code})` : ""}</option>`)}</select></${Field}>
      ${num("x", geo ? "Longitude" : "Easting")}${num("y", geo ? "Latitude" : "Northing")}${num("z", "Elevation")}
    </div></div>
    ${ll ? html`<${MapBox} big points=${[{ latlon: ll, label: hole.holeNumber }]} />` : html`<div class="muted small"><${Icon} name="map" /> Enter a grid and coordinates to see the collar on the map.</div>`}
  </div>`;
}
