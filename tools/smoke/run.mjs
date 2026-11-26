// Headless smoke test of the web app against a running CoreBase server.
// Renders every route with real API data through a Preact/htm stand-in, opens the main dialogs,
// and fails on render errors, failed API calls, missing text or unhandled rejections.
// Usage: node tools/smoke/run.mjs http://127.0.0.1:8077 admin@example.com Password1!
import fs from "fs";
import os from "os";
import path from "path";
import { fileURLToPath, pathToFileURL } from "url";

const [BASE, EMAIL, PASSWORD] = process.argv.slice(2);
const here = path.dirname(fileURLToPath(import.meta.url));
const webJs = path.resolve(here, "../../web/js");
const mini = pathToFileURL(path.join(here, "minipreact.mjs")).href;

// ---------------------------------------------------------------- copy the app, swap the CDN import
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "cb-smoke-"));
fs.cpSync(webJs, tmp, { recursive: true });
const libPath = path.join(tmp, "lib.js");
fs.writeFileSync(libPath, fs.readFileSync(libPath, "utf8").replace(/"https:\/\/cdn\.jsdelivr\.net\/npm\/htm@[^"]+"/, JSON.stringify(mini)));
const M = await import(mini);

// ---------------------------------------------------------------- browser globals
const problems = [];
const listeners = {};
const store = new Map();
let inflight = 0;
const apiErrors = [];
globalThis.window = globalThis;
globalThis.localStorage = { getItem: (k) => store.get(k) ?? null, setItem: (k, v) => store.set(k, String(v)), removeItem: (k) => store.delete(k) };
globalThis.addEventListener = (t, f) => (listeners[t] ||= new Set()).add(f);
globalThis.removeEventListener = (t, f) => listeners[t]?.delete(f);
globalThis.document = { getElementById: () => M.fakeElement(), createElement: () => M.fakeElement(), addEventListener: globalThis.addEventListener, removeEventListener: globalThis.removeEventListener };
globalThis.location = { hash: "#/home", href: "", reload() {} };
globalThis.open = () => null;
globalThis.XMLSerializer = class { serializeToString() { return "<svg/>"; } };
globalThis.URL.createObjectURL = () => "blob:x";
const gridApi = new Proxy({}, { get: (_, k) => (k === "getSelectedRows" ? () => [] : k === "getFocusedCell" ? () => null : () => {}) });
globalThis.agGrid = { createGrid: (el, opts) => { if (!opts.columnDefs) problems.push("grid without columnDefs"); return gridApi; } };
const chain = new Proxy(function () {}, { get: (_, k) => (k === "then" ? undefined : chain), apply: () => chain });
globalThis.L = chain;
globalThis.proj4 = () => [36.8, -3.5];
const realFetch = globalThis.fetch;
globalThis.fetch = async (url, opts = {}) => {
  inflight++;
  try {
    const r = await realFetch(url.startsWith("/") ? BASE + url : url, opts);
    if (r.status >= 400 && !opts.__expectError) apiErrors.push(`${opts.method || "GET"} ${url} → ${r.status} ${await r.clone().text().then((t) => t.slice(0, 160))}`);
    return r;
  } finally { inflight--; }
};
process.on("unhandledRejection", (e) => problems.push("unhandled rejection: " + (e?.stack || e)));
const origError = console.error; console.error = (...a) => problems.push("console.error: " + a.join(" "));

const idle = async () => { for (let k = 0; k < 400; k++) { await new Promise((r) => setTimeout(r, 5)); if (!inflight && k > 3) return; } };

// ---------------------------------------------------------------- API helpers for fixtures
let token = null;
async function call(method, url, body, form) {
  const headers = token ? { Authorization: `Bearer ${token}` } : {};
  let payload;
  if (form) { payload = new FormData(); for (const [k, v] of Object.entries(form)) payload.append(k, v instanceof Blob ? v : String(v), v instanceof Blob ? v.name : undefined); }
  else if (body !== undefined) { headers["Content-Type"] = "application/json"; payload = JSON.stringify(body); }
  const r = await realFetch(BASE + "/api" + url, { method, headers, body: payload });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(`${method} ${url}: ${r.status} ${JSON.stringify(j).slice(0, 200)}`);
  return j;
}
const RUN = Date.now().toString(36).slice(-4).toUpperCase();
const file = (name, text) => Object.assign(new Blob([text], { type: "text/csv" }), { name });

token = (await call("POST", "/auth/login", { email: EMAIL, password: PASSWORD })).token;
store.set("corebase.token", token);
const proj = (await call("GET", "/projects")).items.find((p) => p.name === "Demo Project");
const full = await call("GET", `/projects/${proj.id}`);
const aid = full.activities[0].id;
const hole = await call("POST", `/projects/${proj.id}/holes`, { activityId: aid });
const hd = await call("GET", `/holes/${hole.id}`);
const vals = {};
for (const f of hd.bundle.header.fields) if (f.required) vals[f.id] = { text: "North", numeric: "45", date: "2026-01-05", list: (hd.bundle.lists[f.list_id] || [{}])[0].value }[f.type];
await call("PATCH", `/holes/${hole.id}/header`, { values: vals });
await call("POST", `/holes/${hole.id}/status`, { status: "in_progress" });
const [lith, samples, survey] = hd.bundle.tables;
const lc = Object.fromEntries(lith.columns.map((c) => [c.name, c.id]));
await call("POST", `/holes/${hole.id}/tables/${lith.id}/rows/batch`, { upserts: [{ from: "0", to: "5", values: { [lc.Lithology]: "BAS" } }, { from: "5", to: "12", values: { [lc.Lithology]: "GRN" } }, { from: "10", to: "15" }] });
const sc = Object.fromEntries(samples.columns.map((c) => [c.name, c.id]));
await call("POST", `/holes/${hole.id}/tables/${samples.id}/rows/batch`, { upserts: [["0", "1", `SM1${RUN}`, "ORIG", ""], ["1", "2", `SM2${RUN}`, "STD", "OREAS-500"], ["2", "3", `SM3${RUN}`, "FDUP", ""]].map(([f, t, id, ty, crm]) =>
  ({ from: f, to: t, values: { [sc["Sample Number"]]: id, [sc["Sample Type"]]: ty, [sc["CRM Code"]]: crm, [sc["Parent Sample"]]: ty === "FDUP" ? `SM1${RUN}` : "" } })) });
const svc = Object.fromEntries(survey.columns.map((c) => [c.name, c.id]));
await call("POST", `/holes/${hole.id}/tables/${survey.id}/rows/batch`, { upserts: [{ from: "0", values: { [svc.Dip]: "-60", [svc.Azimuth]: "90" } }] });
const grid = (await call("GET", "/grids")).items.find((g) => g.geographic);
await call("PUT", `/holes/${hole.id}/coordinates`, { gridId: grid.id, x: "36.8", y: "-3.5", z: "1400" });
await call("PUT", `/holes/${hole.id}/striplog`, { columns: [{ tableId: lith.id, columnId: lc.Lithology, mode: "colours" }] });
await call("POST", "/posts", { body: "Smoke test post", holeId: hole.id });
const tpl = await call("POST", "/export-templates", { projectId: proj.id, name: "Smoke template", files: [{ name: "collar", source: "header" }] });
const cfg = await call("GET", "/sampling/config");
const dh = cfg.workflows[0].header.fields;
const hv = Object.fromEntries(dh.filter((f) => f.required).map((f) => [f.id, f.type === "list" ? "RUSH" : "Smoke contact"]));
const disp = await call("POST", `/projects/${proj.id}/dispatches`, { workflowId: cfg.workflows[0].id, laboratory: "Demo Lab", holeIds: [hole.id], headerValues: hv });
await call("POST", `/dispatches/${disp.id}/dispatch`);
await call("POST", `/dispatches/${disp.id}/certificates`, undefined, { file: file("cert.csv", `SAMPLE,Au_ppm,Cu_ppm\nSM1${RUN},0.5,100\nSM2${RUN},1.01,498\nSM3${RUN},0.52,104\n`) });
await call("POST", `/dispatches/${disp.id}/release`);
await call("POST", `/projects/${proj.id}/exports`, { holeIds: [hole.id] });
const lists = (await call("GET", "/config/lists")).items; const tables = (await call("GET", "/config/tables")).items;
const headers = (await call("GET", "/config/headers")).items; const acts = (await call("GET", "/config/activities")).items;
const users = (await call("GET", "/users")).items;
const report = await call("POST", "/reports", { name: "Smoke report", projectId: proj.id, activityId: aid, source: lith.id, groupBy: lc.Lithology, aggregates: [{ key: "thickness", fn: "sum" }] });

// ---------------------------------------------------------------- render the app
await import(pathToFileURL(path.join(tmp, "app.js")).href);
const go = async (route) => { location.hash = "#" + route; listeners.hashchange?.forEach((f) => f()); await idle(); return M.settle(idle); };
const failures = [];
const textOf = (h) => h.replace(/<[^>]*>/g, " ").replace(/&amp;/g, "&").replace(/\s+/g, " ");
async function check(route, expect = [], actions = []) {
  const before = problems.length + apiErrors.length;
  let out = "";
  try {
    out = await go(route);
    for (const a of actions) {
      const target = M.clickables.find((c) => !c.disabled && (c.label === a || c.aria === a));
      if (!target) { failures.push(`${route}: no clickable "${a}" (have: ${[...new Set(M.clickables.map((c) => c.label || c.aria))].filter(Boolean).slice(0, 40).join(" | ")})`); break; }
      target.props.onClick?.({ preventDefault() {}, stopPropagation() {}, target: { value: "", checked: true, files: [] }, currentTarget: {} });
      await idle(); out = await M.settle(idle);
    }
  } catch (e) { failures.push(`${route}: render error: ${e.stack?.split("\n").slice(0, 4).join(" ⟵ ")}`); return; }
  const text = textOf(out);
  for (const t of expect) if (!text.includes(t)) failures.push(`${route}${actions.length ? " [" + actions.join(" → ") + "]" : ""}: missing text "${t}"`);
  const fresh = [...problems, ...apiErrors].slice(before);
  if (fresh.length) failures.push(`${route}: ${fresh.join(" ; ")}`);
  problems.length = 0; apiErrors.length = 0;
  process.stdout.write(".");
}

await check("/home", ["Recent Projects", "Recent Events", "Recent Posts", "Smoke test post", "Created drill hole"]);
await check("/home", ["Visible By: Everyone", "Link to Object", "Post"], ["New"]);
await check("/projects", ["Projects", "Demo Project"]);
await check(`/projects/${proj.id}/drillhole`, ["Drill Holes", hole.holeNumber, "In Progress", "Sample Dispatch"]);
await check(`/projects/${proj.id}/drillhole`, ["Create Drill Hole", "Activity"], ["New"]);
await check(`/projects/${proj.id}/drillhole`, ["Drag & Drop CSV file(s) here"], ["Import"]);
await check(`/projects/${proj.id}/drillhole`, ["Activities", "Clear All"], ["Filter"]);
await check(`/projects/${proj.id}/drillhole?tab=dispatch`, [disp.number, "Demo Lab"]);
await check(`/holes/${hole.id}`, [hole.holeNumber, "Header", "Prospect_Name", "Map View", "In Progress", "Tables"]);
await check(`/holes/${hole.id}`, ["Change State", "is set to ACTIVE", "New State"], ["More actions", "Change State"]);
await check(`/holes/${hole.id}`, ["Select the tables you'd like to include", "Clone files"], ["More actions", "Clone"]);
await check(`/holes/${hole.id}`, ["Export Options", "Export Template"], ["More actions", "Export"]);
await check(`/holes/${hole.id}`, ["Edit Name", "Hole Number"], ["More actions", "Edit Name"]);
await check(`/holes/${hole.id}?sheet=coordinates`, ["Grid", "Longitude", "Latitude", "Elevation"]);
await check(`/holes/${hole.id}?sheet=${lith.id}`, ["TABLE PROPERTIES", "Row Count", "Allow Gaps", "error"]);
await check(`/holes/${hole.id}?sheet=${lith.id}`, ["Create Rows", "Start Depth", "End Depth", "Interval"], ["Create Rows"]);
await check(`/holes/${hole.id}?sheet=${lith.id}`, ["Jump to Depth", "Depth"], ["Jump to Depth"]);
await check(`/holes/${hole.id}?sheet=${lith.id}`, ["Copy Rows", "Table"], ["Copy Rows"]);
await check(`/holes/${hole.id}?sheet=${survey.id}`, ["Downhole Survey"]);
await check(`/holes/${hole.id}?sheet=assays`, [`SM1${RUN}`, "Au (ppm)"]);
await check(`/holes/${hole.id}/striplog`, ["Striplog", "LEGEND", "Lithology"]);
await check(`/holes/${hole.id}/striplog`, ["Customize striplog columns", "Show colours"], ["Edit Striplog"]);
await check("/events", ["Events", "Description", "Created drill hole"]);
await check("/events?tab=posts", ["Smoke test post", "New Post"]);
await check("/events?tab=jobs", ["Drill hole export", "Succeeded"]);
await check("/data/export-templates", ["Export Templates", "Smoke template"]);
await check("/data/export-templates", ["New Export Template", "Project"], ["New"]);
await check(`/data/export-templates/${tpl.id}`, ["Name Your Export Template", "Configure Your Export Template", "Make shared template", "CSV quoting", "Select Tables"]);
await check("/reporting", ["QAQC Charts", "Z-Score", "Blank Control"]);
await check("/reporting?tab=custom", ["Custom Reports", "Smoke report"]);
await check(`/reporting/reports/${report.id}`, ["Group by", "Aggregates", "Preview", "BAS", "sum(Thickness)"]);
await check("/reporting/reports/new", ["Filter (formula, optional)", "Columns"]);
for (const c of ["z-score", "standard-control", "duplicate-scatterplot", "blank-control"]) await check(`/reporting/qaqc/${c}`, ["point(s)"]);
await check("/account", ["Change Password", "API Tokens", "Create Token"]);
await check("/configuration/groups", ["New Activity Group"], ["New"]);
await check("/configuration", ["Site Settings", "Logging", "Sampling", "Activities and Projects", "Account"]);
for (const k of ["lists", "tables", "fields", "headers", "activities", "groups", "projects", "grids", "users", "categories"]) await check(`/configuration/${k}`, ["New"].filter(() => k !== "fields"));
await check("/configuration/users", ["New User", "Temporary password"], ["New"]);
await check("/configuration/grids", ["New Grid", "proj4"], ["New"]);
await check(`/configuration/lists/${lists[0].id}`, ["Name Your List", "Configure Your List", "Add New Value"]);
await check("/configuration/lists/new", ["Name Your List"]);
await check(`/configuration/tables/${tables[0].id}`, ["Configure Your Table", "Allow Gaps", "Columns", "Assign Groups"]);
await check(`/configuration/headers/${headers[0].id}`, ["Configure Your Header", "Fields"]);
await check(`/configuration/activities/${acts[0].id}`, ["Logging & Sampling", "Tables (in order)"]);
await check(`/configuration/projects/${proj.id}`, ["Assign Activities", "Activities", "Users"]);
await check(`/configuration/users/${users[0].id}`, ["Administrator", "Set Password"]);
for (const t of ["analytes", "services", "crms", "workflows"]) await check(`/configuration/sampling?tab=${t}`, ["Sampling", "New"]);
await check("/configuration/sampling?tab=crms", ["Certified Results"], ["New"]);
for (const t of ["samples", "results", "certificates"]) await check(`/dispatches/${disp.id}?tab=${t}`, [disp.number, "Demo Dispatch Header", "Client Contact"]);
await check(`/projects/${proj.id}/drillhole?tab=dispatch`, ["There are no samples to dispatch"]);
await check("/configuration/validations", ["Validations and Workflows", "Validations"]);
await check("/configuration/validations/new", ["Formula (true when the data is valid)", "Inputs", "Functions", "Severity"]);
await check(`/projects/${proj.id}/drillhole`, ["Assign", "Only the assignee"], ["More actions", "Assign"]);
await check(`/projects/${proj.id}/drillhole`, ["Add New Filter", "Has coordinates", "Prospect_Name"], ["Filter", "+ Add New"]);
await check("/home", ["Release", "Build"], ["What's New"]);
await check("/home", ["All Events"], ["Notifications"]);
await check(`/configuration/lists/${lists[0].id}`, ["Import CSV", "Export"]);
await check("/nope", ["Page not found"]);
await check(`/projects/${proj.id}/drillhole`, ["Delete Drill Hole", "to confirm"], ["More actions", "Delete"]);
await check(`/projects/${proj.id}/drillhole`, ["Export Options", "Date Format"], ["More actions", "Export"]);
await check("/home", ["Leave Feedback", "What should we improve?"], ["Leave Feedback"]);

console.log(`\n${failures.length ? failures.length + " failure(s)" : "all routes OK"}`);
failures.forEach((f) => console.log(" ✗ " + f));
console.error = origError;
fs.rmSync(tmp, { recursive: true, force: true });
process.exit(failures.length ? 1 : 0);
