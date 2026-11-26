// SCR-02 Projects: tiles / list toggle, Show n, pager, search.
import { html, useState, useEffect, api, useLoad, Loading, ErrorBox, Icon, Pager, Search, PageHead, Empty, fmtDate, navigate, useSort, sortBy } from "../lib.js";

export function ProjectsPage({ user }) {
  const [view, setView] = useState(() => { try { return localStorage.getItem("corebase.pview") || "tiles"; } catch { return "tiles"; } });
  const [q, setQ] = useState(""); const [page, setPage] = useState(1); const [size, setSize] = useState(20);
  const [qd, setQd] = useState("");
  useEffect(() => { const t = setTimeout(() => { setQd(q); setPage(1); }, 250); return () => clearTimeout(t); }, [q]);
  const { data, error, loading } = useLoad(() => api.get(`/projects?q=${encodeURIComponent(qd)}&page=${page}&size=${size}`), [qd, page, size]);
  const [sort, th] = useSort("name");
  const setV = (v) => { setView(v); try { localStorage.setItem("corebase.pview", v); } catch { /* */ } };
  return html`<div class="page-body">
    <${PageHead} title="Projects" right=${html`<div class="row" style="margin-left:auto">
      <button class=${"iconbtn" + (view === "list" ? " on" : "")} title="View the projects in a list" aria-label="View the projects in a list" onClick=${() => setV("list")}><${Icon} name="list" /></button>
      <button class=${"iconbtn" + (view === "tiles" ? " on" : "")} title="View the projects as tiles" aria-label="View the projects as tiles" onClick=${() => setV("tiles")}><${Icon} name="grid" /></button></div>`} />
    <div class="toolbar"><${Pager} page=${page} size=${size} total=${data?.total || 0} onPage=${setPage} onSize=${(s) => { setSize(s); setPage(1); }} />
      <span class="spacer"></span><${Search} value=${q} onInput=${setQ} />
      ${user.isAdmin && html`<button class="btn primary" onClick=${() => navigate("/configuration/projects/new")}><${Icon} name="plus" />New</button>`}</div>
    ${loading && !data ? html`<${Loading} />` : error ? html`<${ErrorBox} error=${error} />` : !data.items.length ? html`<div class="card"><${Empty} title="No Projects Matched Your Search." text="There are no results for the search." /></div>`
      : view === "tiles" ? html`<div class="tiles">${data.items.map((p) => html`<div class="tile" onClick=${() => navigate(`/projects/${p.id}/drillhole`)}>
          <div class="thumb"><img src="favicon.svg" alt="" /></div><div class="nm">${p.name}</div></div>`)}</div>`
      : html`<div class="card"><table class="grid"><thead><tr>${th("name", "Project")}${th("description", "Description")}${th("location", "Location")}${th("lastUpdated", "Last Updated")}</tr></thead>
          <tbody>${sortBy(data.items, sort.key, sort.dir).map((p) => html`<tr><td><a href=${`#/projects/${p.id}/drillhole`}>${p.name}</a></td><td>${p.description}</td><td>${p.location}</td><td>${fmtDate(p.lastUpdated)}</td></tr>`)}</tbody></table></div>`}
  </div>`;
}
