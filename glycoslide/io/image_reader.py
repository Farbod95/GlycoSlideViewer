"""Pillow backend for conventional images (PNG, JPEG, BMP).

These formats are not tiled, so the image is decoded once into memory and an
in-memory pyramid is built with area averaging.  A size limit protects against
decompression bombs and accidental loading of gigapixel files in these formats.
"""
from __future__ import annotations

import numpy as np

from .base import Calibration, SlideOpenError, SlideReader, to_rgba

MAX_PIXELS = 400_000_000


class ImageReader(SlideReader):
    backend_name = "Pillow"

    def __init__(self, path: str):
        super().__init__(path)
        try:
            from PIL import Image
            Image.MAX_IMAGE_PIXELS = MAX_PIXELS
            with Image.open(path) as im:
                self.format_name = im.format or "image"
                if im.width * im.height > MAX_PIXELS:
                    raise SlideOpenError(
                        f"Image is too large for an untiled format ({im.width}×{im.height}).",
                        ["Convert it to a tiled pyramidal TIFF for whole-slide navigation."])
                self.icc_profile = im.info.get("icc_profile") or None
                dpi = im.info.get("dpi")
                mode = im.mode
                if mode not in ("RGB", "RGBA", "L", "LA"):
                    im = im.convert("RGBA")
                arr = np.asarray(im)
        except SlideOpenError:
            raise
        except Exception as exc:
            raise SlideOpenError("The image could not be decoded.", [f"{type(exc).__name__}: {exc}"]) from exc
        import cv2
        base = to_rgba(arr)
        self._levels = [base]
        while max(self._levels[-1].shape[:2]) > 512:
            p = self._levels[-1]
            self._levels.append(cv2.resize(p, (max(1, p.shape[1] // 2), max(1, p.shape[0] // 2)),
                                           interpolation=cv2.INTER_AREA))
        h0, w0 = base.shape[:2]
        self.level_dimensions = [(l.shape[1], l.shape[0]) for l in self._levels]
        self.level_downsamples = [w0 / float(l.shape[1]) for l in self._levels]
        self.properties = {"image.mode": mode, "image.format": self.format_name}
        if dpi:
            self.properties["image.dpi"] = str(dpi)
            # DPI in conventional images is normally print resolution, not microscope
            # calibration, so it is NOT used as spatial calibration.

    def _read_raw(self, level: int, x: int, y: int, w: int, h: int) -> np.ndarray:
        src = self._levels[level]
        out = np.zeros((h, w, 4), dtype=np.uint8)
        lh, lw = src.shape[:2]
        x0, y0, x1, y1 = max(0, x), max(0, y), min(lw, x + w), min(lh, y + h)
        if x1 > x0 and y1 > y0:
            out[y0 - y:y1 - y, x0 - x:x1 - x] = src[y0:y1, x0:x1]
        return out


__all__ = ["ImageReader", "Calibration"]
