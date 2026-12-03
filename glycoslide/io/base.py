"""Abstract slide-reader interface shared by all image backends."""
from __future__ import annotations

import io
import logging
import math
import threading
from dataclasses import dataclass

import numpy as np

log = logging.getLogger(__name__)


class SlideOpenError(Exception):
    """Raised when a slide cannot be opened. ``details`` holds diagnostic lines."""

    def __init__(self, message: str, details: list[str] | None = None):
        super().__init__(message)
        self.details = details or []

    def full_text(self) -> str:
        if not self.details:
            return str(self)
        return str(self) + "\n\n" + "\n".join(f"• {d}" for d in self.details)


@dataclass
class Calibration:
    mpp_x: float | None = None          # micrometres per level-0 pixel
    mpp_y: float | None = None
    source: str = "none"                # "metadata", "manual" or "none"

    @property
    def valid(self) -> bool:
        return bool(self.mpp_x and self.mpp_y and self.mpp_x > 0 and self.mpp_y > 0)

    @property
    def mpp(self) -> float | None:
        if not self.valid:
            return None
        return (self.mpp_x + self.mpp_y) / 2.0


class SlideReader:
    """Read-only access to a multiresolution image.

    Coordinates passed to :meth:`read_region` are *level* coordinates.  All readers
    return RGBA uint8 arrays of shape (h, w, 4) with straight (non-premultiplied)
    alpha; pixels outside the image or without scanned data have alpha 0.
    Implementations must be safe to call from several threads concurrently.
    """

    format_name: str = "unknown"
    backend_name: str = "unknown"

    def __init__(self, path: str):
        self.path = path
        self.level_dimensions: list[tuple[int, int]] = []
        self.level_downsamples: list[float] = []
        self.properties: dict[str, str] = {}
        self.calibration = Calibration()
        self.objective_power: float | None = None
        self.icc_profile: bytes | None = None
        self.bounds: tuple[int, int, int, int] | None = None  # x, y, w, h of scanned area
        self._icc_transform = None
        self._icc_lock = threading.Lock()
        self.apply_icc = True

    # ------------------------------------------------------------------ basics
    @property
    def dimensions(self) -> tuple[int, int]:
        return self.level_dimensions[0]

    @property
    def level_count(self) -> int:
        return len(self.level_dimensions)

    def associated_image_names(self) -> list[str]:
        return []

    def associated_image(self, name: str) -> np.ndarray | None:
        return None

    def read_region(self, level: int, x: int, y: int, w: int, h: int,
                    colour_managed: bool | None = None) -> np.ndarray:
        """Read a region in *level* coordinates. ``colour_managed`` (default: the
        reader's ``apply_icc`` setting) converts embedded-ICC colours to sRGB."""
        arr = self._read_raw(level, int(x), int(y), int(w), int(h))
        cm = self.apply_icc if colour_managed is None else colour_managed
        if cm and self.icc_profile:
            arr = self.colour_transform_rgba(arr)
        return arr

    def _read_raw(self, level: int, x: int, y: int, w: int, h: int) -> np.ndarray:
        raise NotImplementedError

    def close(self) -> None:
        pass

    # ------------------------------------------------------------------ helpers
    def best_level_for_downsample(self, ds: float) -> int:
        """Largest level whose downsample does not exceed *ds* (never upsample a
        coarser level when a finer one would be needed)."""
        best = 0
        for i, d in enumerate(self.level_downsamples):
            if d <= ds * 1.001:
                best = i
        return best

    def thumbnail(self, max_size: int = 1024) -> np.ndarray:
        """Low-resolution RGBA overview of the whole slide."""
        w0, h0 = self.dimensions
        target_ds = max(w0, h0) / float(max_size)
        lvl = self.best_level_for_downsample(target_ds)
        lw, lh = self.level_dimensions[lvl]
        if lw * lh > 64_000_000:
            raise SlideOpenError("Slide has no sufficiently small pyramid level for an overview.")
        arr = self.read_region(lvl, 0, 0, lw, lh)
        scale = min(1.0, max_size / max(lw, lh))
        if scale < 1.0:
            import cv2
            nw, nh = max(1, int(round(lw * scale))), max(1, int(round(lh * scale)))
            arr = cv2.resize(arr, (nw, nh), interpolation=cv2.INTER_AREA)
        return arr

    # ------------------------------------------------------------------ colour management
    def colour_transform_rgba(self, arr: np.ndarray) -> np.ndarray:
        """Apply the embedded ICC profile (to sRGB) if present and enabled."""
        if not self.icc_profile:
            return arr
        try:
            from PIL import Image, ImageCms
            with self._icc_lock:
                if self._icc_transform is None:
                    src = ImageCms.ImageCmsProfile(io.BytesIO(self.icc_profile))
                    dst = ImageCms.createProfile("sRGB")
                    self._icc_transform = ImageCms.buildTransform(
                        src, dst, "RGBA", "RGBA", renderingIntent=ImageCms.Intent.PERCEPTUAL)
                tr = self._icc_transform
            img = Image.fromarray(np.ascontiguousarray(arr), "RGBA")
            out = ImageCms.applyTransform(img, tr)
            return np.asarray(out)
        except Exception as exc:  # pragma: no cover - depends on profile
            log.warning("ICC transform failed, disabling colour management for %s: %s", self.path, exc)
            self.apply_icc = False
            return arr

    def describe(self) -> dict[str, str]:
        w, h = self.dimensions
        d = {
            "File": self.path,
            "Format": self.format_name,
            "Backend": self.backend_name,
            "Dimensions (level 0)": f"{w} × {h} px",
            "Pyramid levels": str(self.level_count),
            "Downsamples": ", ".join(f"{x:g}" for x in self.level_downsamples),
            "µm/px": (f"{self.calibration.mpp_x:.4f} × {self.calibration.mpp_y:.4f} ({self.calibration.source})"
                      if self.calibration.valid else "not available (uncalibrated)"),
            "Scanner objective": f"{self.objective_power:g}×" if self.objective_power else "unknown",
            "Embedded ICC profile": "yes" if self.icc_profile else "no",
        }
        return d


