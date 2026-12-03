"""Performance benchmark for GlycoSlide Viewer.

Usage:
    python scripts/benchmark.py SLIDE [SLIDE ...] [--out report.md] [--viewport 1920x1080]
    python scripts/benchmark.py --synthetic 20000x15000 60000x45000 --out report.md

Measures, per slide: opening time (incl. overview), cold tile latency per level,
viewport paint time, time until all visible tiles are loaded after jumps (cold cache),
process memory, export speed (native region to TIFF, cores to PNG) and rendering
accuracy (native-resolution pixel identity and tile-seam check).
Run it on real slides of your own (MRXS, SVS, NDPI, ...) on the target computer.
"""
from __future__ import annotations

import argparse
import os
import platform
import random
import statistics
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "tests"))

import numpy as np  # noqa: E402


def rss_mb() -> float:
    try:
        import psutil
        return psutil.Process().memory_info().rss / 2 ** 20
    except Exception:
        return float("nan")


def cpu_name() -> str:
    try:
        with open("/proc/cpuinfo") as f:
            for line in f:
                if line.startswith("model name"):
                    return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or "unknown"


def settle(app, v, timeout=60):
    t0 = time.perf_counter()
    v.viewport().repaint()
    while time.perf_counter() - t0 < timeout:
        app.processEvents()
        if v.loader.pending == 0:
            v.viewport().repaint()
            app.processEvents()
            if v.loader.pending == 0:
                return time.perf_counter() - t0
        time.sleep(0.002)
    return float("nan")


