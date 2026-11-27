// SCR-02 Projects: tiles / list toggle, Show n, pager, search.
import { html, useState, useEffect, api, useLoad, toastError, Loading, ErrorBox, Icon, Pager, Search, PageHead, Empty, fmtDate, navigate, useSort, sortBy , AuthImage } from "../lib.js";

export function ProjectsPage({ user }) {
  const [view, setView] = useState(() => { try { return localStorage.getItem("corebase.pview") || "tiles"; } catch { return "tiles"; } });
  const [q, setQ] = useState(""); const [page, setPage] = useState(1); const [size, setSize] = useState(20);
  const [qd, setQd] = useState("");
  useEffect(() => { const t = setTimeout(() => { setQd(q); setPage(1); }, 250); return () => clearTimeout(t); }, [q]);
  const [sort, th] = useSort("name");
  const { data, error, loading, reload } = useLoad(() => api.get(`/projects?q=${encodeURIComponent(qd)}&page=${page}&size=${size}&sort=${sort.key}&dir=${sort.dir}`), [qd, page, size, sort.key, sort.dir]);
  const pin = (p, e) => { e?.stopPropagation?.(); (p.pinned ? api.del(`/projects/${p.id}/pin`) : api.post(`/projects/${p.id}/pin`)).then(reload, toastError); };
  const pinBtn = (p) => html`<button class=${"iconbtn" + (p.pinned ? " on" : "")} aria-label=${p.pinned ? "Unpin project" : "Pin project"} title=${p.pinned ? "Unpin" : "Pin"} onClick=${(e) => pin(p, e)}>📌</button>`;
  const setV = (v) => { setView(v); try { localStorage.setItem("corebase.pview", v); } catch { /* */ } };
  return html`<div class="page-body">
    <${PageHead} title="Projects" right=${html`<div class="row" style="margin-left:auto">
      <button class=${"iconbtn" + (view === "list" ? " on" : "")} title="View the projects in a list" aria-label="View the projects in a list" onClick=${() => setV("list")}><${Icon} name="list" /></button>
      <button class=${"iconbtn" + (view === "tiles" ? " on" : "")} title="View the projects as tiles" aria-label="View the projects as tiles" onClick=${() => setV("tiles")}><${Icon} name="grid" /></button></div>`} />
    <div class="toolbar"><${Pager} page=${page} size=${size} total=${data?.total || 0} onPage=${setPage} onSize=${(s) => { setSize(s); setPage(1); }} />
      <span class="spacer"></span><${Search} value=${q} onInput=${setQ} />
      ${user.isAdmin && html`<button class="btn primary" onClick=${() => navigate("/configuration/projects/new")}><${Icon} name="plus" />New</button>`}</div>
    ${loading && !data ? html`<${Loading} />` : error ? html`<${ErrorBox} error=${error} />` : !data.items.length ? html`<div class="card"><${Empty} title="No Projects Matched Your Search." text="There are no results for the search." /></div>`
      : view === "tiles" ? html`<div class="tiles">${data.items.map((p) => html`<div class="tile" key=${p.id} onClick=${() => navigate(`/projects/${p.id}/drillhole`)}>
          <div class="thumb">${p.hasThumbnail ? html`<${AuthImage} path=${`/projects/${p.id}/thumbnail`} version=${p.thumbnailVersion} alt="" />` : html`<img src="favicon.svg" alt="" />`}</div><div class="nm row">${p.name}<span class="spacer"></span>${pinBtn(p)}</div></div>`)}</div>`
      : html`<div class="card"><table class="grid"><thead><tr>${th("name", "Project")}${th("description", "Description")}${th("location", "Location")}${th("lastUpdated", "Last Updated")}</tr></thead>
          <tbody>${data.items.map((p) => html`<tr key=${p.id}><td>${pinBtn(p)}<a href=${`#/projects/${p.id}/drillhole`}>${p.name}</a></td><td>${p.description}</td><td>${p.location}</td><td>${fmtDate(p.lastUpdated)}</td></tr>`)}</tbody></table></div>`}
  </div>`;
}