def pad_region(arr: np.ndarray, w: int, h: int) -> np.ndarray:
    """Pad an RGBA array to (h, w) with transparent pixels."""
    if arr.shape[0] == h and arr.shape[1] == w:
        return arr
    out = np.zeros((h, w, 4), dtype=np.uint8)
    hh, ww = min(h, arr.shape[0]), min(w, arr.shape[1])
    out[:hh, :ww] = arr[:hh, :ww]
    return out


def to_rgba(arr: np.ndarray) -> np.ndarray:
    """Convert grey/RGB/RGBA arrays (uint8 or other dtypes) to RGBA uint8."""
    a = np.asarray(arr)
    if a.dtype != np.uint8:
        a = a.astype(np.float64)
        if a.size:
            hi = float(np.percentile(a, 99.9)) if a.max() > 255 else 255.0
            hi = hi if hi > 0 else 1.0
        else:
            hi = 1.0
        a = np.clip(a / hi * 255.0, 0, 255).astype(np.uint8)
    if a.ndim == 2:
        a = np.stack([a, a, a, np.full_like(a, 255)], axis=-1)
    elif a.ndim == 3 and a.shape[2] == 1:
        a = np.concatenate([a, a, a, np.full_like(a, 255)], axis=-1)
    elif a.ndim == 3 and a.shape[2] == 2:   # grey + alpha
        g = a[..., :1]
        a = np.concatenate([g, g, g, a[..., 1:2]], axis=-1)
    elif a.ndim == 3 and a.shape[2] == 3:
        a = np.concatenate([a, np.full(a.shape[:2] + (1,), 255, np.uint8)], axis=-1)
    elif a.ndim == 3 and a.shape[2] > 4:
        a = np.concatenate([a[..., :3], np.full(a.shape[:2] + (1,), 255, np.uint8)], axis=-1)
    return np.ascontiguousarray(a)


def safe_float(v) -> float | None:
    try:
        f = float(v)
        if math.isfinite(f) and f > 0:
            return f
    except (TypeError, ValueError):
        pass
    return None
