"""Configurable TMA core naming conventions."""
from __future__ import annotations

from dataclasses import asdict, dataclass


def alpha_label(i: int) -> str:
    """0 -> A, 25 -> Z, 26 -> AA (spreadsheet style)."""
    s = ""
    i += 1
    while i > 0:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


@dataclass
class NamingScheme:
    template: str = "{row}{col}"       # placeholders: {grid} {slide} {row} {col} {index}
    row_style: str = "alpha"           # "alpha" | "numeric"
    col_style: str = "numeric"         # "alpha" | "numeric"
    reverse_rows: bool = False         # numbering origin at the bottom
    reverse_cols: bool = False         # numbering origin at the right
    zero_pad: int = 0                  # pad numeric labels to this width
    start: int = 1                     # first numeric label (0 or 1)

    ORIGINS = ("top-left", "top-right", "bottom-left", "bottom-right")

    @property
    def origin(self) -> str:
        return {(False, False): "top-left", (False, True): "top-right",
                (True, False): "bottom-left", (True, True): "bottom-right"}[(self.reverse_rows, self.reverse_cols)]

    @origin.setter
    def origin(self, value: str) -> None:
        self.reverse_rows = value.startswith("bottom")
        self.reverse_cols = value.endswith("right")

    def _fmt(self, i: int, style: str) -> str:
        if style == "alpha":
            return alpha_label(i)
        n = i + self.start
        return str(n).zfill(self.zero_pad) if self.zero_pad else str(n)

    def row_label(self, r: int, rows: int) -> str:
        return self._fmt(rows - 1 - r if self.reverse_rows else r, self.row_style)

    def col_label(self, c: int, cols: int) -> str:
        return self._fmt(cols - 1 - c if self.reverse_cols else c, self.col_style)

    def core_label(self, r: int, c: int, rows: int, cols: int, grid: str = "", slide: str = "") -> str:
        rr = rows - 1 - r if self.reverse_rows else r
        cc = cols - 1 - c if self.reverse_cols else c
        index = rr * cols + cc + self.start
        idx = str(index).zfill(self.zero_pad) if self.zero_pad else str(index)
        try:
            return self.template.format(grid=grid, slide=slide, row=self.row_label(r, rows),
                                        col=self.col_label(c, cols), index=idx)
        except (KeyError, IndexError, ValueError):
            return f"{self.row_label(r, rows)}{self.col_label(c, cols)}"

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict | None) -> "NamingScheme":
        n = cls()
        for k, v in (d or {}).items():
            if hasattr(n, k) and k != "ORIGINS":
                setattr(n, k, v)
        return n
