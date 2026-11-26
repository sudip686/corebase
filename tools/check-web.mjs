// Checks every web module: JavaScript syntax (node --check) and balanced tags in htm templates.
// Usage: node tools/check-web.mjs web/js/*.js web/js/pages/*.js
import { execFileSync } from "child_process";
import os from "os";
import path from "path";
import fs from "fs";
const VOID = new Set(["input","img","br","hr","meta","link","path","col"]);
function scanTemplate(src, i, out, file) { // i points after backtick; returns index after closing backtick
  const statics = [""]; let line = src.slice(0, i).split("\n").length;
  while (i < src.length) {
    const c = src[i];
    if (c === "\\") { statics[statics.length-1] += src.slice(i, i+2); i += 2; continue; }
    if (c === "`") { i++; break; }
    if (c === "$" && src[i+1] === "{") { i = scanExpr(src, i+2, out, file); statics.push(""); continue; }
    statics[statics.length-1] += c; i++;
  }
  out.push({ file, line, statics });
  return i;
}
function scanExpr(src, i, out, file) { // returns index after matching }
  let depth = 1;
  while (i < src.length) {
    const c = src[i];
    if (c === "'" || c === '"') { const q = c; i++; while (src[i] !== q) { if (src[i] === "\\") i++; i++; } i++; continue; }
    if (c === "`") { const tagged = /html\s*$/.test(src.slice(Math.max(0,i-6), i)); if (tagged) i = scanTemplate(src, i+1, out, file); else i = scanTemplate(src, i+1, [], file); continue; }
    if (c === "/" && src[i+1] === "/") { while (src[i] !== "\n") i++; continue; }
    if (c === "{") depth++;
    if (c === "}") { depth--; if (depth === 0) return i+1; }
    i++;
  }
  return i;
}
function check(t) {
  const s = t.statics.join("\x00"); const stack = []; const errs = [];
  const re = /<(\/?)(\x00|[a-zA-Z][\w-]*|\/)?([^>]*?)(\/?)>/gs; let m;
  // crude: drop attribute quoted strings first
  const clean = s.replace(/"[^"]*"/g, '""');
  while ((m = re.exec(clean))) {
    const [, close, name, , self] = m;
    if (close) { if (name === "/" || name === undefined) { stack.pop(); continue; }
      const top = stack.pop(); if (top === undefined) errs.push(`extra close </${name === "\x00" ? "${…}" : name}>`);
      else if (top !== name) errs.push(`close </${name === "\x00" ? "${…}" : name}> but open <${top === "\x00" ? "${…}" : top}>`); continue; }
    if (!name) continue;
    if (self || VOID.has(name)) continue;
    stack.push(name);
  }
  if (stack.length) errs.push(`unclosed: ${stack.map(x => x === "\x00" ? "${…}" : x).join(",")}`);
  return errs;
}
let bad = 0;
for (const file of process.argv.slice(2)) {
  const src = fs.readFileSync(file, "utf8"); const out = [];
  const tmp = path.join(os.tmpdir(), "cb-check.mjs"); fs.writeFileSync(tmp, src);
  try { execFileSync(process.execPath, ["--check", tmp], { stdio: "pipe" }); }
  catch (e) { bad++; console.log(`${file}: syntax error\n${e.stderr}`); }
  let i = 0;
  while ((i = src.indexOf("html`", i)) >= 0) { i = scanTemplate(src, i + 5, out, file); }
  for (const t of out) { const e = check(t); if (e.length) { bad++; console.log(`${file}:${t.line}: ${e.join("; ")}`); } }
  console.log(`${file}: ${out.length} templates`);
}
process.exit(bad ? 1 : 0);
