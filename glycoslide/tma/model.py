"""Tissue-microarray grid and core data model.

Three distinct concepts are kept separate throughout:

1. **Expected grid position** - the grid cell (a quadrilateral computed from the
   grid frame and its row/column lines).
2. **Actual tissue boundary** - the core region (ellipse, rectangle or polygon,
   minus any excluded fragments) that the user places or corrects.
3. **Tissue suitable for quantitative analysis** - a core whose status is "ok",
   that is not excluded and that has been approved in review.

All coordinates are level-0 slide pixels.

Grid geometry: the frame is a quadrilateral (TL, TR, BR, BL), mapped from the unit
square by bilinear interpolation, so rotated, skewed and keystoned arrays are
supported.  Column boundaries are lines in (u, v) space from (u_top, 0) to
(u_bottom, 1); row boundaries go from (0, v_left) to (1, v_right).  Each boundary
end point is independently adjustable, which gives non-uniform spacing and
individually tilted lines.
"""
from __future__ import annotations

import copy
import math
import uuid
from dataclasses import dataclass, field

import numpy as np

from ..core.geometry import (ellipse_polygon, point_in_polygon, polygon_area, polygon_perimeter,
                             rect_polygon)
from .naming import NamingScheme

CORE_STATUSES = ("ok", "missing", "damaged", "folded", "insufficient")
STATUS_LABELS = {"ok": "OK", "missing": "Missing", "damaged": "Damaged", "folded": "Folded",
                 "insufficient": "Insufficient tissue"}
REVIEW_STATES = ("unreviewed", "approved", "flagged")
SHAPES = ("ellipse", "rect", "polygon")
GRID_COLORS = ["#00b4ff", "#ff9f1a", "#3ddc84", "#ff4d8d", "#b388ff", "#ffd400", "#00e5d4", "#ff6e40"]


def new_id() -> str:
    return uuid.uuid4().hex[:12]


# ===================================================================================== Core
@dataclass
class Core:
    uid: str = field(default_factory=new_id)
    grid_id: str | None = None
    row: int | None = None
    col: int | None = None
    label: str = ""
    label_custom: bool = False
    shape: str = "ellipse"
    cx: float = 0.0
    cy: float = 0.0
    rx: float = 100.0
    ry: float = 100.0
    angle: float = 0.0
    points: list = field(default_factory=list)          # polygon vertices [[x, y], ...]
    exclusions: list = field(default_factory=list)      # list of polygons removed from the core
    modified: bool = False                              # user-corrected: no longer follows the cell
    status: str = "ok"
    excluded: bool = False
    review: str = "unreviewed"
    patient_id: str = ""
    tissue_type: str = ""
    condition: str = ""
    comment: str = ""
    tissue_area_px: float | None = None                 # measured tissue area (None = not measured)

    # ---------------------------------------------------------------- geometry
    def polygon(self, n: int = 72) -> np.ndarray:
        if self.shape == "polygon" and len(self.points) >= 3:
            return np.asarray(self.points, dtype=float)
        if self.shape == "rect":
            return rect_polygon(self.cx, self.cy, self.rx, self.ry, self.angle)
        return ellipse_polygon(self.cx, self.cy, self.rx, self.ry, self.angle, n)

    def centroid(self) -> tuple[float, float]:
        if self.shape == "polygon" and len(self.points) >= 3:
            p = np.asarray(self.points, float)
            return float(p[:, 0].mean()), float(p[:, 1].mean())
        return self.cx, self.cy

    def bbox(self) -> tuple[float, float, float, float]:
        p = self.polygon()
        return float(p[:, 0].min()), float(p[:, 1].min()), float(p[:, 0].max()), float(p[:, 1].max())

    def contains(self, x: float, y: float) -> bool:
        return point_in_polygon(x, y, self.polygon(48))

    def boundary_area_px(self) -> float:
        a = polygon_area(self.polygon(180))
        for ex in self.exclusions:
            a -= polygon_area(ex)
        return max(0.0, a)

    def boundary_perimeter_px(self) -> float:
        return polygon_perimeter(self.polygon(180))

    def size_px(self) -> tuple[float, float]:
        if self.shape in ("ellipse", "rect"):
            return 2 * self.rx, 2 * self.ry
        x0, y0, x1, y1 = self.bbox()
        return x1 - x0, y1 - y0

    def translate(self, dx: float, dy: float) -> None:
        self.cx += dx
        self.cy += dy
        self.points = [[p[0] + dx, p[1] + dy] for p in self.points]
        self.exclusions = [[[p[0] + dx, p[1] + dy] for p in ex] for ex in self.exclusions]

    def apply_affine(self, A: np.ndarray) -> None:
        """Apply a 2x3 affine matrix to the core geometry."""
        def tf(p):
            return [A[0, 0] * p[0] + A[0, 1] * p[1] + A[0, 2], A[1, 0] * p[0] + A[1, 1] * p[1] + A[1, 2]]
        self.cx, self.cy = tf((self.cx, self.cy))
        self.points = [tf(p) for p in self.points]
        self.exclusions = [[tf(p) for p in ex] for ex in self.exclusions]
        rot = math.degrees(math.atan2(A[1, 0], A[0, 0]))
        sx = math.hypot(A[0, 0], A[1, 0])
        sy = math.hypot(A[0, 1], A[1, 1])
        self.angle = (self.angle + rot) % 360.0
        if abs(sx - sy) < 1e-9:   # similarity: scale radii exactly
            self.rx *= sx
            self.ry *= sy

    def to_polygon_shape(self) -> None:
        if self.shape != "polygon":
            self.points = self.polygon(48).tolist()
            self.shape = "polygon"

    # ---------------------------------------------------------------- status
    @property
    def suitable_for_analysis(self) -> bool:
        return self.status == "ok" and not self.excluded and self.review == "approved"

    def analysis_status(self) -> str:
        if self.excluded:
            return "Excluded"
        if self.status != "ok":
            return f"Not suitable ({STATUS_LABELS.get(self.status, self.status)})"
        if self.review == "approved":
            return "Suitable"
        if self.review == "flagged":
            return "Flagged for review"
        return "Pending review"

    # ---------------------------------------------------------------- serialisation
    def to_dict(self) -> dict:
        d = dict(self.__dict__)
        d["points"] = [[float(a), float(b)] for a, b in self.points]
        d["exclusions"] = [[[float(a), float(b)] for a, b in ex] for ex in self.exclusions]
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Core":
        c = cls()
        for k, v in d.items():
            if hasattr(c, k):
                setattr(c, k, v)
        c.points = [list(map(float, p)) for p in c.points]
        c.exclusions = [[list(map(float, p)) for p in ex] for ex in c.exclusions]
        return c


