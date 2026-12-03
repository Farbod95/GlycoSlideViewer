"""TMA model, naming, grid-from-lines, exports, projects and tables."""
import json
import math
import os

import numpy as np
import pytest

from glycoslide.core.geometry import ViewState, ViewTransform
from glycoslide.export.exporter import CoreExportOptions, RegionExportOptions, export_cores, export_region
from glycoslide.project.project import build_project_dict, read_project, resolve_slide_path, write_json_atomic
from glycoslide.tma import tableio
from glycoslide.tma.model import Core, TMAGrid, TMAState, merge_cores, split_core
from glycoslide.tma.naming import NamingScheme, alpha_label
from glycoslide.ui.tools import build_grid_from_lines
from synthetic import render


def grid_over_synthetic(slides, rows=6, cols=8):
    """Grid whose cell centres coincide with the synthetic cores (rotated 4°)."""
    cores, pitch, r = slides["cores"]
    W, H = 8000, 6000
    a = math.radians(4.0)
    ca, sa = math.cos(a), math.sin(a)
    cx0, cy0 = W / 2, H / 2
    hw, hh = cols * pitch / 2, rows * pitch / 2
    corners = [[cx0 + x * ca - y * sa, cy0 + x * sa + y * ca] for x, y in ((-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh))]
    g = TMAGrid.from_corners(corners, rows, cols, name="TMA1")
    return g, pitch, r


# ----------------------------------------------------------------------------- naming
def test_alpha_labels():
    assert [alpha_label(i) for i in (0, 25, 26, 27, 701, 702)] == ["A", "Z", "AA", "AB", "ZZ", "AAA"]


def test_naming_variants():
    n = NamingScheme(template="{grid}_{row}{col}", zero_pad=2)
    assert n.core_label(1, 3, 6, 8, "TMA2") == "TMA2_B04"
    n.origin = "bottom-right"
    assert n.core_label(0, 0, 6, 8, "T") == "T_F08"
    n2 = NamingScheme(template="Patient{index}_Core", row_style="numeric", col_style="alpha", zero_pad=3)
    assert n2.core_label(1, 0, 3, 4) == "Patient005_Core"
    assert n2.row_label(1, 3) == "002" and n2.col_label(2, 4) == "C"
    assert NamingScheme(template="{bad}").core_label(0, 0, 1, 1) == "A1"


# ----------------------------------------------------------------------------- grid model
def test_grid_cells_match_synthetic_cores(slides):
    g, pitch, r = grid_over_synthetic(slides)
    assert len(g.cores) == 48 and g.cores[0].label == "A1" and g.cores[-1].label == "F8"
    truth = {(i, j): (x, y) for i, j, x, y, _ in slides["cores"][0]}
    for k in g.cores:
        if (k.row, k.col) in truth:
            assert math.dist(k.centroid(), truth[(k.row, k.col)]) < 1e-6
    assert abs(g.angle - 4.0) < 1e-9


def test_inverse_bilinear_skewed():
    g = TMAGrid.from_corners([[10, 20], [900, 80], [1000, 700], [-50, 650]], 4, 5)
    for u, v in [(0.1, 0.2), (0.5, 0.5), (0.93, 0.77), (0, 1)]:
        assert np.allclose(g.xy_to_uv(*g.uv_to_xy(u, v)), (u, v), atol=1e-9)


def test_rotation_moves_cores_and_corrected_cores_follow():
    g = TMAGrid.from_corners([[0, 0], [800, 0], [800, 600], [0, 600]], 3, 4)
    k = g.cores[5]
    k.modified = True
    k.translate(15, -7)
    off = np.subtract(k.centroid(), g.cell_center(k.row, k.col))
    g.rotate(37.0)
    off2 = np.subtract(k.centroid(), g.cell_center(k.row, k.col))
    R = np.array([[math.cos(math.radians(37)), -math.sin(math.radians(37))],
                  [math.sin(math.radians(37)), math.cos(math.radians(37))]])
    assert np.allclose(off2, R @ off, atol=1e-6)
    for c in g.cores:
        if not c.modified:
            assert np.allclose(c.centroid(), g.cell_center(c.row, c.col))
    # corner edit (non-affine): corrected core keeps its offset to the cell centre
    before = np.subtract(k.centroid(), g.cell_center(k.row, k.col))
    g.non_affine_edit(lambda gg: gg.corners.__setitem__(2, [gg.corners[2][0] + 50, gg.corners[2][1] + 90]))
    assert np.allclose(np.subtract(k.centroid(), g.cell_center(k.row, k.col)), before, atol=1e-6)


