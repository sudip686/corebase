// Static checks: components/helpers used but not imported, and named imports missing from the target module.
import fs from "fs";
import path from "path";
const libExports = ["html","render","useState","useEffect","useRef","useCallback","useMemo","session","ApiError","api","fileUrl","bus","toast","toastError","fmtDate","fmtTime","fmtDateTime","initials","STATUS","STATE","JOBSTATUS","navigate","useRoute","useLoad","Icon","Modal","Menu","Toasts","Pager","Search","PageHead","Panel","Section","Field","TypedDelete","Empty","Loading","ErrorBox","sortBy","useSort"];
let bad = 0;
for (const f of process.argv.slice(2)) {
  const src = fs.readFileSync(f, "utf8");
  const declared = new Set();
  for (const m of src.matchAll(/import\s*\{([^}]*)\}\s*from/g)) m[1].split(",").map(s => s.trim().split(/\s+as\s+/).pop()).filter(Boolean).forEach(n => declared.add(n));
  for (const m of src.matchAll(/(?:function|const|let|class)\s+([A-Za-z_$][\w$]*)/g)) declared.add(m[1]);
  for (const m of src.matchAll(/const\s*\{([^}]*)\}\s*=/g)) m[1].split(",").map(s => s.trim().split(":").pop().trim()).forEach(n => declared.add(n));
  const used = new Set();
  for (const m of src.matchAll(/<\$\{([A-Za-z_$][\w$]*)\}/g)) used.add(m[1]);
  for (const n of libExports) if (new RegExp(`(^|[^.\\w$])${n}\\s*[(.\`]`).test(src.replace(/\/\/.*$/gm, ""))) used.add(n);
  for (const n of used) if (!declared.has(n)) { bad++; console.log(`${f}: '${n}' used but not imported/declared`); }
  for (const m of src.matchAll(/import\s*\{([^}]*)\}\s*from\s*"(\.[^"]+)"/g)) {
    const ts = fs.readFileSync(path.join(path.dirname(f), m[2]), "utf8");
    for (const n of m[1].split(",").map((x) => x.trim()).filter(Boolean))
      if (!new RegExp(`export\\s+(async\\s+)?(function|const|let|class)\\s+${n}\\b`).test(ts) && !new RegExp(`export\\s*\\{[^}]*\\b${n}\\b`).test(ts)) { bad++; console.log(`${f}: imports '${n}' but ${m[2]} does not export it`); }
  }
}
process.exit(bad ? 1 : 0);