# ===================================================================================== Grid
@dataclass
class TMAGrid:
    uid: str = field(default_factory=new_id)
    name: str = "TMA1"
    color: str = GRID_COLORS[0]
    rows: int = 1
    cols: int = 1
    corners: list = field(default_factory=lambda: [[0, 0], [100, 0], [100, 100], [0, 100]])  # TL TR BR BL
    col_lines: list = field(default_factory=list)   # [[u_top, u_bottom], ...]  len = cols + 1
    row_lines: list = field(default_factory=list)   # [[v_left, v_right], ...]  len = rows + 1
    core_diameter: float | None = None              # level-0 px; None = automatic (80 % of pitch)
    locked: bool = False
    visible: bool = True
    naming: NamingScheme = field(default_factory=NamingScheme)
    cores: list = field(default_factory=list)

    # ---------------------------------------------------------------- construction
    @classmethod
    def from_corners(cls, corners, rows: int, cols: int, **kw) -> "TMAGrid":
        g = cls(rows=int(rows), cols=int(cols), corners=[list(map(float, p)) for p in corners], **kw)
        g.reset_lines_uniform()
        g.rebuild_cores()
        return g

    def reset_lines_uniform(self) -> None:
        self.col_lines = [[c / self.cols, c / self.cols] for c in range(self.cols + 1)]
        self.row_lines = [[r / self.rows, r / self.rows] for r in range(self.rows + 1)]

    # ---------------------------------------------------------------- mapping
    def _C(self) -> np.ndarray:
        return np.asarray(self.corners, dtype=float)

    def uv_to_xy(self, u: float, v: float) -> tuple[float, float]:
        tl, tr, br, bl = self._C()
        p = (1 - u) * (1 - v) * tl + u * (1 - v) * tr + u * v * br + (1 - u) * v * bl
        return float(p[0]), float(p[1])

    def uv_to_xy_array(self, uv: np.ndarray) -> np.ndarray:
        tl, tr, br, bl = self._C()
        u = uv[:, 0:1]
        v = uv[:, 1:2]
        return (1 - u) * (1 - v) * tl + u * (1 - v) * tr + u * v * br + (1 - u) * v * bl

    def xy_to_uv(self, x: float, y: float) -> tuple[float, float]:
        """Inverse bilinear mapping by Newton iteration (exact for parallelograms)."""
        tl, tr, br, bl = self._C()
        target = np.array([x, y], float)
        u, v = 0.5, 0.5
        for _ in range(30):
            p = (1 - u) * (1 - v) * tl + u * (1 - v) * tr + u * v * br + (1 - u) * v * bl
            du = (1 - v) * (tr - tl) + v * (br - bl)
            dv = (1 - u) * (bl - tl) + u * (br - tr)
            J = np.stack([du, dv], axis=1)
            try:
                step = np.linalg.solve(J, target - p)
            except np.linalg.LinAlgError:
                break
            u += step[0]
            v += step[1]
            if abs(step[0]) + abs(step[1]) < 1e-12:
                break
        return float(u), float(v)

    @staticmethod
    def _intersect(col_line, row_line) -> tuple[float, float]:
        ut, ub = col_line
        vl, vr = row_line
        du, dv = ub - ut, vr - vl
        den = 1.0 - du * dv
        u = (ut + du * vl) / den if abs(den) > 1e-12 else ut
        v = vl + dv * u
        return u, v

    def node_uv(self, r: int, c: int) -> tuple[float, float]:
        """(u, v) of the intersection of row boundary r and column boundary c."""
        return self._intersect(self.col_lines[c], self.row_lines[r])

    def cell_quad(self, r: int, c: int) -> np.ndarray:
        uv = np.array([self.node_uv(r, c), self.node_uv(r, c + 1),
                       self.node_uv(r + 1, c + 1), self.node_uv(r + 1, c)])
        return self.uv_to_xy_array(uv)

    def cell_polygon(self, r: int, c: int, n: int = 6) -> np.ndarray:
        """Cell outline with edges sampled (edges may be slightly curved under keystone)."""
        nodes = [self.node_uv(r, c), self.node_uv(r, c + 1), self.node_uv(r + 1, c + 1), self.node_uv(r + 1, c)]
        pts = []
        for i in range(4):
            a, b = np.array(nodes[i]), np.array(nodes[(i + 1) % 4])
            for t in np.linspace(0, 1, n, endpoint=False):
                pts.append(a + (b - a) * t)
        return self.uv_to_xy_array(np.array(pts))

    def cell_center(self, r: int, c: int) -> tuple[float, float]:
        q = self.cell_quad(r, c)
        return float(q[:, 0].mean()), float(q[:, 1].mean())

    def col_line_xy(self, c: int, n: int = 16) -> np.ndarray:
        ut, ub = self.col_lines[c]
        v = np.linspace(0.0, 1.0, n)
        uv = np.stack([ut + (ub - ut) * v, v], axis=1)
        return self.uv_to_xy_array(uv)

    def row_line_xy(self, r: int, n: int = 16) -> np.ndarray:
        vl, vr = self.row_lines[r]
        u = np.linspace(0, 1, n)
        uv = np.stack([u, vl + (vr - vl) * u], axis=1)
        return self.uv_to_xy_array(uv)

    def frame_polygon(self) -> np.ndarray:
        return self._C()

    def center(self) -> tuple[float, float]:
        return self.uv_to_xy(0.5, 0.5)

    @property
    def angle(self) -> float:
        tl, tr = self._C()[0], self._C()[1]
        return math.degrees(math.atan2(tr[1] - tl[1], tr[0] - tl[0]))

    @property
    def width(self) -> float:
        c = self._C()
        return float((np.linalg.norm(c[1] - c[0]) + np.linalg.norm(c[2] - c[3])) / 2)

    @property
    def height(self) -> float:
        c = self._C()
        return float((np.linalg.norm(c[3] - c[0]) + np.linalg.norm(c[2] - c[1])) / 2)

    def pitch(self) -> tuple[float, float]:
        return self.width / max(1, self.cols), self.height / max(1, self.rows)

    def contains(self, x: float, y: float) -> bool:
        return point_in_polygon(x, y, self._C())

    def cell_at(self, x: float, y: float) -> tuple[int, int] | None:
        for r in range(self.rows):
            for c in range(self.cols):
                if point_in_polygon(x, y, self.cell_quad(r, c)):
                    return r, c
        return None

    # ---------------------------------------------------------------- cores
    def effective_core_diameter(self) -> float:
        if self.core_diameter and self.core_diameter > 0:
            return float(self.core_diameter)
        pw, ph = self.pitch()
        return 0.8 * min(pw, ph)

    def auto_core_geometry(self, r: int, c: int) -> tuple[float, float, float, float, float]:
        cx, cy = self.cell_center(r, c)
        d = self.effective_core_diameter()
        return cx, cy, d / 2.0, d / 2.0, self.angle % 360.0

    def core_for_cell(self, r: int, c: int) -> list:
        return [k for k in self.cores if k.row == r and k.col == c]

    def rebuild_cores(self, slide_name: str = "") -> None:
        """Ensure one core per cell exists; keep existing cores (and their metadata)."""
        keep = [k for k in self.cores if k.row is not None and k.row < self.rows and k.col is not None
                and k.col < self.cols]
        dropped = [k for k in self.cores if k not in keep]
        self.cores = keep + [k for k in dropped if k.modified and k.row is None]
        have = {(k.row, k.col) for k in self.cores}
        for r in range(self.rows):
            for c in range(self.cols):
                if (r, c) not in have:
                    self.cores.append(Core(grid_id=self.uid, row=r, col=c))
        for k in self.cores:
            k.grid_id = self.uid
        self.update_auto_cores()
        self.relabel(slide_name)
        self.sort_cores()

    def sort_cores(self) -> None:
        self.cores.sort(key=lambda k: (k.row if k.row is not None else 1e9, k.col if k.col is not None else 1e9))

    def update_auto_cores(self, old_centers: dict | None = None) -> None:
        for k in self.cores:
            if k.row is None or k.col is None or k.row >= self.rows or k.col >= self.cols:
                continue
            if not k.modified:
                k.shape = "ellipse"
                k.cx, k.cy, k.rx, k.ry, k.angle = self.auto_core_geometry(k.row, k.col)
                k.points = []
            elif old_centers is not None and (k.row, k.col) in old_centers:
                ox, oy = old_centers[(k.row, k.col)]
                nx, ny = self.cell_center(k.row, k.col)
                k.translate(nx - ox, ny - oy)

    def cell_centers(self) -> dict:
        return {(r, c): self.cell_center(r, c) for r in range(self.rows) for c in range(self.cols)}

    def relabel(self, slide_name: str = "") -> None:
        for k in self.cores:
            if k.label_custom or k.row is None or k.col is None:
                continue
            k.label = self.naming.core_label(k.row, k.col, self.rows, self.cols, self.name, slide_name)

    # ---------------------------------------------------------------- edits
    def apply_affine(self, A: np.ndarray) -> None:
        """Affine edit (move / rotate / uniform or axis scale): everything follows."""
        C = self._C()
        self.corners = (C @ A[:, :2].T + A[:, 2]).tolist()
        for k in self.cores:
            if k.modified:
                k.apply_affine(A)
        self.update_auto_cores()

    def non_affine_edit(self, fn) -> None:
        """Run *fn(grid)* (corner/line edits); corrected cores move with their cell centre."""
        old = self.cell_centers()
        fn(self)
        self.update_auto_cores(old)

    def translate(self, dx: float, dy: float) -> None:
        self.apply_affine(np.array([[1, 0, dx], [0, 1, dy]], float))

    def rotate(self, deg: float, about=None) -> None:
        cx, cy = about if about is not None else self.center()
        a = math.radians(deg)
        ca, sa = math.cos(a), math.sin(a)
        A = np.array([[ca, -sa, cx - ca * cx + sa * cy], [sa, ca, cy - sa * cx - ca * cy]])
        self.apply_affine(A)

    def scale_axes(self, su: float, sv: float, anchor=None) -> None:
        """Scale along the grid's own u (row direction) and v axes about *anchor*."""
        ax, ay = anchor if anchor is not None else self.center()
        a = math.radians(self.angle)
        R = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])
        M = R @ np.diag([su, sv]) @ R.T
        t = np.array([ax, ay]) - M @ np.array([ax, ay])
        self.apply_affine(np.hstack([M, t[:, None]]))

    def set_rows_cols(self, rows: int, cols: int, slide_name: str = "") -> None:
        rows, cols = max(1, int(rows)), max(1, int(cols))
        if rows == self.rows and cols == self.cols:
            return
        self.rows, self.cols = rows, cols
        self.reset_lines_uniform()
        self.rebuild_cores(slide_name)

    def insert_col_line(self, ut: float, ub: float, slide_name: str = "") -> int:
        """Insert an internal column boundary; returns its index. Cells to the right shift by one."""
        mid = (ut + ub) / 2
        idx = next((i for i, l in enumerate(self.col_lines) if (l[0] + l[1]) / 2 > mid), len(self.col_lines) - 1)
        idx = max(1, min(idx, len(self.col_lines) - 1))
        old = self.cell_centers()
        for k in self.cores:
            if k.col is not None and k.col >= idx:
                k.col += 1
        self.col_lines.insert(idx, [ut, ub])
        self.cols += 1
        self._after_topology_change(old, slide_name)
        return idx

    def insert_row_line(self, vl: float, vr: float, slide_name: str = "") -> int:
        mid = (vl + vr) / 2
        idx = next((i for i, l in enumerate(self.row_lines) if (l[0] + l[1]) / 2 > mid), len(self.row_lines) - 1)
        idx = max(1, min(idx, len(self.row_lines) - 1))
        old = self.cell_centers()
        for k in self.cores:
            if k.row is not None and k.row >= idx:
                k.row += 1
        self.row_lines.insert(idx, [vl, vr])
        self.rows += 1
        self._after_topology_change(old, slide_name)
        return idx

    def delete_col_line(self, idx: int, slide_name: str = "") -> bool:
        if idx <= 0 or idx >= len(self.col_lines) - 1:
            return False
        # merge columns idx-1 and idx: drop auto cores of column idx, keep corrected ones
        self.cores = [k for k in self.cores if not (k.col == idx and not k.modified)]
        for k in self.cores:
            if k.col is not None and k.col >= idx:
                k.col = max(idx - 1, k.col - 1)
        del self.col_lines[idx]
        self.cols -= 1
        self._after_topology_change(None, slide_name)
        return True

    def delete_row_line(self, idx: int, slide_name: str = "") -> bool:
        if idx <= 0 or idx >= len(self.row_lines) - 1:
            return False
        self.cores = [k for k in self.cores if not (k.row == idx and not k.modified)]
        for k in self.cores:
            if k.row is not None and k.row >= idx:
                k.row = max(idx - 1, k.row - 1)
        del self.row_lines[idx]
        self.rows -= 1
        self._after_topology_change(None, slide_name)
        return True

    def _after_topology_change(self, old_centers, slide_name) -> None:
        have = {(k.row, k.col) for k in self.cores}
        for r in range(self.rows):
            for c in range(self.cols):
                if (r, c) not in have:
                    self.cores.append(Core(grid_id=self.uid, row=r, col=c))
        self.update_auto_cores(None)
        self.relabel(slide_name)
        self.sort_cores()

    def set_spacing(self, col_pitch: float | None = None, row_pitch: float | None = None) -> None:
        """Set uniform horizontal / vertical spacing (level-0 px), anchored at the TL corner."""
        pw, ph = self.pitch()
        su = (col_pitch / pw) if (col_pitch and pw > 0) else 1.0
        sv = (row_pitch / ph) if (row_pitch and ph > 0) else 1.0
        self.scale_axes(su, sv, anchor=tuple(self.corners[0]))

    # ---------------------------------------------------------------- serialisation
    def to_dict(self) -> dict:
        return {
            "uid": self.uid, "name": self.name, "color": self.color, "rows": self.rows, "cols": self.cols,
            "corners": [[float(a), float(b)] for a, b in self.corners],
            "col_lines": [[float(a), float(b)] for a, b in self.col_lines],
            "row_lines": [[float(a), float(b)] for a, b in self.row_lines],
            "core_diameter": self.core_diameter, "locked": self.locked, "visible": self.visible,
            "rotation_deg": self.angle,
            "naming": self.naming.to_dict(), "cores": [k.to_dict() for k in self.cores],
        }

    @classmethod
    def from_dict(cls, d: dict) -> "TMAGrid":
        g = cls(uid=d["uid"], name=d.get("name", "TMA"), color=d.get("color", GRID_COLORS[0]),
                rows=int(d["rows"]), cols=int(d["cols"]), corners=[list(map(float, p)) for p in d["corners"]],
                col_lines=[list(map(float, p)) for p in d.get("col_lines", [])],
                row_lines=[list(map(float, p)) for p in d.get("row_lines", [])],
                core_diameter=d.get("core_diameter"), locked=bool(d.get("locked", False)),
                visible=bool(d.get("visible", True)), naming=NamingScheme.from_dict(d.get("naming")))
        if len(g.col_lines) != g.cols + 1 or len(g.row_lines) != g.rows + 1:
            g.reset_lines_uniform()
        g.cores = [Core.from_dict(k) for k in d.get("cores", [])]
        return g