def test_lines_insert_delete_and_nonuniform():
    g = TMAGrid.from_corners([[0, 0], [1000, 0], [1000, 500], [0, 500]], 2, 4)
    g.cores[0].patient_id = "P1"
    i = g.insert_col_line(0.6, 0.65)
    assert g.cols == 5 and len(g.cores) == 10 and i == 3
    assert g.col_lines[3] == [0.6, 0.65]
    q = g.cell_quad(0, 2)
    # tilted line: u=0.6 at the top edge, 0.65 at the bottom -> 0.625 at the middle row boundary
    assert abs(q[1][0] - 600) < 1e-6 and abs(q[2][0] - 625) < 1e-6
    assert g.cores[0].patient_id == "P1"
    assert g.delete_col_line(3)
    assert g.cols == 4 and len(g.cores) == 8
    g.insert_row_line(0.3, 0.3)
    assert g.rows == 3 and len(g.cores) == 12


def test_set_rows_cols_keeps_metadata():
    g = TMAGrid.from_corners([[0, 0], [400, 0], [400, 400], [0, 400]], 2, 2)
    g.core_for_cell(1, 1)[0].patient_id = "X"
    g.set_rows_cols(3, 3)
    assert len(g.cores) == 9 and g.core_for_cell(1, 1)[0].patient_id == "X"
    g.set_rows_cols(1, 1)
    assert len(g.cores) == 1


def test_scientific_status_distinction():
    k = Core()
    assert k.analysis_status() == "Pending review" and not k.suitable_for_analysis
    k.review = "approved"
    assert k.suitable_for_analysis
    k.status = "folded"
    assert not k.suitable_for_analysis and "Folded" in k.analysis_status()
    k.status, k.excluded = "ok", True
    assert k.analysis_status() == "Excluded"


def test_split_merge_and_exclusion_area():
    k = Core(cx=100, cy=100, rx=50, ry=50)
    a = k.boundary_area_px()
    assert abs(a - math.pi * 2500) / a < 0.002
    k1, k2 = split_core(k, (100, 0), (100, 200))
    assert abs(k1.boundary_area_px() + k2.boundary_area_px() - a) / a < 0.001
    hull = merge_cores([k1, k2])
    assert abs(Core(shape="polygon", points=hull.tolist()).boundary_area_px() - a) / a < 0.01
    k.exclusions.append([[90, 90], [110, 90], [110, 110], [90, 110]])
    assert abs(k.boundary_area_px() - (a - 400)) < 1.0


def test_serialisation_roundtrip():
    st = TMAState()
    g = TMAGrid.from_corners([[0, 0], [300, 10], [310, 220], [-5, 200]], 3, 4, name="G")
    g.insert_col_line(0.4, 0.45)
    g.cores[2].modified = True
    g.cores[2].shape = "polygon"
    g.cores[2].points = [[1, 2], [30, 4], [20, 40]]
    g.cores[3].status = "missing"
    g.locked = True
    st.grids.append(g)
    st.loose_cores.append(Core(label="Loose1", cx=5, cy=6))
    d = st.to_dict()
    st2 = TMAState.from_dict(json.loads(json.dumps(d)))
    assert st2.to_dict() == d


