// Browser-test stand-in for AG Grid Community: renders columnDefs/rowData as an HTML table with
// <input> editors, and calls onCellValueChanged / onCellContextMenu like the real grid.
(function () {
  function flat(defs) { return defs.flatMap((d) => (d.children ? flat(d.children) : [d])); }
  window.agGrid = {
    createGrid(el, opts) {
      let rows = opts.rowData || [];
      let focused = null; const selected = new Set();
      const cols = flat(opts.columnDefs);
      const val = (c, data, idx) => (c.valueGetter ? c.valueGetter({ data, node: { rowIndex: idx }, colDef: c }) : data[c.field]);
      const editable = (c, data) => (typeof c.editable === "function" ? c.editable({ data }) : !!c.editable);
      const cls = (c, data) => Object.entries(c.cellClassRules || {}).filter(([, f]) => f({ data, value: undefined })).map(([k]) => k).join(" ");
      function draw() {
        const filterOn = opts.isExternalFilterPresent?.();
        const vis = rows.map((d, i) => ({ d, i })).filter(({ d }) => !filterOn || opts.doesExternalFilterPass({ data: d }));
        el.innerHTML = "";
        const t = document.createElement("table"); t.className = "stub-grid"; t.setAttribute("role", "grid");
        const hr = t.insertRow(); cols.forEach((c) => { const th = document.createElement("th"); th.textContent = c.headerName || ""; hr.appendChild(th); });
        vis.forEach(({ d, i }) => {
          const tr = t.insertRow(); tr.dataset.rowId = d.id;
          tr.addEventListener("contextmenu", (e) => { e.preventDefault(); opts.onCellContextMenu?.({ data: d, node: { isSelected: () => selected.has(d.id), setSelected: (v) => (v ? selected.add(d.id) : selected.delete(d.id)) }, event: e }); });
          cols.forEach((c, ci) => {
            const td = tr.insertCell(); td.className = cls(c, d); const v = val(c, d, i);
            const tip = c.tooltipValueGetter?.({ data: d }); if (tip) td.title = tip;
            td.dataset.col = c.colId || c.field || ci;
            if (c.checkboxSelection && (typeof c.checkboxSelection !== "function" || c.checkboxSelection({ data: d }))) {
              const cb = document.createElement("input"); cb.type = "checkbox"; cb.checked = selected.has(d.id); cb.setAttribute("aria-label", "select row");
              cb.onchange = () => { cb.checked ? selected.add(d.id) : selected.delete(d.id); opts.onSelectionChanged?.(); }; td.appendChild(cb);
            }
            if (editable(c, d)) {
              const inp = document.createElement("input"); inp.value = v ?? ""; inp.setAttribute("aria-label", `${c.headerName} row ${i + 1}`);
              inp.onfocus = () => { focused = { rowIndex: i, column: { getColId: () => c.colId || c.field } }; };
              inp.onchange = () => {
                const old = val(c, d, i); const nv = inp.value;
                if (c.valueSetter) c.valueSetter({ data: d, newValue: nv, oldValue: old }); else d[c.field] = nv;
                opts.onCellValueChanged?.({ data: d, colDef: c, oldValue: old, newValue: nv });
              };
              td.appendChild(inp);
            } else td.appendChild(document.createTextNode(v ?? ""));
          });
        });
        el.appendChild(t);
      }
      const api = {
        setGridOption(k, v) { if (k === "rowData") { rows = v; draw(); } },
        destroy() { el.innerHTML = ""; }, getSelectedRows: () => rows.filter((r) => selected.has(r.id)), deselectAll() { selected.clear(); },
        onFilterChanged: draw, getFocusedCell: () => focused, setFocusedCell() {}, ensureIndexVisible() {}, getEditingCells: () => [],
        forEachNode(f) { rows.forEach((d, i) => f({ data: d, rowIndex: i })); },
        forEachNodeAfterFilterAndSort(f) { rows.forEach((d, i) => f({ data: d, rowIndex: i })); },
        getAllDisplayedColumns: () => cols.map((c) => ({ getColId: () => c.colId || c.field })),
      };
      draw(); return api;
    },
  };
})();
