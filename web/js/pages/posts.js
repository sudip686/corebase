// Posts: composer (Visible By, Link to Object), list with replies. Used on Home and Events → Posts.
import { html, useState, useEffect, api, useLoad, Icon, Modal, Field, Pager, Search, Empty, ErrorBox, Loading, fmtDateTime, initials, toast, toastError } from "../lib.js";

function LinkObject({ onClose, onLink }) {
  const projects = useLoad(() => api.get("/projects?size=100"), []);
  const [pid, setPid] = useState(""); const [hid, setHid] = useState("");
  const holes = useLoad(() => (pid ? api.get(`/projects/${pid}/holes?size=100&states=active,locked,archived`) : Promise.resolve({ items: [] })), [pid]);
  const p = projects.data?.items.find((x) => x.id === pid); const h = holes.data?.items.find((x) => x.id === hid);
  return html`<${Modal} title="Link to Object" icon="folder" onClose=${onClose} footer=${html`<button class="btn text" onClick=${onClose}>Cancel</button>
    <button class="btn primary" disabled=${!pid} onClick=${() => { onLink(h ? { holeId: hid, label: `${p.name} / ${h.activityName} / ${h.holeNumber}` } : { projectId: pid, label: p.name }); onClose(); }}>Link</button>`}>
    <${Field} label="Project"><select value=${pid} onChange=${(e) => { setPid(e.target.value); setHid(""); }}><option value="">Select…</option>${(projects.data?.items || []).map((x) => html`<option key=${x.id} value=${x.id}>${x.name}</option>`)}</select></${Field}>
    <${Field} label="Object Type"><select disabled><option>Drill hole</option></select></${Field}>
    <${Field} label="Drill hole"><select value=${hid} disabled=${!pid} onChange=${(e) => setHid(e.target.value)}><option value="">(whole project)</option>${(holes.data?.items || []).map((x) => html`<option key=${x.id} value=${x.id}>${x.holeNumber} — ${x.activityName}</option>`)}</select></${Field}>
    <div class="small muted">* Users with no access to this linked object will be removed from the 'Visible By' list</div>
  </${Modal}>`;
}

export function PostComposer({ onPosted, startOpen = false, parentId, compact }) {
  const [open, setOpen] = useState(startOpen); const [body, setBody] = useState(""); const [vis, setVis] = useState("everyone");
  const [link, setLink] = useState(null); const [linking, setLinking] = useState(false); const [busy, setBusy] = useState(false);
  const [viewers, setViewers] = useState([]); const [pick, setPick] = useState("");
  const aud = useLoad(() => (vis === "users" ? api.get(`/posts/audience?projectId=${link?.projectId || ""}&holeId=${link?.holeId || ""}`) : Promise.resolve({ items: [] })), [vis, link?.projectId, link?.holeId]);
  // OBS-072 note: users without access to the linked object drop out of "Visible By"
  useEffect(() => { if (aud.data) setViewers((v) => v.filter((id) => aud.data.items.some((u) => u.id === id))); }, [aud.data]);
  const reset = () => { setBody(""); setLink(null); setVis("everyone"); setViewers([]); setOpen(startOpen); };
  const post = async () => {
    setBusy(true);
    try { const p = await api.post("/posts", { body, visibility: vis, viewerIds: vis === "users" ? viewers : undefined, parentId, holeId: link?.holeId, projectId: link?.projectId }); reset(); onPosted?.(p); }
    catch (e) { toastError(e); } finally { setBusy(false); }
  };
  if (!open) return html`<button class="btn primary full" onClick=${() => setOpen(true)}><${Icon} name="plus" />New</button>`;
  return html`<div style="display:flex;flex-direction:column;gap:6px">
    <textarea rows=${compact ? 2 : 3} placeholder=${parentId ? "Reply" : "Post a Comment"} aria-label=${parentId ? "Reply" : "Post a Comment"} value=${body} onInput=${(e) => setBody(e.target.value)} autofocus />
    ${!parentId && html`<div class="row small">
      <select aria-label="Visible By" value=${vis} onChange=${(e) => setVis(e.target.value)}><option value="everyone">Visible By: Everyone</option><option value="admins">Visible By: Administrators</option><option value="users">Visible By: Specific users</option></select>
      ${link ? html`<span class="muted">${link.label}</span><button class="iconbtn" aria-label="Remove link" onClick=${() => setLink(null)}><${Icon} name="x" size="12" /></button>`
        : html`<a onClick=${() => setLinking(true)}>Link to Object</a>`}</div>`}
    ${!parentId && vis === "users" && html`<div class="chips small">${viewers.map((id) => { const u = aud.data?.items.find((x) => x.id === id); return u && html`<span class="chip" key=${id}>${u.name}
        <button class="iconbtn" aria-label=${"Remove " + u.name} onClick=${() => setViewers(viewers.filter((x) => x !== id))}><${Icon} name="x" size="12" /></button></span>`; })}
      <select aria-label="Add a user who can see this post" value=${pick} onChange=${(e) => { if (e.target.value) setViewers([...viewers, e.target.value]); setPick(""); }}>
        <option value="">+ Add user…</option>${(aud.data?.items || []).filter((u) => !viewers.includes(u.id)).map((u) => html`<option key=${u.id} value=${u.id}>${u.name}</option>`)}</select></div>`}
    <div class="row"><span class="spacer"></span><button class="btn text" onClick=${reset}>Cancel</button><button class="btn primary" disabled=${!body.trim() || busy || (!parentId && vis === "users" && !viewers.length)} onClick=${post}>Post</button></div>
    ${linking && html`<${LinkObject} onClose=${() => setLinking(false)} onLink=${setLink} />`}
  </div>`;
}

