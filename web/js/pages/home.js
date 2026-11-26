// SCR-01 Home: Recent Projects, Recent Events timeline, Recent Posts.
import { html, useState, api, useLoad, Loading, ErrorBox, Icon, fmtDate, fmtTime, navigate, toast } from "../lib.js";

export function EventTimeline({ events }) {
  if (!events.length) return html`<div class="muted small" style="padding:12px">No events yet.</div>`;
  return html`<div class="timeline">${events.map((e) => html`<div class="tl-item">
    <div class="tl-when"><div>${fmtDate(e.date)}</div><div>${fmtTime(e.date)}</div></div>
    <div class="tl-line"></div>
    <div class="tl-card"><div class="msg">${e.description}</div>
      <div class="row small muted"><span>${e.user}</span>
        ${e.jobId ? html`<span>|</span><a href="#/events?tab=jobs"><${Icon} name="file" size="12" /> View Jobs</a>`
          : e.holeId ? html`<span>|</span><a href=${"#/holes/" + e.holeId}>${e.targetPath}</a>`
          : e.targetPath ? html`<span>|</span><span>${e.targetPath}</span>` : ""}
        <span class="spacer"></span><a onClick=${() => toast("Replies are part of Posts (planned M2).")}>Reply</a></div></div>
  </div>`)}</div>`;
}

export function HomePage() {
  const { data, error, loading } = useLoad(() => api.get("/home"), []);
  const [post, setPost] = useState("");
  if (loading) return html`<${Loading} />`;
  if (error) return html`<div class="page-body"><${ErrorBox} error=${error} /></div>`;
  return html`<div class="page-body"><div class="home">
    <div style="display:flex;flex-direction:column;gap:16px">
      <div class="card"><div class="card-title">Recent Projects<a href="#/projects">All Projects</a></div>
        <div class="card-body"><div class="tiles">${data.recentProjects.length ? data.recentProjects.map((p) => html`
          <div class="tile" onClick=${() => navigate(`/projects/${p.id}/drillhole`)}><div class="thumb"><img src="favicon.svg" alt="" /></div><div class="nm">${p.name}</div></div>`)
          : html`<div class="muted">No projects yet.</div>`}</div></div></div>
      <div class="card"><div class="card-title">Recent Events<a href="#/events">All Events</a></div>
        <div class="card-body"><${EventTimeline} events=${data.recentEvents} />
          <div class="small muted" style="text-align:center;margin-top:8px">See <a href="#/events">All Events</a> for more events</div></div></div>
    </div>
    <div class="card"><div class="card-title">Recent Posts<a href="#/events?tab=posts">All Posts</a></div>
      <div class="card-body" style="display:flex;flex-direction:column;gap:8px">
        <textarea rows="3" placeholder="Post a Comment" value=${post} onInput=${(e) => setPost(e.target.value)} />
        <button class="btn primary full" disabled=${!post.trim()} onClick=${() => { setPost(""); toast("Posts are coming in M2 — your comment was not saved."); }}><${Icon} name="plus" />New</button>
        <div class="small muted" style="text-align:center">See <a href="#/events?tab=posts">All Posts</a> for more posts</div></div></div>
  </div></div>`;
}
