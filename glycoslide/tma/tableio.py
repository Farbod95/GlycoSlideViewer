"""Import/export of TMA grids and core tables (JSON, CSV, Excel)."""
from __future__ import annotations

import csv
import json
import os

from .model import CORE_STATUSES, Core, TMAGrid, new_id

CORE_COLUMNS = ["grid", "core_id", "row", "col", "row_label", "col_label", "patient_id", "tissue_type",
                "condition", "status", "excluded", "review", "analysis_status", "shape", "center_x_px",
                "center_y_px", "width_px", "height_px", "boundary_area_px2", "tissue_area_px2",
                "user_corrected", "comment"]

ALIASES = {
    "core_id": {"core_id", "core", "coreid", "core id", "id", "label", "identifier", "core_label"},
    "grid": {"grid", "tma", "grid_id", "grid name", "array"},
    "row": {"row", "r"},
    "col": {"col", "column", "c"},
    "patient_id": {"patient_id", "patient", "patient id", "case", "case_id", "subject"},
    "tissue_type": {"tissue_type", "tissue", "tissue type"},
    "condition": {"condition", "experimental_condition", "group", "treatment"},
    "comment": {"comment", "comments", "note", "notes"},
    "status": {"status", "core_status", "quality"},
}


def core_rows(doc) -> list[dict]:
    out = []
    for k in doc.tma.all_cores():
        g = doc.tma.grid_of(k)
        w, h = k.size_px()
        out.append({
            "grid": g.name if g else "", "core_id": k.label,
            "row": (k.row + 1) if k.row is not None else "", "col": (k.col + 1) if k.col is not None else "",
            "row_label": g.naming.row_label(k.row, g.rows) if (g and k.row is not None) else "",
            "col_label": g.naming.col_label(k.col, g.cols) if (g and k.col is not None) else "",
            "patient_id": k.patient_id, "tissue_type": k.tissue_type, "condition": k.condition,
            "status": k.status, "excluded": k.excluded, "review": k.review,
            "analysis_status": k.analysis_status(), "shape": k.shape,
            "center_x_px": round(k.centroid()[0], 2), "center_y_px": round(k.centroid()[1], 2),
            "width_px": round(w, 2), "height_px": round(h, 2),
            "boundary_area_px2": round(k.boundary_area_px(), 1),
            "tissue_area_px2": k.tissue_area_px if k.tissue_area_px is not None else "",
            "user_corrected": k.modified, "comment": k.comment,
        })
    return out


def export_core_table(doc, path: str) -> None:
    rows = core_rows(doc)
    cal = doc.calibration
    if path.lower().endswith(".xlsx"):
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.title = "Cores"
        ws.append(CORE_COLUMNS)
        for r in rows:
            ws.append([r[c] for c in CORE_COLUMNS])
        info = wb.create_sheet("Info")
        info.append(["Source image", doc.path])
        info.append(["Coordinates", "level-0 pixels"])
        info.append(["µm per pixel", cal.mpp if cal.valid else "uncalibrated"])
        info.append(["Calibration source", cal.source])
        info.append(["Note", "boundary_area = area enclosed by the core boundary minus excluded fragments; "
                             "it is NOT a measured tissue area."])
        wb.save(path)
        return
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=CORE_COLUMNS)
        w.writeheader()
        for r in rows:
            w.writerow(r)


def _read_table(path: str) -> list[dict]:
    if path.lower().endswith((".xlsx", ".xlsm")):
        from openpyxl import load_workbook
        wb = load_workbook(path, read_only=True, data_only=True)
        ws = wb.worksheets[0]
        it = ws.iter_rows(values_only=True)
        header = [str(h).strip() if h is not None else "" for h in next(it)]
        return [{header[i]: ("" if v is None else v) for i, v in enumerate(row) if i < len(header)} for row in it]
    with open(path, newline="", encoding="utf-8-sig") as f:
        sample = f.read(4096)
        f.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        return list(csv.DictReader(f, dialect=dialect))


def _norm_row(row: dict) -> dict:
    out = {}
    for k, v in row.items():
        kk = str(k).strip().lower()
        for canon, al in ALIASES.items():
            if kk in al:
                out[canon] = str(v).strip() if v is not None else ""
    return out


def _parse_index(value: str, grid: TMAGrid, axis: str) -> int | None:
    """Accept a 1-based number or the grid's own label (e.g. 'B') for a row/column."""
    value = str(value).strip()
    if not value:
        return None
    n = grid.rows if axis == "row" else grid.cols
    for i in range(n):
        lab = grid.naming.row_label(i, n) if axis == "row" else grid.naming.col_label(i, n)
        if lab.lower() == value.lower():
            return i
    try:
        i = int(float(value)) - 1
        return i if 0 <= i < n else None
    except ValueError:
        return None