function PostCard({ p, onChange }) {
  const [replying, setReplying] = useState(false); const [editing, setEditing] = useState(null); const [text, setText] = useState("");
  const saveEdit = (id) => api.put(`/posts/${id}`, { body: text }).then(() => { setEditing(null); onChange(); }, toastError);
  const del = (id) => api.del(`/posts/${id}`).then(() => { toast("Post deleted"); onChange(); }, toastError);
  const one = (x, reply) => html`<div class="tl-card" style=${reply ? "margin-left:28px" : ""}>
    <div class="row"><span class="avatar">${initials(x.author)}</span><b>${x.author}</b><span class="small muted">${fmtDateTime(x.createdOn)}</span>
      ${x.visibility === "admins" && html`<span class="badge admin">ADMINS</span>`}${x.visibility === "users" && html`<span class="badge" title=${"Visible to " + (x.viewers || []).map((v) => v.name).join(", ")}>${(x.viewers || []).length} USER${(x.viewers || []).length === 1 ? "" : "S"}</span>`}<span class="spacer"></span>
      ${x.canEdit && editing !== x.id && html`<button class="iconbtn" aria-label="Edit post" title="Edit" onClick=${() => { setEditing(x.id); setText(x.body); }}><${Icon} name="edit" size="14" /></button>`}
      ${x.canDelete && html`<button class="iconbtn" aria-label="Delete post" title="Delete (administrator)" onClick=${() => del(x.id)}><${Icon} name="trash" size="14" /></button>`}</div>
    ${editing === x.id ? html`<div style="display:flex;flex-direction:column;gap:6px;margin:6px 0"><textarea rows="2" aria-label="Edit post" value=${text} onInput=${(e) => setText(e.target.value)} />
        <div class="row"><span class="spacer"></span><button class="btn text" onClick=${() => setEditing(null)}>Cancel</button><button class="btn primary" disabled=${!text.trim()} onClick=${() => saveEdit(x.id)}>Save</button></div></div>`
      : html`<div style="white-space:pre-wrap;margin:6px 0">${x.body}${x.edited && html` <span class="small muted">(edited)</span>`}</div>`}
    ${x.link && html`<div class="small">${x.link.type === "hole" ? html`<a href=${"#/holes/" + x.link.id}>${x.link.label}</a>` : html`<a href=${`#/projects/${x.link.id}/drillhole`}>${x.link.label}</a>`}</div>`}
    ${!reply && html`<div class="small" style="text-align:right"><a onClick=${() => setReplying(!replying)}>Reply</a></div>`}</div>`;
  return html`<div>${one(p)}${(p.replies || []).map((r) => one(r, true))}
    ${replying && html`<div style="margin-left:28px"><${PostComposer} startOpen compact parentId=${p.id} onPosted=${() => { setReplying(false); onChange(); }} /></div>`}</div>`;
}

export function PostList({ items, onChange }) {
  if (!items.length) return html`<div class="muted small" style="padding:8px">No posts yet.</div>`;
  return html`<div style="display:flex;flex-direction:column;gap:4px">${items.map((p) => html`<${PostCard} key=${p.id} p=${p} onChange=${onChange} />`)}</div>`;
}

export function PostsTab({ holeId = "" }) {
  const [page, setPage] = useState(1); const [size, setSize] = useState(20); const [q, setQ] = useState("");
  const ld = useLoad(() => api.get(`/posts?page=${page}&size=${size}&holeId=${holeId}&q=${encodeURIComponent(q)}`), [page, size, q, holeId]);
  return html`<div class="contents"><div class="toolbar"><${Pager} page=${page} size=${size} total=${ld.data?.total || 0} onPage=${setPage} onSize=${(s) => { setSize(s); setPage(1); }} /><span class="spacer"></span><${Search} value=${q} onInput=${setQ} /></div>
    <div class="home"><div class="card"><div class="card-body">${ld.error ? html`<${ErrorBox} error=${ld.error} />` : !ld.data ? html`<${Loading} />`
      : ld.data.items.length ? html`<${PostList} items=${ld.data.items} onChange=${ld.reload} />` : html`<${Empty} icon="msg" title="No Posts Matched Your Search." />`}</div></div>
      <div class="card"><div class="card-title">New Post</div><div class="card-body"><${PostComposer} startOpen onPosted=${ld.reload} /></div></div></div></div>`;
}
