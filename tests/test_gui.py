"""Viewer rendering accuracy and GUI workflows (run headless with QT_QPA_PLATFORM=offscreen)."""
import math
import os

import numpy as np
import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest

from conftest import settle
from glycoslide.render.cache import TileCache
from glycoslide.render.viewer import SlideViewer, grid_handles
from glycoslide.tma.model import TMAGrid

VW, VH = 800, 600


class S(dict):
    def get(self, k, d=None):
        return super().get(k, d)


def grab(v):
    img = v.render_to_image(VW, VH).convertToFormat(QImage.Format.Format_RGB888)
    a = np.frombuffer(img.constBits(), np.uint8).reshape(VH, img.bytesPerLine())[:, :VW * 3]
    return a.reshape(VH, VW, 3).copy()


@pytest.fixture()
def viewer(qapp, doc):
    v = SlideViewer(doc, TileCache(256 * 2 ** 20), S())
    v.resize(VW, VH)
    v.show()
    qapp.processEvents()
    v.ensure_initial_view()
    v.show_scale_bar = False
    yield v
    v.shutdown()
    v.close()


def test_native_resolution_is_bit_exact(qapp, viewer, doc):
    viewer.center_on(1400, 900, 1.0 / viewer.dpr)
    settle(qapp, viewer)
    assert viewer.current_level == 0
    ref = doc.reader.read_region(0, 1000, 600, 800, 600)[..., :3]
    assert np.array_equal(grab(viewer), ref)


def test_rotation_90_is_bit_exact_and_coordinates_preserved(qapp, viewer, doc):
    viewer.center_on(1400, 900, 1.0)
    viewer.set_rotation(90)
    settle(qapp, viewer)
    ref = np.rot90(doc.reader.read_region(0, 1100, 500, 600, 800)[..., :3], k=-1)
    assert np.array_equal(grab(viewer), ref)
    # view centre still shows the same slide point
    assert np.allclose(viewer.vt.to_slide(VW / 2, VH / 2), (1400, 900))


def qt_reference(viewer, doc, smooth=True):
    """Render the visible region as ONE image with the same QPainter transform.

    Any difference from the tiled rendering is caused by tiling (seams/gaps)."""
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QPainter, QTransform
    from glycoslide.render.tile_loader import array_to_qimage
    lvl = viewer.current_level
    ds = doc.reader.level_downsamples[lvl]
    x0, y0, x1, y1 = viewer.vt.visible_bbox()
    lx0, ly0 = max(0, int(x0 / ds) - 2), max(0, int(y0 / ds) - 2)
    lw, lh = doc.reader.level_dimensions[lvl]
    lx1, ly1 = min(lw, int(x1 / ds) + 3), min(lh, int(y1 / ds) + 3)
    img = array_to_qimage(doc.reader.read_region(lvl, lx0, ly0, lx1 - lx0, ly1 - ly0))
    out = QImage(VW, VH, QImage.Format.Format_RGB888)
    out.fill(0)
    p = QPainter(out)
    m = viewer.vt.matrix()
    p.setTransform(QTransform(m[0, 0], m[1, 0], m[0, 1], m[1, 1], m[0, 2], m[1, 2]))
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, smooth)
    p.drawImage(QRectF(lx0 * ds, ly0 * ds, (lx1 - lx0) * ds, (ly1 - ly0) * ds), img)
    p.end()
    a = np.frombuffer(out.constBits(), np.uint8).reshape(VH, out.bytesPerLine())[:, :VW * 3]
    return a.reshape(VH, VW, 3).astype(int)


@pytest.mark.parametrize("scale", [1.0, 0.7, 2.3, 0.2])
@pytest.mark.parametrize("rot", [33.3, -71.9])
def test_free_rotation_no_seams(qapp, viewer, doc, scale, rot):
    viewer.center_on(3000, 2500, scale)
    viewer.set_rotation(rot)
    settle(qapp, viewer)
    out = grab(viewer).astype(int)
    ref = qt_reference(viewer, doc)
    diff = np.abs(out - ref).max(axis=2)[2:-2, 2:-2]
    # identical to a single, untiled draw except for rounding at a handful of pixels
    # (sub-pixel sampling of Qt differs by <=2 levels between image origins; seams would be larger)
    assert (diff > 3).mean() < 0.0005, (diff > 3).mean()
    assert diff.mean() < 1.0