def test_grid_from_drawn_lines_rotated_view():
    vt = ViewTransform(ViewState(500, 500, 1.0, 30.0), 800, 600)

    def L(p, q):  # lines drawn in view coordinates
        return (vt.to_slide(*p), vt.to_slide(*q))
    lines = [L((100, 100), (700, 100)), L((100, 250), (700, 260)), L((100, 500), (700, 500)),
             L((150, 50), (150, 550)), L((300, 50), (320, 550)), L((650, 50), (650, 550))]
    spec = build_grid_from_lines(lines, vt)
    assert spec["rows"] == 2 and spec["cols"] == 2
    g = TMAGrid(rows=2, cols=2, corners=spec["corners"], col_lines=spec["col_lines"], row_lines=spec["row_lines"])
    tl = vt.to_view(*g.corners[0])
    assert np.allclose(tl, (150, 100), atol=1e-6)
    ut, ub = g.col_lines[1]
    assert abs(ut - 0.3) < 0.01 and abs(ub - 0.34) < 0.01     # tilted, unevenly spaced line
    assert isinstance(build_grid_from_lines(lines[:3], vt), str)


# ----------------------------------------------------------------------------- export
def test_core_export_native_pixels(slides, doc, tmp_path):
    g, pitch, r = grid_over_synthetic(slides)
    doc.tma.grids.append(g)
    k = g.core_for_cell(2, 3)[0]
    g.core_for_cell(1, 2)[0].status = "missing"
    opts = CoreExportOptions(fmt="png", crop="core", background="transparent")
    meta = export_cores(doc, [k, g.core_for_cell(1, 2)[0]], str(tmp_path), opts)
    assert len(meta["cores"]) == 1 and meta["skipped"][0]["reason"] == "marked missing"
    rec = meta["cores"][0]
    from PIL import Image
    img = np.asarray(Image.open(tmp_path / rec["file"]))
    x0, y0, x1, y1 = rec["source_box_level0"]
    src = render(int(x0), int(y0), img.shape[1], img.shape[0], 1, 8000, 6000, slides["cores"][0])
    inside = img[..., 3] == 255
    assert inside.sum() > 0.7 * math.pi * k.rx * k.ry
    assert np.array_equal(img[inside][:, :3], src[inside])          # bit-exact inside the core
    assert (img[~inside][:, 3] == 0).all()                         # transparent outside
    assert rec["output_um_per_px"] == 0.25 and rec["downsampling"] is None
    assert rec["file"] == f"{doc.name}_TMA1_C4.png"
    md = json.load(open(tmp_path / f"{doc.name}_core_export_metadata.json"))
    assert md["calibration"]["um_per_px_x"] == 0.25 and md["cores"][0]["mask"].startswith("binary")


def test_core_export_variants(slides, doc, tmp_path):
    g, pitch, r = grid_over_synthetic(slides)
    doc.tma.grids.append(g)
    k = g.cores[0]
    view = ViewState(0, 0, 1, 30.0)
    for crop in ("cell", "bbox", "core"):
        opts = CoreExportOptions(fmt="tiff", crop=crop, downsample=2.0, orientation="grid", scale_bar=True,
                                 label=True, background="white", filename_template="{core}_" + crop)
        meta = export_cores(doc, [k], str(tmp_path), opts, view)
        rec = meta["cores"][0]
        assert rec["effective_downsample"] == pytest.approx(2.0, rel=0.01)
        assert "grid-aligned" in rec["orientation"] and rec["rotation_interpolation"].startswith("bilinear")
        assert rec["burned_in"] == ["scale bar", "core identifier"]
        import tifffile
        with tifffile.TiffFile(tmp_path / rec["file"]) as t:
            assert t.pages[0].shape[2] == 3
            xr = t.pages[0].tags["XResolution"].value
            assert abs(1e4 / (xr[0] / xr[1]) - 0.5) < 1e-3     # 0.5 µm/px written as resolution
    jopts = CoreExportOptions(fmt="jpeg", orientation="view", background="transparent")
    rec = export_cores(doc, [k], str(tmp_path), jopts, view)["cores"][0]
    assert rec["background"] == "white" and "as displayed" in rec["orientation"]