# ===================================================================================== per-slide state
@dataclass
class TMAState:
    grids: list = field(default_factory=list)
    loose_cores: list = field(default_factory=list)   # Method D cores not associated with a grid

    def all_cores(self) -> list:
        out = []
        for g in self.grids:
            out.extend(g.cores)
        out.extend(self.loose_cores)
        return out

    def grid(self, uid: str | None):
        return next((g for g in self.grids if g.uid == uid), None)

    def core(self, uid: str | None):
        return next((k for k in self.all_cores() if k.uid == uid), None)

    def grid_of(self, core: Core):
        return self.grid(core.grid_id)

    def next_grid_name(self) -> str:
        names = {g.name for g in self.grids}
        i = 1
        while f"TMA{i}" in names:
            i += 1
        return f"TMA{i}"

    def next_color(self) -> str:
        return GRID_COLORS[len(self.grids) % len(GRID_COLORS)]

    def remove_core(self, core: Core) -> None:
        g = self.grid_of(core)
        if g is not None and core in g.cores:
            g.cores.remove(core)
        elif core in self.loose_cores:
            self.loose_cores.remove(core)

    def assign_core(self, core: Core, grid: "TMAGrid | None", row: int | None, col: int | None,
                    slide_name: str = "") -> None:
        self.remove_core(core)
        core.grid_id = grid.uid if grid else None
        core.row, core.col = (row, col) if grid else (None, None)
        core.modified = True
        if grid is None:
            self.loose_cores.append(core)
        else:
            grid.cores.append(core)
            grid.relabel(slide_name)
            grid.sort_cores()

    def duplicate_grid(self, g: TMAGrid, offset=(0.0, 0.0)) -> TMAGrid:
        d = copy.deepcopy(g.to_dict())
        n = TMAGrid.from_dict(d)
        n.uid = new_id()
        n.name = self.next_grid_name()
        n.color = self.next_color()
        n.locked = False
        for k in n.cores:
            k.uid = new_id()
            k.grid_id = n.uid
            k.review = "unreviewed"
        n.translate(*offset)
        self.grids.append(n)
        n.relabel()
        return n

    def to_dict(self) -> dict:
        return {"grids": [g.to_dict() for g in self.grids], "loose_cores": [k.to_dict() for k in self.loose_cores]}

    @classmethod
    def from_dict(cls, d: dict | None) -> "TMAState":
        d = d or {}
        return cls(grids=[TMAGrid.from_dict(g) for g in d.get("grids", [])],
                   loose_cores=[Core.from_dict(k) for k in d.get("loose_cores", [])])


