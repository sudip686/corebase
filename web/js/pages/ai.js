// AI assistant: "Ask AI" drawer (all users) and Site Settings → AI Assistant (admins).
import { html, useState, useEffect, useRef, api, Icon, PageHead, Field, toast, toastError, fmtDateTime } from "../lib.js";

const SUGGESTIONS = [
  "Which projects do we have and how many drill holes are in each?",
  "How many metres of each lithology did we log in Kisima Exploration?",
  "Top 5 gold assays in Kisima Exploration with hole and depth",
  "Summarise the QAQC failures in Kisima Exploration",
  "Which holes in Kisima Exploration are still New?",
];

// ---------------------------------------------------------------- tiny markdown → vnodes (no innerHTML)
function inline(text, holes) {
  const out = []; const re = /(\*\*[^*]+\*\*|`[^`]+`|\[?\b[A-Za-z][A-Za-z0-9]{0,7}-[A-Za-z0-9]{1,8}\b\]?)/g; let last = 0, m;
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index));
    let t = m[0];
    if (/^\[.*\]$/.test(t) && holes?.[t.slice(1, -1)]) t = t.slice(1, -1);
    if (t.startsWith("**")) out.push(html`<b>${t.slice(2, -2)}</b>`);
    else if (t.startsWith("`")) out.push(html`<code>${t.slice(1, -1)}</code>`);
    else if (holes?.[t]) out.push(html`<a href=${"#/holes/" + holes[t].id}>${t}</a>`);
    else out.push(t);
    last = m.index + m[0].length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

export function Markdown({ text, holes }) {
  const lines = (text || "").split("\n"); const blocks = []; let i = 0;
  while (i < lines.length) {
    const l = lines[i];
    if (/^\s*\|.*\|\s*$/.test(l)) {
      const rows = [];
      while (i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i])) { if (!/^\s*\|[\s:|-]+\|\s*$/.test(lines[i])) rows.push(lines[i].trim().slice(1, -1).split("|").map((c) => c.trim())); i++; }
      const [head, ...body] = rows;
      blocks.push(html`<div class="ai-tablewrap"><table class="grid"><thead><tr>${head.map((c) => html`<th>${inline(c, holes)}</th>`)}</tr></thead>
        <tbody>${body.map((r) => html`<tr key=${r.id ?? r.code ?? r.value ?? r.name}>${r.map((c) => html`<td>${inline(c, holes)}</td>`)}</tr>`)}</tbody></table></div>`);
      continue;
    }
    if (/^\s*([-*]|\d+\.)\s+/.test(l)) {
      const items = [];
      while (i < lines.length && /^\s*([-*]|\d+\.)\s+/.test(lines[i])) { items.push(lines[i].replace(/^\s*([-*]|\d+\.)\s+/, "")); i++; }
      blocks.push(html`<ul>${items.map((t) => html`<li>${inline(t, holes)}</li>`)}</ul>`);
      continue;
    }
    if (/^#{1,4}\s/.test(l)) { blocks.push(html`<b>${inline(l.replace(/^#+\s/, ""), holes)}</b>`); i++; continue; }
    if (l.trim()) blocks.push(html`<p>${inline(l, holes)}</p>`);
    i++;
  }
  return html`<div class="ai-md">${blocks}</div>`;
}

