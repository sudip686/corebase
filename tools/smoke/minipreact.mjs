// Minimal Preact + htm stand-in for headless smoke tests (tools/smoke/run.mjs).
// Renders component trees to strings with working hooks; strict htm-like parser (every tag must close).
const VOID = new Set();
let current = null; // { inst, i }
const instances = new Map();
let dirty = false;
const effects = [];

export function h(type, props, ...children) { return { type, props: props || {}, children: children.flat(Infinity) }; }

// ---------------------------------------------------------------- htm-like parser
const cache = new Map();
export function html(statics, ...values) {
  let tpl = cache.get(statics);
  if (!tpl) { tpl = parse(statics); cache.set(statics, tpl); }
  const out = build(tpl, values);
  return out.length === 1 ? out[0] : out;
}
function parse(statics) {
  const MARK = "\u0001";
  const src = statics.join(MARK); let i = 0, ph = 0;
  const root = { children: [] }; const stack = [root];
  const top = () => stack[stack.length - 1];
  const err = (m) => { throw new Error(`htm parse: ${m} near «${src.slice(Math.max(0, i - 40), i + 20).replace(/\u0001/g, "${…}")}»`); };
  while (i < src.length) {
    if (src[i] === "<") {
      i++;
      if (src[i] === "/") { // closing
        const end = src.indexOf(">", i); if (end < 0) err("unterminated close tag");
        const name = src.slice(i + 1, end).trim();
        const phs = (name.match(/\u0001/g) || []).length; ph += phs;
        const node = stack.pop(); if (!node || node === root) err("extra closing tag");
        if (name && name !== "/" && !(name === MARK && node.tag.ph != null) && name !== node.tag.name) err(`closing </${name}> does not match <${node.tag.name ?? "${…}"}>`);
        i = end + 1; continue;
      }
      if (src.startsWith("!--", i)) { const e = src.indexOf("-->", i); i = e + 3; continue; }
      const tag = {};
      if (src[i] === MARK) { tag.ph = ph++; i++; } else { const m = /^[a-zA-Z][\w-]*/.exec(src.slice(i)); if (!m) err("bad tag name"); tag.name = m[0]; i += m[0].length; }
      const attrs = []; let selfClose = false;
      for (;;) {
        while (/\s/.test(src[i])) i++;
        if (src[i] === ">") { i++; break; }
        if (src[i] === "/" && src[i + 1] === ">") { i += 2; selfClose = true; break; }
        if (i >= src.length) err("unterminated tag");
        if (src.startsWith("...", i) && src[i + 3] === MARK) { attrs.push({ spread: ph++ }); i += 4; continue; }
        const m = /^[^\s=>/]+/.exec(src.slice(i)); if (!m) err("bad attribute");
        const name = m[0]; i += name.length;
        if (src[i] !== "=") { attrs.push({ name, value: true }); continue; }
        i++;
        if (src[i] === MARK) { attrs.push({ name, ph: ph++ }); i++; continue; }
        if (src[i] === '"' || src[i] === "'") {
          const q = src[i]; const e = src.indexOf(q, i + 1); if (e < 0) err("unterminated attribute");
          const raw = src.slice(i + 1, e); const parts = raw.split(MARK); const phs = [];
          for (let k = 1; k < parts.length; k++) phs.push(ph++);
          attrs.push({ name, parts, phs }); i = e + 1; continue;
        }
        const v = /^[^\s>]+/.exec(src.slice(i))[0]; attrs.push({ name, value: v }); i += v.length;
      }
      const node = { tag, attrs, children: [] };
      top().children.push(node);
      if (!selfClose && !VOID.has(tag.name)) stack.push(node);
      continue;
    }
    // text / placeholders
    let j = i; while (j < src.length && src[j] !== "<") j++;
    const text = src.slice(i, j); const parts = text.split(MARK);
    parts.forEach((p, k) => {
      if (k > 0) top().children.push({ ph: ph++ });
      const t = /\n/.test(p) && !p.trim() ? "" : p.replace(/^\s*\n\s*|\s*\n\s*$/g, "");
      if (t) top().children.push({ text: t });
    });
    i = j;
  }
  if (stack.length > 1) throw new Error(`htm parse: unclosed <${stack[stack.length - 1].tag.name ?? "${…}"}>`);
  return root.children;
}
function build(nodes, values) {
  const out = nodes.map((n) => {
    if (n.text != null) return n.text;
    if (n.ph != null && !n.tag) return values[n.ph];
    const props = {};
    for (const a of n.attrs) {
      if (a.spread != null) Object.assign(props, values[a.spread]);
      else if (a.ph != null) props[a.name] = values[a.ph];
      else if (a.parts) props[a.name] = a.parts.map((p, k) => (k ? String(values[a.phs[k - 1]] ?? "") : "") + p).join("");
      else props[a.name] = a.value;
    }
    return h(n.tag.ph != null ? values[n.tag.ph] : n.tag.name, props, ...build(n.children, values));
  });
  return out;
}