# ===================================================================================== core operations
def clip_polygon_halfplane(poly: np.ndarray, a, b, keep_left: bool) -> np.ndarray:
    """Sutherland-Hodgman clip of *poly* against the half-plane left/right of line a->b."""
    a = np.asarray(a, float)
    b = np.asarray(b, float)
    d = b - a

    def side(p):
        s = d[0] * (p[1] - a[1]) - d[1] * (p[0] - a[0])
        return s if keep_left else -s

    out = []
    n = len(poly)
    for i in range(n):
        p, q = poly[i], poly[(i + 1) % n]
        sp, sq = side(p), side(q)
        if sp >= 0:
            out.append(p)
        if (sp >= 0) != (sq >= 0):
            t = sp / (sp - sq)
            out.append(p + (q - p) * t)
    return np.asarray(out, float)


def split_core(core: Core, a, b) -> tuple[Core, Core] | None:
    """Split a core along the line a-b into two polygon cores (metadata copied)."""
    poly = core.polygon(96)
    left = clip_polygon_halfplane(poly, a, b, True)
    right = clip_polygon_halfplane(poly, a, b, False)
    if len(left) < 3 or len(right) < 3 or polygon_area(left) < 1 or polygon_area(right) < 1:
        return None
    k1 = Core.from_dict(core.to_dict())
    k2 = Core.from_dict(core.to_dict())
    k2.uid = new_id()
    for k, p in ((k1, left), (k2, right)):
        k.shape = "polygon"
        k.points = p.tolist()
        k.modified = True
    k2.label = (core.label or "core") + "-2"
    k2.label_custom = True
    return k1, k2


def merge_cores(cores: list) -> np.ndarray:
    """Convex hull of several core boundaries (used to merge fragments of one core)."""
    import cv2
    pts = np.concatenate([k.polygon(96) for k in cores]).astype(np.float32)
    hull = cv2.convexHull(pts).reshape(-1, 2)
    return hull.astype(float)
