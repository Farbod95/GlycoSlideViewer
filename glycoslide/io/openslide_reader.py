"""OpenSlide backend (MRXS, SVS, NDPI, SCN, VMS/VMU, BIF, generic tiled TIFF...)."""
from __future__ import annotations

import logging

import numpy as np

from .base import Calibration, SlideOpenError, SlideReader, safe_float

log = logging.getLogger(__name__)

try:  # openslide-bin provides the native library on Windows/Linux/macOS wheels
    import openslide  # type: ignore
    OPENSLIDE_ERROR: str | None = None
except Exception as exc:  # pragma: no cover - environment dependent
    openslide = None
    OPENSLIDE_ERROR = f"{type(exc).__name__}: {exc}"


FORMAT_NAMES = {
    "mirax": "MRXS (3DHISTECH)",
    "aperio": "SVS (Aperio)",
    "hamamatsu": "NDPI/VMS/VMU (Hamamatsu)",
    "leica": "SCN (Leica)",
    "ventana": "BIF (Ventana/Roche)",
    "philips": "Philips TIFF",
    "generic-tiff": "Tiled TIFF",
    "sakura": "SVSlide (Sakura)",
    "dicom": "DICOM WSI",
    "zeiss": "CZI (Zeiss)",
}


def openslide_available() -> bool:
    return openslide is not None


def detect_vendor(path: str) -> str | None:
    if openslide is None:
        return None
    try:
        return openslide.OpenSlide.detect_format(path)
    except Exception:
        return None


class OpenSlideReader(SlideReader):
    backend_name = "OpenSlide"

    def __init__(self, path: str):
        super().__init__(path)
        if openslide is None:
            raise SlideOpenError("The OpenSlide library is not available.",
                                 [f"Import error: {OPENSLIDE_ERROR}",
                                  "Install it with:  pip install openslide-python openslide-bin"])
        try:
            self._slide = openslide.OpenSlide(path)
        except openslide.OpenSlideUnsupportedFormatError as exc:
            raise SlideOpenError("OpenSlide does not recognise this file format.", [str(exc)]) from exc
        except Exception as exc:
            raise SlideOpenError("OpenSlide could not open the file.", [f"{type(exc).__name__}: {exc}"]) from exc

        s = self._slide
        vendor = s.properties.get("openslide.vendor", "unknown")
        self.vendor = vendor
        self.format_name = FORMAT_NAMES.get(vendor, vendor)
        self.level_dimensions = [tuple(int(v) for v in d) for d in s.level_dimensions]
        self.level_downsamples = [float(d) for d in s.level_downsamples]
        self.properties = {str(k): str(v) for k, v in s.properties.items()}
        mx = safe_float(self.properties.get("openslide.mpp-x"))
        my = safe_float(self.properties.get("openslide.mpp-y"))
        if mx and my:
            self.calibration = Calibration(mx, my, "metadata")
        self.objective_power = safe_float(self.properties.get("openslide.objective-power"))
        bx = self.properties.get("openslide.bounds-x")
        if bx is not None:
            try:
                self.bounds = (int(bx), int(self.properties["openslide.bounds-y"]),
                               int(self.properties["openslide.bounds-width"]),
                               int(self.properties["openslide.bounds-height"]))
            except (KeyError, ValueError):
                self.bounds = None
        try:
            prof = s.color_profile  # openslide-python >= 1.3
            if prof is not None:
                self.icc_profile = prof.tobytes()
        except Exception:
            self.icc_profile = None
        # Fail early if the first tile cannot be decoded (e.g. unsupported compression).
        try:
            lvl = self.level_count - 1
            s.read_region((0, 0), lvl, (1, 1))
        except Exception as exc:
            raise SlideOpenError("The slide header was read but pixel data could not be decoded.",
                                 [f"{type(exc).__name__}: {exc}",
                                  "Possible causes: unsupported compression, corrupted or missing data files."]) from exc

    def associated_image_names(self) -> list[str]:
        return list(self._slide.associated_images.keys())

    def associated_image(self, name: str) -> np.ndarray | None:
        img = self._slide.associated_images.get(name)
        if img is None:
            return None
        return np.asarray(img.convert("RGBA"))

    def _read_raw(self, level: int, x: int, y: int, w: int, h: int) -> np.ndarray:
        ds = self.level_downsamples[level]
        x0 = int(round(x * ds))
        y0 = int(round(y * ds))
        img = self._slide.read_region((x0, y0), level, (int(w), int(h)))
        return np.asarray(img)  # RGBA, straight alpha, alpha=0 where no data

    def close(self) -> None:
        try:
            self._slide.close()
        except Exception:
            pass
