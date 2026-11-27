// SCR-40/41/42 Events · Posts · Jobs.
import { PostsTab } from "./posts.js";
import { html, useState, useEffect, api, useLoad, Loading, ErrorBox, Icon, Pager, Search, PageHead, Empty, Menu, fmtDateTime, initials, downloadFile, downloadCsv, JOBSTATUS } from "../lib.js";

function useDebounced(v, ms = 250) {
  const [d, setD] = useState(v);
  useEffect(() => { const t = setTimeout(() => setD(v), ms); return () => clearTimeout(t); }, [v]);
  return d;
}

function EventsTab({ holeId = "" }) {
  const [page, setPage] = useState(1); const [size, setSize] = useState(20); const [q, setQ] = useState(""); const qd = useDebounced(q);
  const [flt, setFlt] = useState({ from: "", to: "" }); const [showF, setShowF] = useState(false); const [sel, setSel] = useState([]);
  useEffect(() => { setPage(1); }, [qd, flt]);
  useEffect(() => setSel([]), [qd, flt, page, size]);
  const { data, error, loading } = useLoad(() => api.get(`/events?page=${page}&size=${size}&holeId=${holeId}&q=${encodeURIComponent(qd)}&from=${flt.from}&to=${flt.to}&tz=${new Date().getTimezoneOffset()}`), [page, size, qd, flt, holeId]);
  if (loading && !data) return html`<${Loading} />`;
  if (error) return html`<${ErrorBox} error=${error} />`;
  const items = data.items;
  return html`<div class="contents"><div class="toolbar"><${Pager} page=${page} size=${size} total=${data.total} onPage=${setPage} onSize=${(s) => { setSize(s); setPage(1); }} /><span class="spacer"></span>
      ${sel.length > 0 && html`<span class="small">${sel.length} selected</span><button class="btn outline" onClick=${() => downloadCsv("events.csv", [["Date", "User", "Description", "Target"],
        ...items.filter((e) => sel.includes(e.id)).map((e) => [e.date, e.user, e.description, e.targetPath || ""])])}><${Icon} name="download" />Export Selected</button>`}
      <${Search} value=${q} onInput=${setQ} /><button class=${"btn outline" + (flt.from || flt.to ? " on" : "")} onClick=${() => setShowF(!showF)}><${Icon} name="filter" />Filter</button></div>
    ${showF && html`<div class="card filterbar"><label>From <input type="date" value=${flt.from} onInput=${(e) => setFlt({ ...flt, from: e.target.value })} /></label>
      <label>To <input type="date" value=${flt.to} onInput=${(e) => setFlt({ ...flt, to: e.target.value })} /></label>
      <button class="btn text" onClick=${() => setFlt({ from: "", to: "" })}>Clear All</button></div>`}
    <div class="card">${!items.length ? html`<${Empty} title="No Events Matched Your Search." text="There are no results for the search." />` : html`<table class="grid"><thead><tr>
      <th class="chk"><input type="checkbox" aria-label="Select all" checked=${sel.length === items.length} onChange=${(e) => setSel(e.target.checked ? items.map((x) => x.id) : [])} /></th>
      <th>Date</th><th>Updated</th><th>User</th><th>Description</th><th class="menu"></th></tr></thead>
      <tbody>${items.map((e) => html`<tr key=${e.id}><td class="chk"><input type="checkbox" aria-label="Select event" checked=${sel.includes(e.id)} onChange=${(ev) => setSel(ev.target.checked ? [...sel, e.id] : sel.filter((x) => x !== e.id))} /></td>
        <td>${fmtDateTime(e.date)}</td><td>${fmtDateTime(e.updated)}</td>
        <td><span class="row"><span class="avatar">${initials(e.user)}</span>${e.user}</span></td>
        <td>${e.description}${e.holeId ? html` · <a href=${"#/holes/" + e.holeId}>${e.targetPath}</a>` : e.jobId ? html` · <a href="#/events?tab=jobs">View Jobs</a>` : ""}</td>
        <td class="menu">${e.holeId && html`<${Menu} items=${[{ label: "Open drill hole", onClick: () => (location.hash = "#/holes/" + e.holeId) }]} />`}</td></tr>`)}</tbody></table>`}</div></div>`;
}

const JOB_ICON = { succeeded: "check", failed: "alert", expired: "x", running: "rows", queued: "rows" };

function JobsTab() {
  const [page, setPage] = useState(1); const [size, setSize] = useState(20); const [q, setQ] = useState(""); const qd = useDebounced(q);
  useEffect(() => { setPage(1); }, [qd]);
  const { data, error, loading, reload } = useLoad(() => api.get(`/jobs?page=${page}&size=${size}&q=${encodeURIComponent(qd)}`), [page, size, qd]);
  if (loading && !data) return html`<${Loading} />`;
  if (error) return html`<${ErrorBox} error=${error} />`;
  const items = data.items;
  const tip = (j) => j.status === "succeeded" ? "Download available" : j.status === "expired" ? "Expired" : j.status === "failed" ? `The job failed. ${j.summary}` : JOBSTATUS[j.status];
  return html`<div class="contents"><div class="toolbar"><${Pager} page=${page} size=${size} total=${data.total} onPage=${setPage} onSize=${(s) => { setSize(s); setPage(1); }} />
      <button class="iconbtn" title="Refresh" aria-label="Refresh" onClick=${reload}><${Icon} name="rows" /></button><span class="spacer"></span><${Search} value=${q} onInput=${setQ} /></div>
    <div class="card">${!items.length ? html`<${Empty} title=${qd ? "No Jobs Matched Your Search." : "No Jobs Yet."} text=${qd ? "There are no results for the search." : "Imports and exports appear here."} />` : html`<table class="grid"><thead><tr><th>Job</th><th>Type</th><th>Project</th><th>Progress</th><th>Status</th><th>Created On</th><th class="menu"></th></tr></thead>
      <tbody>${items.map((j) => html`<tr key=${j.id}><td>${j.name}<div class="small muted">${j.summary}</div></td><td>${{ import: "Import", export: "Export", report: "Report" }[j.type] || j.type}</td>
        <td>${j.projectName || html`<span class="muted">—</span>`}</td>
        <td><span class="progress"><i style=${`width:${j.progress}%`} /></span></td>
        <td><span class=${"status " + j.status} title=${tip(j)}><${Icon} name=${JOB_ICON[j.status] || "rows"} size="14" /> ${JOBSTATUS[j.status]}</span></td><td>${fmtDateTime(j.createdOn)}</td>
        <td class="menu"><${Menu} items=${[{ label: "Download", icon: "download", disabled: !j.outputFileId || j.status !== "succeeded", onClick: () => downloadFile(j.outputFileId) },
          { label: "Download log", icon: "file", disabled: !j.logFileId, onClick: () => downloadFile(j.logFileId) }]} /></td></tr>`)}</tbody></table>`}</div></div>`;
}

export function EventsPage({ tab, holeId = "" }) {
  const tabs = [{ label: "Events", href: "/events?tab=events", active: tab === "events" }, { label: "Posts", href: "/events?tab=posts", active: tab === "posts" }, { label: "Jobs", href: "/events?tab=jobs", active: tab === "jobs" }];
  return html`<div class="page-body"><${PageHead} crumbs=${[{ label: "Events" }]} title="Events" tabs=${tabs} />
    ${tab === "jobs" ? html`<${JobsTab} />` : tab === "posts" ? html`<${PostsTab} holeId=${holeId} />` : html`<${EventsTab} holeId=${holeId} />`}</div>`;
}
