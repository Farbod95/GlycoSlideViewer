"""Built-in self-test: ``GlycoSlideViewer.exe --self-test``.

Checks that a (frozen) installation actually works on the machine it runs on: it writes
small pyramidal test slides, opens them with OpenSlide and tifffile, compares pixels,
renders the viewer off-screen (with and without rotation and adjustments), exports a
core, and saves/reads a project. Nothing outside a temporary folder is touched.
Exit code 0 means every check passed.
"""
from __future__ import annotations

import os
import tempfile
import time
import traceback

import numpy as np


def _make_slide(path: str, w: int = 3000, h: int = 2000, ome: bool = False) -> np.ndarray:
    import tifffile
    yy, xx = np.mgrid[0:h, 0:w]
    img = np.empty((h, w, 3), np.uint8)
    img[..., 0] = (xx * 7 + yy * 3) % 251
    img[..., 1] = (xx * 2 + yy * 11) % 241
    img[..., 2] = (xx + yy) % 233
    levels = [img, img[::4, ::4].copy()]
    kw = dict(tile=(256, 256), photometric="rgb", compression="zlib")
    with tifffile.TiffWriter(path, bigtiff=True, ome=ome) as tw:
        tw.write(levels[0], subifds=1 if ome else None, resolution=(1e4 / 0.5, 1e4 / 0.5),
                 resolutionunit="CENTIMETER", metadata={"axes": "YXS"} if ome else None, **kw)
        tw.write(levels[1], subfiletype=1, metadata=None, **kw)
    return img