// ---------------------------------------------------------------- drawer
export function AskPanel({ onClose, user }) {
  const [msgs, setMsgs] = useState([]); const [q, setQ] = useState(""); const [busy, setBusy] = useState(false);
  const [st, setSt] = useState(null); const end = useRef(); const t0 = useRef(0); const [secs, setSecs] = useState(0);
  useEffect(() => { api.get("/ai/status?fresh=1").then(setSt, () => setSt({ enabled: false })); }, []);
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [msgs, busy]);
  useEffect(() => { if (!busy) return; const t = setInterval(() => setSecs(Math.round((Date.now() - t0.current) / 1000)), 1000); return () => clearInterval(t); }, [busy]);
  const send = (text) => {
    const question = (text ?? q).trim(); if (!question || busy) return;
    const history = msgs.filter((m) => !m.error).map((m) => ({ role: m.role, content: m.content }));
    setMsgs((m) => [...m, { role: "user", content: question }]); setQ(""); setBusy(true); t0.current = Date.now(); setSecs(0);
    api.post("/ai/ask", { question, history }).then(
      (r) => setMsgs((m) => [...m, { role: "assistant", content: r.answer, steps: r.steps, holes: r.holes, ms: r.ms }]),
      (e) => setMsgs((m) => [...m, { role: "assistant", content: e.message, error: true }])).finally(() => setBusy(false));
  };
  const offline = st && (!st.enabled || !st.online);
  return html`<aside class="ai-drawer" role="dialog" aria-label="Ask AI">
    <div class="ai-head"><${Icon} name="spark" /><b>Ask AI</b>
      <span class=${"ai-dot " + (st?.online ? "on" : "off")} title=${st?.online ? "Model online" : st?.error || "Offline"}></span>
      <span class="small muted">${st ? (st.online ? st.model || "online" : st.enabled ? "model offline" : "not set up") : "checking…"}</span>
      <span class="spacer"></span>
      ${msgs.length > 0 && html`<button class="btn text" onClick=${() => setMsgs([])}>New chat</button>`}
      <button class="iconbtn" aria-label="Close" onClick=${onClose}><${Icon} name="x" /></button></div>
    <div class="ai-body">
      ${offline && html`<div class="ai-note">${!st.enabled ? html`The AI assistant isn't connected yet.${user.isAdmin ? html` Set it up in <a href="#/configuration/ai" onClick=${onClose}>Site Settings → AI Assistant</a>.` : " Ask an administrator."}`
        : st.error === "API key missing or wrong" ? html`The AI model is running but CoreBase doesn't have its API key.${user.isAdmin ? html` Paste it in <a href="#/configuration/ai" onClick=${onClose}>Site Settings → AI Assistant</a>.` : " Ask an administrator."}`
        : html`The AI model is offline (${st.error || "not reachable"}). It runs in a Kaggle notebook: run the setup cell and the CoreBase link cell, then try again.`}</div>`}
      ${!msgs.length && html`<div class="ai-hello"><p class="muted small">Ask about your projects, drill holes, lithology, samples, assays and QAQC. Answers come from your data, read-only.</p>
        ${SUGGESTIONS.map((s) => html`<button class="ai-sugg" onClick=${() => send(s)} disabled=${busy}>${s}</button>`)}</div>`}
      ${msgs.map((m) => m.role === "user" ? html`<div class="ai-msg user">${m.content}</div>` : html`<div class=${"ai-msg bot" + (m.error ? " err" : "")}>
        ${m.error ? m.content : html`<${Markdown} text=${m.content} holes=${m.holes} />`}
        ${m.steps?.length > 0 && html`<details class="ai-steps"><summary>How I got this · ${m.steps.length} step${m.steps.length > 1 ? "s" : ""} · ${(m.ms / 1000).toFixed(1)} s</summary>
          ${m.steps.map((s) => html`<div><code>${s.tool}</code> ${JSON.stringify(s.args)} → <span class="muted">${s.result}</span></div>`)}</details>`}</div>`)}
      ${busy && html`<div class="ai-msg bot muted">Thinking… ${secs} s</div>`}
      <div ref=${end}></div>
    </div>
    <form class="ai-input" onSubmit=${(e) => { e.preventDefault(); send(); }}>
      <textarea rows="2" placeholder="Ask about your drill-hole data…" aria-label="Question" value=${q} onInput=${(e) => setQ(e.target.value)}
        onKeyDown=${(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } }}></textarea>
      <button class="btn primary" type="submit" disabled=${busy || !q.trim()}>Ask</button>
    </form>
    <div class="small muted ai-foot">AI answers can be wrong — check the linked holes. Questions are logged.</div>
  </aside>`;
}

// ---------------------------------------------------------------- Site Settings → AI Assistant
export function AiSettings() {
  const [d, setD] = useState(null); const [key, setKey] = useState(""); const [test, setTest] = useState(null); const [busy, setBusy] = useState(false);
  const load = () => api.get("/ai/config").then((c) => setD(c), toastError);
  useEffect(() => { load(); }, []);
  if (!d) return html`<div class="page-body">Loading…</div>`;
  const save = () => api.put("/ai/config", { enabled: d.enabled, url: d.url, model: d.model, ...(key ? { key } : {}) }).then((c) => { setD(c); setKey(""); toast("AI settings saved"); }, toastError);
  const run = () => { setBusy(true); setTest(null); api.post("/ai/test").then(setTest, toastError).finally(() => setBusy(false)); };
  return html`<div class="page-body">
    <${PageHead} crumbs=${[{ label: "Site Settings", href: "/configuration" }, { label: "AI Assistant" }]} title="AI Assistant"
      right=${html`<button class="btn primary" onClick=${save}>Save</button>`} />
    <div class="card"><div class="card-body editor" style="max-width:720px;display:flex;flex-direction:column;gap:12px">
      <p class="small muted" style="margin:0">Connect a self-hosted model with an OpenAI-compatible API (llama.cpp <code>llama-server</code>, vLLM, Ollama). The model only reads data through CoreBase's read-only tools, as the signed-in user.</p>
      <label class="row" style="gap:8px"><input type="checkbox" checked=${d.enabled} onChange=${(e) => setD({ ...d, enabled: e.target.checked })} /> Enable the Ask AI assistant</label>
      <${Field} label="Model URL"><input value=${d.url} placeholder="https://xxxx.trycloudflare.com" onInput=${(e) => setD({ ...d, url: e.target.value })} /></${Field}>
      <${Field} label="Model name"><input value=${d.model} placeholder="personal-qwen" onInput=${(e) => setD({ ...d, model: e.target.value })} /></${Field}>
      <${Field} label=${"API key" + (d.hasKey ? " (saved — leave blank to keep)" : "")}><input type="password" autocomplete="off" value=${key} onInput=${(e) => setKey(e.target.value)} /></${Field}>
      ${d.registeredAt && html`<div class="small muted">Last registered by the model notebook: ${fmtDateTime(d.registeredAt)}</div>`}
      <div class="row" style="gap:8px"><button class="btn outline" onClick=${run} disabled=${busy}>${busy ? "Testing…" : "Test connection"}</button>
        ${test && html`<span class=${"small " + (test.ok ? "" : "err")}>${test.ok ? `✓ Online — ${(test.models || []).join(", ")} replied “${test.reply}” in ${(test.ms / 1000).toFixed(1)} s` : `✗ ${test.error}`}</span>`}</div>
      <p class="small muted" style="margin:0">${d.registerEnabled ? "Automatic registration is on: the model notebook updates the URL and key itself every time it starts." : "Tip: set AI_REGISTER_SECRET on the server so the model notebook can register its new URL automatically every time it starts."}</p>
    </div></div></div>`;
}