def test_level_selection_never_upsamples_coarse_level(qapp, viewer, doc):
    for s in (0.9, 0.5, 0.26, 0.24, 0.05):
        viewer.set_scale(s)
        lv = viewer.level_for_scale()
        assert doc.reader.level_downsamples[lv] <= 1.0 / (s * viewer.dpr) * 1.001


def test_obsolete_requests_are_cancelled(qapp, viewer):
    viewer.loader.cancel_all()
    keys = [(i, viewer.loader.key(0, i, 0)) for i in range(30)]
    viewer.loader.request(keys)
    viewer.loader.request([(0, viewer.loader.key(0, 5, 5))])
    assert len(viewer.loader._pending) <= 1


def test_drag_corner_handle_rotated_view_and_undo(qapp, viewer, doc):
    g = TMAGrid.from_corners([[2000, 1500], [6000, 1500], [6000, 4500], [2000, 4500]], 3, 4)
    doc.edit("add", lambda: doc.tma.grids.append(g))
    viewer.set_rotation(30)
    viewer.center_on(4000, 3000, 0.12)
    viewer.set_selection(g.uid, [])
    qapp.processEvents()
    h = [x for x in grid_handles(g, viewer.vt) if x[0] == "corner" and x[1] == 2][0]
    p0 = QPoint(int(round(h[2][0])), int(round(h[2][1])))
    p1 = p0 + QPoint(40, 25)
    vp = viewer.viewport()
    before = [list(c) for c in doc.tma.grids[0].corners]
    QTest.mousePress(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p0)
    for t in (0.25, 0.5, 0.75, 1.0):
        QTest.mouseMove(vp, p0 + QPoint(int(40 * t), int(25 * t)))
    QTest.mouseRelease(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p1)
    g2 = doc.tma.grids[0]
    exp = np.array(viewer.vt.to_slide(p1.x(), p1.y())) - np.array(viewer.vt.to_slide(p0.x(), p0.y()))
    assert np.allclose(np.subtract(g2.corners[2], before[2]), exp, atol=1e-6)
    assert g2.corners[0] == before[0]
    # auto cores followed the deformed cells
    k = g2.core_for_cell(2, 3)[0]
    assert np.allclose(k.centroid(), g2.cell_center(2, 3))
    doc.undo_stack.undo()
    assert doc.tma.grids[0].corners == before
    doc.undo_stack.redo()
    assert np.allclose(doc.tma.grids[0].corners[2], np.add(before[2], exp))


def test_select_and_move_core_then_grid_rotation_keeps_alignment(qapp, viewer, doc):
    g = TMAGrid.from_corners([[2000, 1500], [6000, 1500], [6000, 4500], [2000, 4500]], 3, 4)
    doc.edit("add", lambda: doc.tma.grids.append(g))
    viewer.set_rotation(-15)
    viewer.center_on(4000, 3000, 0.12)
    qapp.processEvents()
    k = g.core_for_cell(1, 1)[0]
    c = viewer.vt.to_view(*k.centroid())
    pc = QPoint(int(c[0]), int(c[1]))
    vp = viewer.viewport()
    QTest.mouseClick(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pc)
    assert viewer.sel_cores == {k.uid}
    QTest.mousePress(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pc)
    QTest.mouseMove(vp, pc + QPoint(10, 0))
    QTest.mouseMove(vp, pc + QPoint(20, 0))
    QTest.mouseRelease(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pc + QPoint(20, 0))
    k = doc.tma.core(k.uid)
    assert k.modified
    off = np.subtract(k.centroid(), g.cell_center(1, 1))
    assert abs(np.linalg.norm(off) - 20 / viewer.vt.state.scale) < 1e-3
    g.rotate(12)
    off2 = np.subtract(k.centroid(), g.cell_center(1, 1))
    assert abs(np.linalg.norm(off2) - np.linalg.norm(off)) < 1e-6