// ---------------------------------------------------------------- hooks
function slot(init) {
  const c = current; if (!c) throw new Error("hook called outside a component");
  const k = c.i++; if (!(k in c.inst.slots)) c.inst.slots[k] = init(); return [c.inst, k];
}
export function useState(init) {
  const [inst, k] = slot(() => ({ v: typeof init === "function" ? init() : init }));
  const s = inst.slots[k];
  s.set ||= (v) => { const nv = typeof v === "function" ? v(s.v) : v; if (nv !== s.v) { s.v = nv; dirty = true; } };
  return [s.v, s.set];
}
const changed = (a, b) => !a || !b || a.length !== b.length || a.some((x, i) => x !== b[i]);
export function useEffect(fn, deps) {
  const [inst, k] = slot(() => ({ deps: undefined, cleanup: null }));
  const s = inst.slots[k];
  if (deps === undefined || changed(s.deps, deps)) { s.deps = deps; effects.push(() => { if (typeof s.cleanup === "function") s.cleanup(); s.cleanup = fn(); }); }
}
export function useRef(v = null) { const [inst, k] = slot(() => ({ current: v })); return inst.slots[k]; }
export function useMemo(fn, deps) { const [inst, k] = slot(() => ({ deps: undefined, v: undefined })); const s = inst.slots[k]; if (changed(s.deps, deps)) { s.deps = deps; s.v = fn(); } return s.v; }
export function useCallback(fn, deps) { return useMemo(() => fn, deps); }

// ---------------------------------------------------------------- render to string
export const fakeElement = () => ({ addEventListener() {}, removeEventListener() {}, contains: () => false, click() {}, focus() {}, blur() {},
  appendChild() {}, style: {}, classList: { add() {}, remove() {} }, getBoundingClientRect: () => ({ x: 0, y: 0, width: 100, height: 100 }),
  width: { baseVal: { value: 100 } }, height: { baseVal: { value: 100 } } });
const esc = (s) => String(s).replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" })[c]);
function toStr(v, path, seen) {
  if (v == null || v === false || v === true) return "";
  if (Array.isArray(v)) return v.map((x, i) => toStr(x, path + "." + i, seen)).join("");
  if (typeof v !== "object") return esc(v);
  if (!("type" in v)) throw new Error(`Objects are not valid as a child: ${JSON.stringify(v).slice(0, 80)}`);
  if (typeof v.type === "function") {
    const key = path + ":" + (v.type.name || "anon") + (v.props.key != null ? "#" + v.props.key : "");
    seen.add(key);
    let inst = instances.get(key); if (!inst) { inst = { slots: {} }; instances.set(key, inst); }
    const prev = current; current = { inst, i: 0 };
    let out;
    try { out = v.type({ ...v.props, children: v.children.length ? (v.children.length === 1 ? v.children[0] : v.children) : undefined }); }
    finally { current = prev; }
    return toStr(out, key, seen);
  }
  if (typeof v.type !== "string") throw new Error(`Invalid element type: ${typeof v.type} (${String(v.type)}) — a component is probably not imported`);
  const p = v.props; if (p.ref && typeof p.ref === "object") p.ref.current ||= fakeElement();
  for (const [k, val] of Object.entries(p)) if (/^on[A-Z]/.test(k) && val != null && typeof val !== "function") throw new Error(`${k} on <${v.type}> is not a function`);
  const attrs = Object.entries(p).filter(([k, val]) => !/^on[A-Z]/.test(k) && k !== "ref" && k !== "key" && val != null && val !== false && typeof val !== "object")
    .map(([k, val]) => (val === true ? ` ${k}` : ` ${k}="${esc(val)}"`)).join("");
  const inner = toStr(v.children, path + "/" + v.type, seen);
  if (typeof p.onClick === "function" || typeof p.onChange === "function" || typeof p.onInput === "function" || typeof p.onSubmit === "function")
    clickables.push({ tag: v.type, label: inner.replace(/<[^>]*>/g, "").replace(/\s+/g, " ").trim(), aria: p["aria-label"] || p.title || "",
      disabled: !!p.disabled, props: p });
  return `<${v.type}${attrs}>${inner}</${v.type}>`;
}

export const clickables = [];
let root = null;
export function render(vnode) { root = vnode; dirty = true; }
export async function settle(waitFor, maxRounds = 40) {
  let out = "";
  for (let r = 0; r < maxRounds; r++) {
    dirty = false;
    clickables.length = 0;
    const seen = new Set();
    out = toStr(root, "R", seen);
    for (const k of instances.keys()) if (!seen.has(k)) { const inst = instances.get(k); Object.values(inst.slots).forEach((s) => typeof s.cleanup === "function" && s.cleanup()); instances.delete(k); }
    const fx = effects.splice(0); fx.forEach((f) => f());
    await waitFor();
    if (!dirty && !effects.length) break;
  }
  return out;
}