def test_region_export_streamed_tiff_and_png(slides, doc, tmp_path):
    p = str(tmp_path / "reg.tif")
    box = (1000.4, 999.0, 3100.0, 2050.0)
    meta = export_region(doc, box, p, RegionExportOptions(fmt="bigtiff", tiff_compression="zlib"))
    import tifffile
    a = tifffile.imread(p)
    assert a.shape == (1051, 2100, 3)
    assert np.array_equal(a, render(1000, 999, 2100, 1051, 1, 8000, 6000, slides["cores"][0]))
    assert meta["resampling"] is None and os.path.exists(p + ".json")
    p2 = str(tmp_path / "reg.png")
    m2 = export_region(doc, (0, 0, 8000, 6000), p2, RegionExportOptions(fmt="png", downsample=8, scale_bar=True))
    from PIL import Image
    im = Image.open(p2)
    assert im.size == (1000, 750) and m2["output_um_per_px"] == pytest.approx(2.0)
    assert abs(im.info["dpi"][0] - 25400 / 2.0) < 1


# ----------------------------------------------------------------------------- project & tables
def test_project_roundtrip(slides, doc, tmp_path):
    g, _, _ = grid_over_synthetic(slides)
    doc.tma.grids.append(g)
    g.cores[4].patient_id = "PAT-7"
    doc.view.rotation = 23.5
    doc.view.cx, doc.view.cy, doc.view.scale = 1234, 2345, 0.3
    doc.bookmarks.append({"name": "b1", "view": doc.view.to_dict()})
    doc.set_manual_calibration(0.5)
    p = str(tmp_path / "proj.gsproj")
    write_json_atomic(p, build_project_dict([doc], p, {"mode": "all"}, {}))
    data = read_project(p)
    e = data["slides"][0]
    assert e["rotation_deg"] == 23.5
    assert resolve_slide_path(e, p) == doc.path
    e2 = dict(e, path="/nonexistent/x.tif")
    assert resolve_slide_path(e2, p) == doc.path   # relative path fallback
    from glycoslide.project.document import SlideDocument
    d2 = SlideDocument(doc.reader)
    d2.load_dict(e)
    assert d2.tma.to_dict() == doc.tma.to_dict()
    assert d2.view.rotation == 23.5 and d2.calibration.source == "manual" and d2.calibration.mpp == 0.5
    # slide coordinates are independent of the view rotation
    assert d2.tma.grids[0].corners == g.corners


def test_core_table_export_import(slides, doc, tmp_path):
    g, _, _ = grid_over_synthetic(slides, rows=2, cols=3)
    doc.tma.grids.append(g)
    p = str(tmp_path / "t.csv")
    tableio.export_core_table(doc, p)
    tableio.export_core_table(doc, str(tmp_path / "t.xlsx"))
    imp = tmp_path / "ids.csv"
    imp.write_text("Grid;Row;Column;Core ID;Patient;Status;Comments\n"
                   "TMA1;B;2;P002_c1;P002;folded;edge fold\n"
                   "TMA1;1;3;P001_c3;P001;;\n"
                   "TMA1;9;9;bad;x;;\n", encoding="utf-8")
    n, warns = tableio.import_core_table(doc, str(imp))
    assert n == 2 and len(warns) == 1
    k = g.core_for_cell(1, 1)[0]
    assert (k.label, k.patient_id, k.status, k.comment) == ("P002_c1", "P002", "folded", "edge fold")
    assert g.core_for_cell(0, 2)[0].label == "P001_c3"
    imp2 = tmp_path / "by_id.csv"
    imp2.write_text("core_id,tissue_type\nP001_c3,tumour\n")
    assert tableio.import_core_table(doc, str(imp2))[0] == 1
    assert g.core_for_cell(0, 2)[0].tissue_type == "tumour"
    gj = str(tmp_path / "g.json")
    tableio.export_grids_json(doc, gj)
    assert tableio.import_grids_json(doc, gj) == 1 and len(doc.tma.grids) == 2
    assert doc.tma.grids[1].uid != doc.tma.grids[0].uid