def test_main_window_workflow(qapp, slides, tmp_path, monkeypatch):
    """Open slide -> create grid -> correct core -> review -> export -> save -> reopen project."""
    from glycoslide.core.settings import Settings
    from glycoslide.export.exporter import CoreExportOptions, export_cores
    from glycoslide.ui import main_window as mw
    from PySide6.QtCore import QSettings
    qs = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    w = mw.MainWindow(Settings(qs))
    w.show()
    w.open_slide_async(slides["generic"])
    import time
    t0 = time.time()
    while w.viewer is None and time.time() - t0 < 20:
        qapp.processEvents()
        time.sleep(0.01)
    v = w.viewer
    assert v is not None
    qapp.processEvents()

    class FakeDlg:
        def __init__(self, doc, spec, name, parent=None):
            from glycoslide.tma.naming import NamingScheme
            self.spec = spec

            class _V:
                def __init__(s, x): s.x = x
                def value(s): return s.x
                def text(s): return s.x
            self.rows, self.cols, self.name = _V(6), _V(8), _V(name)
            self.naming_w = type("N", (), {"naming": lambda s: NamingScheme(template="{grid}_{row}{col}")})()

        def exec(self):
            return True

        def core_diameter_px(self):
            return None
    monkeypatch.setattr(mw, "GridCreateDialog", FakeDlg)
    from test_tma_export import grid_over_synthetic
    gref, _, _ = grid_over_synthetic(slides)
    v.request_grid.emit({"corners": gref.corners})
    doc = v.doc
    assert len(doc.tma.grids) == 1 and len(doc.tma.grids[0].cores) == 48
    assert doc.tma.grids[0].cores[0].label == "TMA1_A1"
    # second independent grid via line method spec
    v.request_grid.emit({"corners": [[100, 100], [900, 100], [900, 500], [100, 500]], "rows": 2, "cols": 2,
                         "col_lines": [[0, 0], [0.4, 0.5], [1, 1]], "row_lines": [[0, 0], [0.5, 0.5], [1, 1]]})
    assert len(doc.tma.grids) == 2 and doc.tma.grids[1].name != doc.tma.grids[0].name
    # panel table mirrors cores; selection sync
    assert w.tma_panel.model.rowCount() == 52
    g = doc.tma.grids[0]
    k = g.core_for_cell(0, 0)[0]
    v.set_selection(g.uid, [k.uid])
    w.set_core_attr("status", "damaged")
    w.set_core_attr("review", "approved")
    assert k.status == "damaged" and not k.suitable_for_analysis
    # place a corrected core (method D) into an auto cell -> replaces geometry, keeps id
    from glycoslide.tma.model import Core
    k2 = g.core_for_cell(1, 1)[0]
    cx, cy = k2.centroid()
    v.request_core.emit(Core(shape="ellipse", cx=cx + 5, cy=cy, rx=200, ry=150, angle=0, modified=True))
    assert g.core_for_cell(1, 1)[0].rx == 200 and g.core_for_cell(1, 1)[0].label == k2.label
    # loose core outside grids
    v.request_core.emit(Core(shape="ellipse", cx=50, cy=5900, rx=20, ry=20, modified=True))
    assert len(doc.tma.loose_cores) == 1
    # review mode
    w.start_review()
    w.tma_panel.review_step(1)
    w.tma_panel.review_decide("review", "approved")
    assert doc.tma.all_cores()[0].review == "approved"
    # rotate slide; coordinates unchanged
    corners_before = [list(c) for c in g.corners]
    w.set_rotation(47.5)
    assert g.corners == corners_before and abs(w.tb_angle.value() - 47.5) < 1e-9
    # export approved cores
    out = tmp_path / "cores"
    meta = export_cores(doc, [c for c in g.cores if c.status == "ok"][:4], str(out), CoreExportOptions())
    assert len(meta["cores"]) == 4
    # image adjustments: preset, comparison actions, overlays/coordinates unaffected
    w.adjust_panel.apply_preset("Weak stain")
    assert doc.adjustments.active
    w.a_split.trigger()
    assert v.compare_mode == "split" and w.adjust_panel.cmp_group.checkedButton().property("mode") == "split"
    w.a_orig.trigger()
    assert v.compare_mode == "original" and not w.a_split.isChecked()
    w.a_orig.trigger()
    assert v.compare_mode == "off"
    w.a_adj_bypass.trigger()
    assert not doc.adjustments.active and doc.adjustments.contrast == 1.8
    w.a_adj_bypass.trigger()
    assert g.corners == corners_before
    adj_saved = doc.adjustments.to_dict()
    # save project and reopen
    p = str(tmp_path / "p.gsproj")
    w.project_path = p
    assert w.save_project()
    snap = doc.tma.to_dict()
    w2 = mw.MainWindow(Settings(qs))
    w2.open_project(p)
    t0 = time.time()
    while w2.viewer is None and time.time() - t0 < 20:
        qapp.processEvents()
        time.sleep(0.01)
    d2 = w2.viewer.doc
    assert d2.tma.to_dict() == snap
    assert abs(d2.view.rotation - 47.5) < 1e-9
    assert d2.adjustments.to_dict() == adj_saved
    for win in (w, w2):
        for vv in win.viewers():
            vv.doc.dirty = False
        win.close()


