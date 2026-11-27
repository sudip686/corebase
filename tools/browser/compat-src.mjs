// Browser-test stand-in for the CDN htm/preact module, built on React 19 (bundled with esbuild).
// Translates Preact-style props (class, style strings, onInput, hyphenated SVG attrs) to React.
import * as React from "react";
import { createRoot } from "react-dom/client";
export { useState, useEffect, useRef, useCallback, useMemo } from "react";

const RENAME = { class: "className", for: "htmlFor", autofocus: "autoFocus", readonly: "readOnly", colspan: "colSpan",
  rowspan: "rowSpan", tabindex: "tabIndex", maxlength: "maxLength", inputmode: "inputMode", autocomplete: "autoComplete", viewbox: "viewBox" };
const camel = (s) => s.replace(/-([a-z])/g, (_, c) => c.toUpperCase());
function styleObj(s) {
  const o = {};
  for (const part of String(s).split(";")) { const i = part.indexOf(":"); if (i < 0) continue; const k = part.slice(0, i).trim(); if (!k) continue; o[k.startsWith("--") ? k : camel(k)] = part.slice(i + 1).trim(); }
  return o;
}
export function h(type, props, ...children) {
  props = { ...(props || {}) };
  if (typeof type === "string") {
    for (const k of Object.keys(props)) {
      let nk = RENAME[k] || k;
      if (nk.includes("-") && !/^(aria|data)-/.test(nk)) nk = camel(nk);
      if (nk !== k) { props[nk] = props[k]; delete props[k]; }
    }
    if (typeof props.style === "string") props.style = styleObj(props.style);
    const textLike = (type === "input" && !["checkbox", "radio", "file"].includes(props.type)) || type === "textarea";
    if (textLike && props.onInput && !props.onChange) { props.onChange = props.onInput; delete props.onInput; }
    if (textLike && props.onChange && props.onInput) { const a = props.onInput; delete props.onInput; const b = props.onChange; props.onChange = (e) => { a(e); }; props.onBlur = ((ob) => (e) => { ob?.(e); b(e); })(props.onBlur); }
    if ("value" in props && !props.onChange && (textLike || type === "select")) { props.readOnly = true; }
    if ("checked" in props && !props.onChange) props.readOnly = true;
    if (props.hidden === false) delete props.hidden;
  }
  const kids = children.flat(Infinity).filter((c) => c !== true && c !== false && c != null);
  return React.createElement(type, props, ...kids.map((c, i) => (React.isValidElement(c) && c.key == null && kids.length > 1 ? React.cloneElement(c, { key: "__auto" + i }) : c)));
}

// --- htm-compatible parser (same as tools/smoke/minipreact.mjs)
const cache = new Map();
export function html(statics, ...values) {
  let tpl = cache.get(statics); if (!tpl) { tpl = parse(statics); cache.set(statics, tpl); }
  const out = build(tpl, values); return out.length === 1 ? out[0] : out;
}
function parse(statics) {
  const MARK = "\u0001"; const src = statics.join(MARK); let i = 0, ph = 0;
  const root = { children: [] }; const stack = [root]; const top = () => stack[stack.length - 1];
  const err = (m) => { throw new Error("htm parse: " + m); };
  while (i < src.length) {
    if (src[i] === "<") {
      i++;
      if (src[i] === "/") { const end = src.indexOf(">", i); const name = src.slice(i + 1, end).trim(); ph += (name.match(/\u0001/g) || []).length; stack.pop(); i = end + 1; continue; }
      const tag = {};
      if (src[i] === MARK) { tag.ph = ph++; i++; } else { const m = /^[a-zA-Z][\w-]*/.exec(src.slice(i)); if (!m) err("bad tag"); tag.name = m[0]; i += m[0].length; }
      const attrs = []; let self = false;
      for (;;) {
        while (/\s/.test(src[i])) i++;
        if (src[i] === ">") { i++; break; }
        if (src[i] === "/" && src[i + 1] === ">") { i += 2; self = true; break; }
        if (src.startsWith("...", i) && src[i + 3] === MARK) { attrs.push({ spread: ph++ }); i += 4; continue; }
        const m = /^[^\s=>/]+/.exec(src.slice(i)); const name = m[0]; i += name.length;
        if (src[i] !== "=") { attrs.push({ name, value: true }); continue; }
        i++;
        if (src[i] === MARK) { attrs.push({ name, ph: ph++ }); i++; continue; }
        if (src[i] === '"' || src[i] === "'") { const q = src[i]; const e = src.indexOf(q, i + 1); const parts = src.slice(i + 1, e).split(MARK); const phs = []; for (let k = 1; k < parts.length; k++) phs.push(ph++); attrs.push({ name, parts, phs }); i = e + 1; continue; }
        const v = /^[^\s>]+/.exec(src.slice(i))[0]; attrs.push({ name, value: v }); i += v.length;
      }
      const node = { tag, attrs, children: [] }; top().children.push(node); if (!self) stack.push(node); continue;
    }
    let j = i; while (j < src.length && src[j] !== "<") j++;
    src.slice(i, j).split(MARK).forEach((p, k) => { if (k > 0) top().children.push({ ph: ph++ }); const t = /\n/.test(p) && !p.trim() ? "" : p.replace(/^\s*\n\s*|\s*\n\s*$/g, ""); if (t) top().children.push({ text: t }); });
    i = j;
  }
  return root.children;
}
function build(nodes, values) {
  return nodes.map((n) => {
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
}
const roots = new WeakMap();
export function render(vnode, el) { let r = roots.get(el); if (!r) { r = createRoot(el); roots.set(el, r); } r.render(vnode); }