def run_self_test(report_path: str | None = None) -> tuple[int, str]:
    lines: list[str] = []
    ok_all = True

    def check(name, fn):
        nonlocal ok_all
        t0 = time.perf_counter()
        try:
            detail = fn() or ""
            lines.append(f"[PASS] {name} ({(time.perf_counter() - t0) * 1000:.0f} ms) {detail}")
        except Exception as exc:
            ok_all = False
            lines.append(f"[FAIL] {name}: {type(exc).__name__}: {exc}")
            lines.append("       " + traceback.format_exc().replace("\n", "\n       "))

    from .. import __version__
    from .diagnostics import diagnostics_text
    lines.append(f"GlycoSlide Viewer {__version__} self-test")
    lines.append(diagnostics_text())
    lines.append("")
    tmp = tempfile.mkdtemp(prefix="glycoslide_selftest_")
    state = {}

    def t_openslide():
        from ..io.factory import open_slide
        p = os.path.join(tmp, "test.tif")
        img = _make_slide(p)
        r = open_slide(p)
        assert r.backend_name == "OpenSlide", r.backend_name
        a = r.read_region(0, 517, 301, 300, 200)
        assert np.array_equal(a[..., :3], img[301:501, 517:817]), "pixel mismatch"
        state["reader"], state["img"] = r, img
        return f"{r.format_name}, levels {r.level_count}"

    def t_tifffile():
        from ..io.factory import open_slide
        p = os.path.join(tmp, "test.ome.tif")
        img = _make_slide(p, ome=True)
        r = open_slide(p)
        assert r.backend_name == "tifffile", r.backend_name
        assert np.array_equal(r.read_region(0, 100, 100, 64, 64)[..., :3], img[100:164, 100:164])
        r.close()
        return r.format_name

    def t_viewer():
        from PySide6.QtGui import QImage
        from PySide6.QtWidgets import QApplication
        from ..project.document import SlideDocument
        from ..render.adjust import preset
        from ..render.cache import TileCache
        from ..render.viewer import SlideViewer
        app = QApplication.instance()
        r, img = state["reader"], state["img"]
        doc = SlideDocument(r)
        doc.thumbnail = r.thumbnail(512)
        state["doc"] = doc

        class S(dict):
            def get(self, k, d=None):
                return super().get(k, d)
        from PySide6.QtCore import Qt
        v = SlideViewer(doc, TileCache(), S())
        v.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)   # render without a visible window
        v.resize(400, 300)
        v.show()
        app.processEvents()
        v.viewport().resize(400, 300)
        v.ensure_initial_view()
        v.show_scale_bar = False

        def frame():
            t0 = time.time()
            while time.time() - t0 < 20:
                v.viewport().repaint()
                app.processEvents()
                time.sleep(0.01)
                if v.loader.pending == 0:
                    v.viewport().repaint()
                    app.processEvents()
                    if v.loader.pending == 0:
                        break
            # grab at the viewport's real size (platforms may add frames/margins)
            q = v.viewport().grab().toImage().convertToFormat(QImage.Format.Format_RGB888)
            w, h = q.width(), q.height()
            return np.frombuffer(q.constBits(), np.uint8).reshape(h, q.bytesPerLine())[:, :w * 3].reshape(h, w, 3)
        dpr = v.dpr
        v._sync_size()
        # place the view so that its top-left corner falls exactly on source pixel (1000, 650),
        # whatever the real viewport size is on this platform
        v.center_on(1000 + v.vt.width / 2, 650 + v.vt.height / 2, 1.0 / dpr)
        out = frame()
        if dpr == 1.0:
            h, w = out.shape[:2]
            x0, y0 = v.vt.to_slide(0, 0)
            xi, yi = int(round(x0)), int(round(y0))
            assert abs(x0 - xi) < 1e-6 and abs(y0 - yi) < 1e-6, f"view origin not on a pixel: {x0}, {y0}"
            ref = img[yi:yi + h, xi:xi + w]
            # The outermost 2 px of the window are excluded: some platforms draw window-edge
            # pixels there. The full-frame bit-exact comparison is part of the automated tests.
            b = 2
            o, r_ = out[b:-b, b:-b], ref[b:-b, b:-b]
            if not np.array_equal(o, r_):
                d = np.abs(o.astype(int) - r_.astype(int)).max(axis=2)
                ys, xs = np.nonzero(d)
                raise AssertionError(f"native display differs from source: {len(ys)} of {d.size} px, "
                                     f"max diff {int(d.max())}, view {w}x{h} at ({xi},{yi}), first at "
                                     f"x={int(xs[0]) + b}, y={int(ys[0]) + b}")
        v.set_rotation(33.3)
        frame()
        doc.adjustments = preset("Weak stain")
        frame()
        v.shutdown()
        return f"device pixel ratio {dpr:g}"

    def t_export_project():
        from ..export.exporter import CoreExportOptions, export_cores
        from ..project.project import build_project_dict, read_project, write_json_atomic
        from ..tma.model import TMAGrid
        doc = state["doc"]
        g = TMAGrid.from_corners([[200, 200], [2800, 200], [2800, 1800], [200, 1800]], 2, 3)
        doc.tma.grids.append(g)
        meta = export_cores(doc, g.cores[:2], os.path.join(tmp, "cores"), CoreExportOptions(fmt="png"))
        assert len(meta["cores"]) == 2 and not meta["errors"], meta["errors"]
        p = os.path.join(tmp, "p.gsproj")
        write_json_atomic(p, build_project_dict([doc], p, {}, {}))
        assert read_project(p)["slides"][0]["tma"]["grids"][0]["rows"] == 2
        return "2 cores exported, project saved and read"

    check("OpenSlide reader (tiled TIFF)", t_openslide)
    check("tifffile reader (OME-TIFF)", t_tifffile)
    if "reader" in state:
        check("Viewer rendering (native, rotated, adjusted)", t_viewer)
    if "doc" in state:
        check("Core export and project file", t_export_project)
        state["reader"].close()
    lines.append("")
    lines.append("RESULT: " + ("ALL CHECKS PASSED" if ok_all else "SOME CHECKS FAILED"))
    text = "\n".join(lines)
    if report_path:
        with open(report_path, "w", encoding="utf-8") as f:
            f.write(text)
    return 0 if ok_all else 1, text