def _drag(vp, a, b, steps=4, mods=Qt.KeyboardModifier.NoModifier):
    QTest.mousePress(vp, Qt.MouseButton.LeftButton, mods, a)
    for i in range(1, steps + 1):
        QTest.mouseMove(vp, a + (b - a) * (i / steps))
    QTest.mouseRelease(vp, Qt.MouseButton.LeftButton, mods, b)


def test_creation_tools_emit_correct_geometry(qapp, viewer, doc):
    from glycoslide.ui import tools as T
    viewer.center_on(4000, 3000, 0.1)
    viewer.set_rotation(20)
    qapp.processEvents()
    vp = viewer.viewport()
    got = []
    viewer.request_grid.connect(got.append)
    # Method A: rectangle
    viewer.set_tool(T.GridRectTool(viewer))
    _drag(vp, QPoint(100, 100), QPoint(500, 400))
    assert len(got) == 1 and viewer.tool is viewer.default_tool
    c = np.asarray(got[0]["corners"])
    assert np.allclose(viewer.vt.to_view_array(c), [[100, 100], [500, 100], [500, 400], [100, 400]], atol=1e-6)
    # Method B: four corners clicked in arbitrary order -> ordered TL, TR, BR, BL on screen
    viewer.set_tool(T.GridCornersTool(viewer))
    for p in (QPoint(520, 410), QPoint(90, 95), QPoint(510, 90), QPoint(95, 420)):
        QTest.mouseClick(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
    assert len(got) == 2
    v = viewer.vt.to_view_array(np.asarray(got[1]["corners"]))
    assert np.allclose(v, [[90, 95], [510, 90], [520, 410], [95, 420]], atol=1e-6)
    # Method C: lines
    viewer.set_tool(T.LineTool(viewer, "new"))
    for a, b in (((80, 100), (600, 100)), ((80, 300), (600, 320)), ((80, 500), (600, 500)),
                 ((100, 80), (100, 520)), ((350, 80), (360, 520)), ((580, 80), (580, 520))):
        _drag(vp, QPoint(*a), QPoint(*b))
    QTest.keyClick(vp, Qt.Key.Key_Return)
    assert len(got) == 3 and got[2]["rows"] == 2 and got[2]["cols"] == 2
    # Method D: elliptical core
    cores = []
    viewer.request_core.connect(cores.append)
    viewer.set_tool(T.CoreShapeTool(viewer, "ellipse"))
    _drag(vp, QPoint(200, 200), QPoint(260, 240))
    k = cores[0]
    assert np.allclose(viewer.vt.to_view(k.cx, k.cy), (230, 220), atol=1e-6)
    assert abs(k.rx * viewer.vt.state.scale - 30) < 1e-6 and abs(k.ry * viewer.vt.state.scale - 20) < 1e-6
    # polygon core with double-click finish
    viewer.set_tool(T.PolygonTool(viewer, lambda pts: cores.append(pts)))
    for p in (QPoint(300, 300), QPoint(350, 300), QPoint(340, 350)):
        QTest.mouseClick(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
    QTest.mouseDClick(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(340, 350))
    assert len(cores) == 2 and len(cores[1]) == 3


def test_insert_line_and_split_tools(qapp, viewer, doc):
    from glycoslide.ui import tools as T
    g = TMAGrid.from_corners([[2000, 1500], [6000, 1500], [6000, 4500], [2000, 4500]], 2, 2)
    doc.edit("add", lambda: doc.tma.grids.append(g))
    viewer.center_on(4000, 3000, 0.12)
    viewer.set_rotation(0)
    viewer.set_selection(g.uid, [])
    vp = viewer.viewport()
    viewer.set_tool(T.LineTool(viewer, "insert"))
    x = viewer.vt.to_view(4000 + 1000, 0)[0]
    y0, y1 = viewer.vt.to_view(0, 1400)[1], viewer.vt.to_view(0, 4600)[1]
    _drag(vp, QPoint(int(x), int(y0)), QPoint(int(x), int(y1)))
    g2 = doc.tma.grids[0]
    assert g2.cols == 3 and len(g2.cores) == 6
    assert abs(g2.col_lines[2][0] - 0.75) < 0.01
    k = g2.core_for_cell(0, 0)[0]
    viewer.set_selection(g2.uid, [k.uid])
    viewer.set_tool(T.SplitTool(viewer))
    cx, cy = viewer.vt.to_view(*k.centroid())
    _drag(vp, QPoint(int(cx), int(cy - 80)), QPoint(int(cx), int(cy + 80)))
    assert len(doc.tma.grids[0].core_for_cell(0, 0)) == 2
    doc.undo_stack.undo()
    assert len(doc.tma.grids[0].core_for_cell(0, 0)) == 1


def test_adjusted_display_is_exact_and_source_untouched(qapp, viewer, doc):
    from glycoslide.render.adjust import preset
    viewer.center_on(1400, 900, 1.0 / viewer.dpr)
    settle(qapp, viewer)
    src = doc.reader.read_region(0, 1000, 600, 800, 600)
    doc.adjustments = preset("Weak stain")
    viewer.viewport().update()
    settle(qapp, viewer)
    out = grab(viewer)
    exp = doc.adjustments.apply(src)[..., :3]
    viewer.show_scale_bar = False
    # overlay label occupies the top-left corner; compare the rest
    assert np.array_equal(out[40:], exp[40:])
    # source pixels and cached tiles remain original
    assert np.array_equal(doc.reader.read_region(0, 1000, 600, 800, 600), src)
    # "show original" comparison mode
    viewer.set_compare_mode("original")
    settle(qapp, viewer)
    assert np.array_equal(grab(viewer)[40:], src[40:, :, :3])
    # split view: left original, right adjusted
    viewer.set_compare_mode("split")
    viewer.compare_split = 0.5
    settle(qapp, viewer)
    o = grab(viewer)
    assert np.array_equal(o[60:, 20:380], src[60:, 20:380, :3])
    assert np.array_equal(o[60:, 420:780], exp[60:, 420:780])
    # disabling restores bit-exact original
    doc.adjustments.enabled = False
    viewer.set_compare_mode("off")
    settle(qapp, viewer)
    assert np.array_equal(grab(viewer), src[..., :3])


def test_split_divider_drag(qapp, viewer, doc):
    viewer.set_compare_mode("split")
    vp = viewer.viewport()
    x = int(viewer.compare_split * VW)
    _drag(vp, QPoint(x, 300), QPoint(600, 300))
    assert abs(viewer.compare_split - 600 / VW) < 0.01


def test_adjustments_do_not_touch_workspace_background(qapp, viewer, doc):
    from glycoslide.render.adjust import preset
    viewer.set_rotation(20)
    viewer.fit()
    settle(qapp, viewer)
    before = grab(viewer)
    doc.adjustments = preset("Weak stain (strong)")
    viewer.viewport().update()
    settle(qapp, viewer)
    after = grab(viewer)
    corner = (slice(VH - 15, VH - 2), slice(2, 15))      # outside the rotated slide
    assert np.array_equal(before[corner], after[corner])
    assert not np.array_equal(before[300, 400], after[300, 400])   # slide content changed