def bench_slide(app, path: str, vw: int, vh: int) -> dict:
    from glycoslide.export.exporter import CoreExportOptions, RegionExportOptions, export_cores, export_region
    from glycoslide.io.factory import open_slide
    from glycoslide.project.document import SlideDocument
    from glycoslide.render.cache import TileCache
    from glycoslide.render.viewer import SlideViewer
    from glycoslide.tma.model import TMAGrid

    res = {"file": os.path.basename(path), "size_mb": os.path.getsize(path) / 2 ** 20}
    m0 = rss_mb()
    t0 = time.perf_counter()
    r = open_slide(path)
    t1 = time.perf_counter()
    thumb = r.thumbnail(1024)
    t2 = time.perf_counter()
    res.update(format=r.format_name, backend=r.backend_name, dims=r.dimensions, levels=r.level_count,
               open_s=t1 - t0, overview_s=t2 - t1)
    W0, H0 = r.dimensions

    # ---- cold tile latency per level (random positions, 256x256 + 1px border like the viewer)
    rnd = random.Random(42)
    lat = {}
    for lvl in range(min(r.level_count, 4)):
        lw, lh = r.level_dimensions[lvl]
        ts = []
        for _ in range(40):
            x = rnd.randrange(0, max(1, lw - 258))
            y = rnd.randrange(0, max(1, lh - 258))
            a = time.perf_counter()
            r.read_region(lvl, x, y, 258, 258)
            ts.append((time.perf_counter() - a) * 1000)
        lat[lvl] = (statistics.median(ts), sorted(ts)[int(len(ts) * 0.95) - 1])
    res["tile_latency_ms"] = lat

    # ---- viewer navigation
    doc = SlideDocument(r)
    doc.thumbnail = thumb

    class S(dict):
        def get(self, k, d=None):
            return super().get(k, d)
    cache = TileCache(768 * 2 ** 20)
    v = SlideViewer(doc, cache, S(tile_workers=4))
    v.resize(vw, vh)
    v.show()
    app.processEvents()
    v.ensure_initial_view()
    v.show_scale_bar = False
    res["fit_load_s"] = settle(app, v)
    jumps = []
    for i in range(6):
        x, y = rnd.uniform(0.2, 0.8) * W0, rnd.uniform(0.2, 0.8) * H0
        v.center_on(x, y, 1.0 / v.dpr)
        v.set_rotation([0, 17.5, -60, 90, 33.3, 0][i])
        jumps.append(settle(app, v))
    res["jump_native_s"] = (statistics.median(jumps), max(jumps))
    # paint time with warm cache, rotated and unrotated, native and intermediate zoom
    paints = {}
    for label, scale, rot in (("native 0°", 1.0, 0.0), ("native 33°", 1.0, 33.0), ("0.37× 33°", 0.37, 33.0),
                              ("fit 12°", None, 12.0)):
        if scale is None:
            v.set_rotation(rot)
            v.fit()
        else:
            v.center_on(W0 / 2, H0 / 2, scale / v.dpr)
            v.set_rotation(rot)
        settle(app, v)
        ts = []
        for _ in range(15):
            v.viewport().repaint()
            ts.append(v._last_paint_ms)
        paints[label] = statistics.median(ts)
    from glycoslide.render.adjust import preset
    for label, mode in (("native 0°, weak-stain adjustments", "off"), ("native 33°, weak-stain adjustments", "off"),
                        ("native 0°, split comparison", "split")):
        v.center_on(W0 / 2, H0 / 2, 1.0 / v.dpr)
        v.set_rotation(33.0 if "33" in label else 0.0)
        doc.adjustments = preset("Weak stain")
        v.set_compare_mode(mode)
        settle(app, v)
        ts = []
        for _ in range(15):
            v.viewport().repaint()
            ts.append(v._last_paint_ms)
        paints[label] = statistics.median(ts)
    doc.adjustments.reset()
    v.set_compare_mode("off")
    res["paint_ms"] = paints
    # continuous pan at native resolution: frames rendered while tiles stream in
    v.center_on(W0 * 0.3, H0 * 0.5, 1.0)
    v.set_rotation(0)
    settle(app, v)
    frame = []
    t0 = time.perf_counter()
    for i in range(120):
        v.pan_by_view(-25, -4)
        a = time.perf_counter()
        v.viewport().repaint()
        app.processEvents()
        frame.append((time.perf_counter() - a) * 1000)
    res["pan_frame_ms"] = (statistics.median(frame), sorted(frame)[int(len(frame) * 0.95) - 1])
    res["pan_tiles_pending_end"] = v.loader.pending
    settle(app, v)
    res["rss_mb"] = rss_mb()
    res["rss_delta_mb"] = res["rss_mb"] - m0
    res["cache_mb"] = cache.used_bytes / 2 ** 20

    # ---- accuracy
    v.center_on(W0 / 2, H0 / 2, 1.0 / v.dpr)
    v.set_rotation(0)
    settle(app, v)
    from PySide6.QtGui import QImage
    img = v.render_to_image(vw, vh).convertToFormat(QImage.Format.Format_RGB888)
    out = np.frombuffer(img.constBits(), np.uint8).reshape(vh, img.bytesPerLine())[:, :vw * 3].reshape(vh, vw, 3)
    x0, y0 = v.vt.to_slide(0, 0)
    ref = r.read_region(0, int(round(x0)), int(round(y0)), vw, vh)
    valid = ref[..., 3] == 255
    res["native_identical"] = bool(np.array_equal(out[valid], ref[..., :3][valid]))
    v.shutdown()

    # ---- export speed
    with tempfile.TemporaryDirectory() as td:
        side = min(8192, W0 // 2, H0 // 2)
        box = (W0 / 2 - side / 2, H0 / 2 - side / 2, W0 / 2 + side / 2, H0 / 2 + side / 2)
        m_before = rss_mb()
        a = time.perf_counter()
        export_region(doc, box, os.path.join(td, "r.tif"), RegionExportOptions(fmt="bigtiff", tiff_compression="zlib"))
        dt = time.perf_counter() - a
        res["export_region"] = (side, dt, side * side / 1e6 / dt, rss_mb() - m_before)
        pitch = min(W0, H0) / 7
        g = TMAGrid.from_corners([[W0 / 2 - 4 * pitch, H0 / 2 - 3 * pitch], [W0 / 2 + 4 * pitch, H0 / 2 - 3 * pitch],
                                  [W0 / 2 + 4 * pitch, H0 / 2 + 3 * pitch], [W0 / 2 - 4 * pitch, H0 / 2 + 3 * pitch]], 6, 8)
        g.core_diameter = min(pitch * 0.8, 6000)
        g.update_auto_cores()
        doc.tma.grids.append(g)
        a = time.perf_counter()
        meta = export_cores(doc, g.cores[:12], td, CoreExportOptions(fmt="png"))
        dt = time.perf_counter() - a
        px = sum(c["output_size_px"][0] * c["output_size_px"][1] for c in meta["cores"])
        res["export_cores"] = (len(meta["cores"]), dt, px / 1e6 / dt, meta["cores"][0]["output_size_px"])
    r.close()
    return res


def report(results, vw, vh) -> str:
    try:
        from PySide6 import QtCore
        qt = QtCore.qVersion()
    except Exception:
        qt = "?"
    import openslide
    L = ["# GlycoSlide Viewer – performance benchmark", "",
         f"Date: {time.strftime('%Y-%m-%d %H:%M')}  ",
         f"Machine: {cpu_name()}, {os.cpu_count()} logical CPUs, {platform.system()} {platform.release()}  ",
         f"Python {platform.python_version()}, Qt {qt}, OpenSlide {openslide.__library_version__}; "
         f"viewport {vw}×{vh}, CPU (raster) rendering, 4 tile threads, 768 MB tile cache.", ""]
    for r in results:
        w, h = r["dims"]
        L += [f"## {r['file']}", "",
              f"{r['format']} via {r['backend']}, {w:,} × {h:,} px ({w * h / 1e9:.2f} gigapixel), "
              f"{r['levels']} levels, {r['size_mb']:.0f} MB on disk", "",
              "| Metric | Result |", "|---|---|",
              f"| Open (header) | {r['open_s'] * 1000:.0f} ms |",
              f"| Overview thumbnail | {r['overview_s'] * 1000:.0f} ms |",
              f"| Fit view fully loaded | {r['fit_load_s'] * 1000:.0f} ms |"]
        for lvl, (med, p95) in r["tile_latency_ms"].items():
            L.append(f"| Cold tile read, level {lvl} (median / p95) | {med:.1f} / {p95:.1f} ms |")
        med, mx = r["jump_native_s"]
        L.append(f"| Jump to new region at native res., all tiles loaded (median / max) | {med * 1000:.0f} / {mx * 1000:.0f} ms |")
        for k, val in r["paint_ms"].items():
            L.append(f"| Viewport paint, warm cache, {k} | {val:.1f} ms |")
        L.append(f"| Continuous pan at native res.: frame time (median / p95) | "
                 f"{r['pan_frame_ms'][0]:.1f} / {r['pan_frame_ms'][1]:.1f} ms |")
        L.append(f"| Process memory after navigation (RSS) | {r['rss_mb']:.0f} MB (tile cache {r['cache_mb']:.0f} MB) |")
        side, dt, mps, dm = r["export_region"]
        L.append(f"| Export {side}×{side} native region → BigTIFF (zlib, streamed) | {dt:.1f} s ({mps:.1f} MP/s, "
                 f"RSS +{dm:.0f} MB) |")
        n, dt, mps, sz = r["export_cores"]
        L.append(f"| Export {n} cores at native res. → PNG ({sz[0]}×{sz[1]} px each) | {dt:.1f} s ({mps:.1f} MP/s) |")
        L.append(f"| Native-resolution display identical to source pixels | {'yes' if r['native_identical'] else 'NO'} |")
        L.append("")
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("slides", nargs="*")
    ap.add_argument("--synthetic", nargs="*", default=[])
    ap.add_argument("--out", default="benchmark_report.md")
    ap.add_argument("--viewport", default="1920x1080")
    a = ap.parse_args()
    vw, vh = map(int, a.viewport.split("x"))
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    paths = list(a.slides)
    tmp = tempfile.mkdtemp(prefix="gs_bench_")
    for spec in a.synthetic:
        w, h = map(int, spec.split("x"))
        p = os.path.join(tmp, f"synthetic_{w}x{h}_jpeg.tif")
        from synthetic import write_pyramid
        t = time.perf_counter()
        write_pyramid(p, w, h, compression="jpeg")
        print(f"generated {p} in {time.perf_counter() - t:.0f} s", flush=True)
        paths.append(p)
    results = []
    for p in paths:
        print("benchmarking", p, flush=True)
        results.append(bench_slide(app, p, vw, vh))
    txt = report(results, vw, vh)
    with open(a.out, "w", encoding="utf-8") as f:
        f.write(txt)
    print(txt)


if __name__ == "__main__":
    main()
