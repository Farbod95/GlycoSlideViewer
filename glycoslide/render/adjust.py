"""Non-destructive display adjustments.

Adjustments are applied to rendered pixels only (the on-screen frame, or an export copy
when the user explicitly chooses "adjusted colours"). The source file and the tile
cache always hold the original pixel values.

Pipeline, per RGB channel c with values x in [0, 1]:

    1. colour balance and exposure  x = x * gain_c * 2**exposure
    2. contrast and brightness      x = (x - 0.5) * contrast + 0.5 + brightness
    3. gamma                        x = clip(x, 0, 1) ** (1 / gamma)    (gamma > 1 brightens mid-tones)
    4. saturation                   out = luma + saturation * (rgb - luma)   (BT.601 luma)

Steps 1-3 form one 256-entry lookup table per channel. Step 4 is a weighted blend with
the grey image. Both run in OpenCV on uint8 data (a few ms per full-HD frame).
Alpha is never changed.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, fields

import numpy as np

RANGES = {  # name: (min, max, neutral, step, label)
    "brightness": (-0.5, 0.5, 0.0, 0.01, "Brightness"),
    "contrast": (0.2, 3.0, 1.0, 0.01, "Contrast"),
    "gamma": (0.2, 3.0, 1.0, 0.01, "Gamma"),
    "exposure": (-2.0, 2.0, 0.0, 0.05, "Exposure (EV)"),
    "saturation": (0.0, 3.0, 1.0, 0.01, "Saturation"),
    "red": (0.5, 1.5, 1.0, 0.01, "Red balance"),
    "green": (0.5, 1.5, 1.0, 0.01, "Green balance"),
    "blue": (0.5, 1.5, 1.0, 0.01, "Blue balance"),
}


@dataclass
class Adjustments:
    brightness: float = 0.0
    contrast: float = 1.0
    gamma: float = 1.0
    exposure: float = 0.0
    saturation: float = 1.0
    red: float = 1.0
    green: float = 1.0
    blue: float = 1.0
    enabled: bool = True

    # ------------------------------------------------------------------ state
    def params(self) -> dict:
        return {f.name: getattr(self, f.name) for f in fields(self) if f.name != "enabled"}

    def is_neutral(self) -> bool:
        return all(abs(v - RANGES[k][2]) < 1e-9 for k, v in self.params().items())

    @property
    def active(self) -> bool:
        return self.enabled and not self.is_neutral()

    def reset(self) -> None:
        for k, (_, _, neutral, _, _) in RANGES.items():
            setattr(self, k, neutral)
        self.enabled = True

    def copy(self) -> "Adjustments":
        return Adjustments(**asdict(self))

    def key(self) -> tuple:
        return tuple(round(v, 6) for v in self.params().values()) + (self.enabled,)

    def describe(self) -> str:
        if self.is_neutral():
            return "none (original colours)"
        changed = [f"{RANGES[k][4].lower()} {v:g}" for k, v in self.params().items()
                   if abs(v - RANGES[k][2]) > 1e-9]
        return ", ".join(changed)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict | None) -> "Adjustments":
        a = cls()
        for k, v in (d or {}).items():
            if hasattr(a, k):
                setattr(a, k, bool(v) if k == "enabled" else float(v))
        for k, (lo, hi, *_rest) in RANGES.items():
            setattr(a, k, min(max(getattr(a, k), lo), hi))
        return a

    # ------------------------------------------------------------------ processing
    def lut(self) -> np.ndarray:
        """(256, 3) uint8 lookup table for steps 1-3."""
        x = np.arange(256, dtype=np.float64)[:, None] / 255.0
        gains = np.array([[self.red, self.green, self.blue]]) * (2.0 ** self.exposure)
        y = x * gains
        y = (y - 0.5) * self.contrast + 0.5 + self.brightness
        y = np.clip(y, 0.0, 1.0) ** (1.0 / max(self.gamma, 1e-3))
        return np.clip(np.round(y * 255.0), 0, 255).astype(np.uint8)

    def apply(self, rgba: np.ndarray, out: np.ndarray | None = None) -> np.ndarray:
        """Apply to an RGBA or RGB uint8 array. Returns a new array unless *out* is given."""
        import cv2
        if not self.active:
            if out is not None:
                np.copyto(out, rgba)
                return out
            return rgba
        ch = rgba.shape[2]
        lut = self._lut_cached(ch)
        res = cv2.LUT(np.ascontiguousarray(rgba), lut, dst=out)
        if abs(self.saturation - 1.0) > 1e-9:
            s = float(self.saturation)
            if ch == 4:
                grey = cv2.cvtColor(res, cv2.COLOR_RGBA2GRAY)
                g = cv2.merge([grey, grey, grey, res[..., 3]])   # same alpha: s*a + (1-s)*a == a
            else:
                g = cv2.cvtColor(cv2.cvtColor(res, cv2.COLOR_RGB2GRAY), cv2.COLOR_GRAY2RGB)
            # out = grey + s * (res - grey); addWeighted saturates to [0, 255]
            res = cv2.addWeighted(res, s, g, 1.0 - s, 0.0, dst=res)
        return res

    def _lut_cached(self, ch: int) -> np.ndarray:
        k = (self.key(), ch)
        c = getattr(self, "_lut_cache", None)
        if c is not None and c[0] == k:
            return c[1]
        lut = np.empty((1, 256, ch), np.uint8)
        lut[0, :, :3] = self.lut()
        if ch == 4:
            lut[0, :, 3] = np.arange(256, dtype=np.uint8)
        object.__setattr__(self, "_lut_cache", (k, lut))
        return lut

PRESETS: dict[str, dict] = {
    "Original (no adjustment)": {},
    # Faint chromogen (e.g. weak DAB or weak lectin/glycan staining) on a light background.
    # Contrast around mid-grey alone would clip the near-white range where weak stain lives,
    # so exposure is lowered first: the background stays just below white, and the colour
    # difference between pale stain and background roughly doubles (1.7-2.0x on test colours,
    # see tests/test_adjust.py). Dark structures (nuclei) are compressed. Display only.
    "Weak stain": {"exposure": -0.3, "contrast": 1.8, "gamma": 0.8, "saturation": 1.6},
    # Stronger version (2.3-2.8x); the background becomes light grey and dark detail is lost.
    "Weak stain (strong)": {"exposure": -0.5, "contrast": 2.4, "gamma": 0.65, "saturation": 2.0},
    "Pale / faded H&E": {"contrast": 1.25, "gamma": 0.85, "saturation": 1.5},
    "High contrast": {"contrast": 1.6, "saturation": 1.2},
    "Greyscale": {"saturation": 0.0},
}


def preset(name: str) -> Adjustments:
    a = Adjustments()
    for k, v in PRESETS.get(name, {}).items():
        setattr(a, k, v)
    return a
