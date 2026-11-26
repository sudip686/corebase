// SCR-40/41/42 Events · Posts · Jobs.
import { html, useState, api, useLoad, Loading, ErrorBox, Icon, Pager, Search, PageHead, Empty, Menu, fmtDateTime, initials, fileUrl, JOBSTATUS } from "../lib.js";

function EventsTab() {
  const [page, setPage] = useState(1); const [size, setSize] = useState(20); const [q, setQ] = useState("");
  const { data, error, loading } = useLoad(() => api.get(`/events?page=${page}&size=${size}`), [page, size]);
  if (loading && !data) return html`<${Loading} />`;
  if (error) return html`<${ErrorBox} error=${error} />`;
  const items = data.items.filter((e) => !q || (e.description + " " + e.user).toLowerCase().includes(q.toLowerCase()));
  return html`<div class="toolbar"><${Pager} page=${page} size=${size} total=${data.total} onPage=${setPage} onSize=${(s) => { setSize(s); setPage(1); }} /><span class="spacer"></span><${Search} value=${q} onInput=${setQ} /></div>
    <div class="card">${!items.length ? html`<${Empty} title="No Events Matched Your Search." />` : html`<table class="grid"><thead><tr><th>Date</th><th>Updated</th><th>User</th><th>Description</th><th class="menu"></th></tr></thead>
      <tbody>${items.map((e) => html`<tr><td>${fmtDateTime(e.date)}</td><td>${fmtDateTime(e.updated)}</td>
        <td><span class="row"><span class="avatar">${initials(e.user)}</span>${e.user}</span></td>
        <td>${e.description}${e.holeId ? html` · <a href=${"#/holes/" + e.holeId}>${e.targetPath}</a>` : e.jobId ? html` · <a href="#/events?tab=jobs">View Jobs</a>` : ""}</td>
        <td class="menu"></td></tr>`)}</tbody></table>`}</div>`;
}

function JobsTab() {
  const [page, setPage] = useState(1); const [size, setSize] = useState(20); const [q, setQ] = useState("");
  const { data, error, loading, reload } = useLoad(() => api.get(`/jobs?page=${page}&size=${size}`), [page, size]);
  if (loading && !data) return html`<${Loading} />`;
  if (error) return html`<${ErrorBox} error=${error} />`;
  const items = data.items.filter((j) => !q || j.name.toLowerCase().includes(q.toLowerCase()));
  const tip = (j) => j.status === "succeeded" ? "Download available" : j.status === "expired" ? "Expired" : j.status === "failed" ? j.summary : JOBSTATUS[j.status];
  return html`<div class="toolbar"><${Pager} page=${page} size=${size} total=${data.total} onPage=${setPage} onSize=${(s) => { setSize(s); setPage(1); }} />
      <button class="iconbtn" title="Refresh" onClick=${reload}><${Icon} name="rows" /></button><span class="spacer"></span><${Search} value=${q} onInput=${setQ} /></div>
    <div class="card">${!items.length ? html`<${Empty} title="No Jobs Yet." text="Imports and exports appear here." />` : html`<table class="grid"><thead><tr><th>Job</th><th>Type</th><th>Progress</th><th>Status</th><th>Created On</th><th class="menu"></th></tr></thead>
      <tbody>${items.map((j) => html`<tr><td>${j.name}<div class="small muted">${j.summary}</div></td><td>${j.type === "import" ? "Import" : "Export"}</td>
        <td><span class="progress"><i style=${`width:${j.progress}%`} /></span></td>
        <td><span class=${"status " + j.status} title=${tip(j)}>${JOBSTATUS[j.status]}</span></td><td>${fmtDateTime(j.createdOn)}</td>
        <td class="menu"><${Menu} items=${[{ label: "Download", icon: "download", disabled: !j.outputFileId || j.status !== "succeeded", onClick: () => (location.href = fileUrl(j.outputFileId)) },
          { label: "Download log", icon: "file", disabled: !j.logFileId, onClick: () => (location.href = fileUrl(j.logFileId)) }]} /></td></tr>`)}</tbody></table>`}</div>`;
}

export function EventsPage({ tab }) {
  const tabs = [{ label: "Events", href: "/events?tab=events", active: tab === "events" }, { label: "Posts", href: "/events?tab=posts", active: tab === "posts" }, { label: "Jobs", href: "/events?tab=jobs", active: tab === "jobs" }];
  return html`<div class="page-body"><${PageHead} crumbs=${[{ label: "Events" }]} title="Events" tabs=${tabs} />
    ${tab === "jobs" ? html`<${JobsTab} />` : tab === "posts" ? html`<div class="card"><${Empty} icon="msg" title="No Posts Yet." text="Posts and replies are planned for milestone M2." /></div>` : html`<${EventsTab} />`}</div>`;
}