def import_core_table(doc, path: str, default_grid: TMAGrid | None = None) -> tuple[int, list[str]]:
    """Update core identifiers and metadata from CSV/Excel. Returns (#updated, warnings)."""
    rows = [_norm_row(r) for r in _read_table(path)]
    updated, warnings = 0, []
    tma = doc.tma
    by_label = {}
    for k in tma.all_cores():
        by_label.setdefault(k.label.lower(), []).append(k)
    for i, r in enumerate(rows, start=2):
        target = None
        if r.get("row") and r.get("col"):
            g = default_grid
            if r.get("grid"):
                g = next((x for x in tma.grids if x.name.lower() == r["grid"].lower()), None)
            if g is None and len(tma.grids) == 1:
                g = tma.grids[0]
            if g is None:
                warnings.append(f"Line {i}: grid '{r.get('grid', '')}' not found")
                continue
            rr, cc = _parse_index(r["row"], g, "row"), _parse_index(r["col"], g, "col")
            if rr is None or cc is None:
                warnings.append(f"Line {i}: row/column '{r['row']}/{r['col']}' outside grid {g.name}")
                continue
            cand = g.core_for_cell(rr, cc)
            if not cand:
                warnings.append(f"Line {i}: no core in cell {r['row']}/{r['col']} of {g.name}")
                continue
            target = cand[0]
            if r.get("core_id"):
                target.label = r["core_id"]
                target.label_custom = True
        elif r.get("core_id"):
            cand = by_label.get(r["core_id"].lower(), [])
            if len(cand) != 1:
                warnings.append(f"Line {i}: core '{r['core_id']}' " + ("not found" if not cand else "is ambiguous"))
                continue
            target = cand[0]
        else:
            warnings.append(f"Line {i}: needs a core_id or row+col")
            continue
        for f in ("patient_id", "tissue_type", "condition", "comment"):
            if f in r:
                setattr(target, f, r[f])
        st = r.get("status", "").lower()
        if st:
            st = {"insufficient tissue": "insufficient"}.get(st, st)
            if st in CORE_STATUSES:
                target.status = st
            else:
                warnings.append(f"Line {i}: unknown status '{r['status']}'")
        updated += 1
    return updated, warnings


def export_grids_json(doc, path: str) -> None:
    data = {"format": "GlycoSlideTMAGrids", "version": 1, "source_image": doc.path,
            "coordinates": "level-0 pixels", "slide_rotation_deg": doc.view.rotation, **doc.tma.to_dict()}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)


def import_grids_json(doc, path: str) -> int:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if data.get("format") not in ("GlycoSlideTMAGrids", None) and "grids" not in data:
        raise ValueError("Not a GlycoSlide grid file.")
    n = 0
    names = {g.name for g in doc.tma.grids}
    for gd in data.get("grids", []):
        g = TMAGrid.from_dict(gd)
        g.uid = new_id()
        for k in g.cores:
            k.uid = new_id()
            k.grid_id = g.uid
        if g.name in names:
            g.name = doc.tma.next_grid_name()
        names.add(g.name)
        doc.tma.grids.append(g)
        n += 1
    for kd in data.get("loose_cores", []):
        k = Core.from_dict(kd)
        k.uid = new_id()
        k.grid_id = None
        doc.tma.loose_cores.append(k)
    return n


def export_grid_csv(doc, path: str) -> None:
    """Grid geometry (frame corners and line positions) as CSV, one row per grid."""
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["grid", "rows", "cols", "rotation_deg", "TL_x", "TL_y", "TR_x", "TR_y", "BR_x", "BR_y",
                    "BL_x", "BL_y", "col_lines(u_top:u_bottom)", "row_lines(v_left:v_right)", "core_diameter_px"])
        for g in doc.tma.grids:
            c = sum(([round(a, 3), round(b, 3)] for a, b in g.corners), [])
            w.writerow([g.name, g.rows, g.cols, round(g.angle, 4), *c,
                        " ".join(f"{a:.6f}:{b:.6f}" for a, b in g.col_lines),
                        " ".join(f"{a:.6f}:{b:.6f}" for a, b in g.row_lines), g.effective_core_diameter()])


__all__ = ["export_core_table", "import_core_table", "export_grids_json", "import_grids_json",
           "export_grid_csv", "os"]
