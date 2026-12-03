"""Dependency and environment diagnostics (also available as ``python -m glycoslide --diagnose``)."""
from __future__ import annotations

import importlib
import platform
import sys


def _ver(mod: str, attr: str = "__version__"):
    try:
        m = importlib.import_module(mod)
        return True, str(getattr(m, attr, "installed"))
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"


def run_diagnostics() -> list[tuple[str, bool, str]]:
    rows = [("Python", True, sys.version.split()[0] + f" ({platform.platform()})")]
    for name, mod in (("PySide6 / Qt", "PySide6"), ("NumPy", "numpy"), ("Pillow", "PIL"),
                      ("tifffile", "tifffile"), ("zarr", "zarr"), ("imagecodecs", "imagecodecs"),
                      ("OpenCV", "cv2"), ("openpyxl (Excel)", "openpyxl"), ("psutil", "psutil")):
        ok, v = _ver(mod)
        if mod == "PySide6" and ok:
            try:
                from PySide6 import QtCore
                v += f" / Qt {QtCore.qVersion()}"
            except Exception:
                pass
        rows.append((name, ok, v))
    try:
        import openslide
        rows.append(("OpenSlide (Python)", True, openslide.__version__))
        rows.append(("OpenSlide (library)", True, openslide.__library_version__))
    except Exception as exc:
        rows.append(("OpenSlide", False, f"{type(exc).__name__}: {exc} - MRXS/SVS/NDPI/SCN/BIF unavailable"))
    try:
        from PySide6.QtGui import QOffscreenSurface, QOpenGLContext
        from PySide6.QtWidgets import QApplication
        if QApplication.instance() is not None:
            ctx = QOpenGLContext()
            ok = ctx.create()
            surf = QOffscreenSurface()
            surf.create()
            if ok and ctx.makeCurrent(surf):
                f = ctx.functions()
                ren = f.glGetString(0x1F01) or "unknown"
                ver = f.glGetString(0x1F02) or ""
                ctx.doneCurrent()
                rows.append(("OpenGL", True, f"{ren} {ver}"))
            else:
                rows.append(("OpenGL", False, "no OpenGL context - CPU rendering will be used"))
    except Exception as exc:
        rows.append(("OpenGL", False, f"{exc} - CPU rendering will be used"))
    return rows


def diagnostics_text() -> str:
    return "\n".join(f"[{'OK ' if ok else 'ERR'}] {n}: {v}" for n, ok, v in run_diagnostics())
