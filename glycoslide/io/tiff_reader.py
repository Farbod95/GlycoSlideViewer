"""tifffile backend for TIFF, pyramidal TIFF, BigTIFF and OME-TIFF.

Region reads go through tifffile's Zarr store, which decodes only the tiles/strips
that intersect the requested region; the full image is never loaded.
Single-level (non-pyramidal) images get *virtual* downsampled levels computed on
demand from level 0 with area averaging (documented in the slide properties).
"""
from __future__ import annotations

import logging
import threading
import xml.etree.ElementTree as ET

import numpy as np

from .base import Calibration, SlideOpenError, SlideReader, pad_region, safe_float, to_rgba

log = logging.getLogger(__name__)

try:
    import tifffile  # type: ignore
    import zarr  # type: ignore
    TIFF_ERROR: str | None = None
except Exception as exc:  # pragma: no cover
    tifffile = None
    zarr = None
    TIFF_ERROR = f"{type(exc).__name__}: {exc}"

VIRTUAL_MAX_DS = 32      # coarsest virtual level for single-level images
_UNIT_TO_UM = {"m": 1e6, "mm": 1e3, "µm": 1.0, "um": 1.0, "nm": 1e-3, "cm": 1e4}


class TiffReader(SlideReader):
    backend_name = "tifffile"

    def __init__(self, path: str):
        super().__init__(path)
        if tifffile is None:
            raise SlideOpenError("tifffile/zarr are not available.", [f"Import error: {TIFF_ERROR}"])
        self._local = threading.local()
        self._all_handles: list = []
        self._handles_lock = threading.Lock()
        try:
            tif, arrays, series = self._open_handle()
        except SlideOpenError:
            raise
        except Exception as exc:
            raise SlideOpenError("The TIFF file could not be parsed.", [f"{type(exc).__name__}: {exc}"]) from exc

        self.format_name = "OME-TIFF" if tif.is_ome else ("BigTIFF" if tif.is_bigtiff else "TIFF")
        self._axes = series.axes
        self._native_levels = len(arrays)
        dims = []
        for a in arrays:
            h, w = self._hw(a.shape)
            dims.append((w, h))
        w0, h0 = dims[0]
        self.level_dimensions = list(dims)
        self.level_downsamples = [w0 / float(d[0]) for d in dims]
        if self._native_levels > 1:
            self.format_name = "Pyramidal " + self.format_name
        else:
            ds = 2
            while ds <= VIRTUAL_MAX_DS and max(w0, h0) / ds >= 256:
                self.level_dimensions.append((max(1, w0 // ds), max(1, h0 // ds)))
                self.level_downsamples.append(float(ds))
                ds *= 2
        page = tif.pages[0]
        self.properties = {"tiff.axes": series.axes, "tiff.dtype": str(series.dtype),
                           "tiff.shape": str(series.shape),
                           "tiff.compression": str(getattr(page.compression, "name", page.compression)),
                           "tiff.tiled": str(page.is_tiled),
                           "tiff.native_levels": str(self._native_levels)}
        if self._native_levels == 1 and len(self.level_dimensions) > 1:
            self.properties["glycoslide.virtual_levels"] = (
                "Downsampled levels computed on demand from level 0 by area averaging")
        desc = page.description or ""
        if desc:
            self.properties["tiff.ImageDescription"] = desc[:2000]
        try:
            icc = page.tags.get(34675)
            if icc is not None:
                self.icc_profile = bytes(icc.value)
        except Exception:
            pass
        self._read_calibration(tif, page)

    # ------------------------------------------------------------------ handles
    def _open_handle(self):
        h = getattr(self._local, "h", None)
        if h is not None:
            return h
        tif = tifffile.TiffFile(self.path)
        if not tif.series:
            tif.close()
            raise SlideOpenError("The TIFF file contains no image series.")
        series = max(tif.series, key=lambda s: int(np.prod(s.shape)))
        store = series.aszarr()
        z = zarr.open(store, mode="r")
        if hasattr(z, "shape"):
            arrays = [z]
        else:
            keys = sorted((k for k in z.array_keys()), key=lambda k: int(k) if str(k).isdigit() else 0)
            arrays = [z[k] for k in keys]
        h = (tif, arrays, series)
        self._local.h = h
        with self._handles_lock:
            self._all_handles.append(h)
        return h

    def _hw(self, shape) -> tuple[int, int]:
        ax = self._axes if hasattr(self, "_axes") else None
        if ax is None:
            return int(shape[0]), int(shape[1])
        return int(shape[ax.index("Y")]), int(shape[ax.index("X")])

    # ------------------------------------------------------------------ calibration
    def _read_calibration(self, tif, page) -> None:
        mx = my = None
        if tif.is_ome and tif.ome_metadata:
            try:
                root = ET.fromstring(tif.ome_metadata)
                for el in root.iter():
                    if el.tag.endswith("Pixels"):
                        px = safe_float(el.get("PhysicalSizeX"))
                        py = safe_float(el.get("PhysicalSizeY"))
                        fx = _UNIT_TO_UM.get(el.get("PhysicalSizeXUnit", "µm"), 1.0)
                        fy = _UNIT_TO_UM.get(el.get("PhysicalSizeYUnit", "µm"), 1.0)
                        if px and py:
                            mx, my = px * fx, py * fy
                        break
                for el in root.iter():
                    if el.tag.endswith("Objective"):
                        self.objective_power = safe_float(el.get("NominalMagnification"))
                        break
            except Exception as exc:
                log.debug("OME parse failed: %s", exc)
        desc = page.description or ""
        if mx is None and "MPP" in desc:  # Aperio-like description in a plain TIFF
            for part in desc.split("|"):
                k, _, v = part.partition("=")
                if k.strip() == "MPP":
                    mx = my = safe_float(v.strip())
                if k.strip() == "AppMag":
                    self.objective_power = safe_float(v.strip())
        if mx is None:
            try:
                unit = page.tags.get(296)  # ResolutionUnit: 2 inch, 3 cm
                xr = page.tags.get(282)
                yr = page.tags.get(283)
                if unit is not None and xr is not None and yr is not None and int(unit.value) in (2, 3):
                    xv = xr.value[0] / xr.value[1]
                    yv = yr.value[0] / yr.value[1]
                    per = 25400.0 if int(unit.value) == 2 else 10000.0
                    if xv > 0 and yv > 0:
                        cx, cy = per / xv, per / yv
                        # Ignore typical screen DPI values (72/96/300 dpi) which are not calibration.
                        if cx < 50 and cy < 50:
                            mx, my = cx, cy
            except Exception:
                pass
        if mx and my:
            self.calibration = Calibration(mx, my, "metadata")

    # ------------------------------------------------------------------ pixel access
    def _read_native(self, arr, x: int, y: int, w: int, h: int) -> np.ndarray:
        ax = self._axes
        sl = []
        for i, a in enumerate(ax):
            if a == "Y":
                sl.append(slice(y, y + h))
            elif a == "X":
                sl.append(slice(x, x + w))
            elif a in ("S", "C") and arr.shape[i] <= 4:
                sl.append(slice(None))
            else:
                sl.append(0)
        data = np.asarray(arr[tuple(sl)])
        kept = [a for a, s in zip(ax, sl) if isinstance(s, slice)]
        # bring to Y, X, (S|C)
        order = [kept.index("Y"), kept.index("X")] + [i for i, a in enumerate(kept) if a not in ("Y", "X")]
        data = np.transpose(data, order)
        return to_rgba(data)

    def _read_raw(self, level: int, x: int, y: int, w: int, h: int) -> np.ndarray:
        lw, lh = self.level_dimensions[level]
        out = np.zeros((h, w, 4), dtype=np.uint8)
        x0, y0 = max(0, x), max(0, y)
        x1, y1 = min(lw, x + w), min(lh, y + h)
        if x1 <= x0 or y1 <= y0:
            return out
        tif, arrays, _ = self._open_handle()
        if level < self._native_levels:
            data = self._read_native(arrays[level], x0, y0, x1 - x0, y1 - y0)
        else:
            import cv2
            ds = int(round(self.level_downsamples[level]))
            W0, H0 = self.level_dimensions[0]
            sx0, sy0 = x0 * ds, y0 * ds
            sx1, sy1 = min(W0, x1 * ds), min(H0, y1 * ds)
            full = self._read_native(arrays[0], sx0, sy0, sx1 - sx0, sy1 - sy0)
            data = cv2.resize(full, (x1 - x0, y1 - y0), interpolation=cv2.INTER_AREA)
        out[y0 - y:y0 - y + data.shape[0], x0 - x:x0 - x + data.shape[1]] = data
        return out

    def close(self) -> None:
        with self._handles_lock:
            for tif, _, _ in self._all_handles:
                try:
                    tif.close()
                except Exception:
                    pass
            self._all_handles.clear()


__all__ = ["TiffReader", "pad_region"]
