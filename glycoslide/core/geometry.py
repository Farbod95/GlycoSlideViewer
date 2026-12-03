"""Coordinate transformations.

All persistent coordinates (annotations, TMA grids, cores, bookmarks) are stored in the
*original full-resolution slide coordinate system* (level-0 pixels, x to the right,
y downwards, origin at the top-left corner of level 0).

The view transform maps slide coordinates to viewport (widget, logical pixel)
coordinates:

    view = S * R(theta) * F * (p - c) + viewport_center

where c is the slide point shown at the centre of the viewport, F is the flip matrix
(applied in the slide frame), R is a clockwise-on-screen rotation and S the zoom
(screen logical pixels per level-0 slide pixel).  The transformation is purely
geometric: the slide data are never resampled or modified in memory.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np


@dataclass
class ViewState:
    cx: float = 0.0
    cy: float = 0.0
    scale: float = 1.0          # logical screen px per level-0 px
    rotation: float = 0.0       # degrees, clockwise on screen, normalised to (-180, 180]
    flip_h: bool = False
    flip_v: bool = False

    def copy(self) -> "ViewState":
        return ViewState(self.cx, self.cy, self.scale, self.rotation, self.flip_h, self.flip_v)

    def to_dict(self) -> dict:
        return dict(cx=self.cx, cy=self.cy, scale=self.scale, rotation=self.rotation,
                    flip_h=self.flip_h, flip_v=self.flip_v)

    @classmethod
    def from_dict(cls, d: dict) -> "ViewState":
        return cls(float(d.get("cx", 0)), float(d.get("cy", 0)), float(d.get("scale", 1)),
                   float(d.get("rotation", 0)), bool(d.get("flip_h", False)),
                   bool(d.get("flip_v", False)))


def normalize_angle(a: float) -> float:
    """Normalise an angle in degrees to the interval (-180, 180]."""
    a = math.fmod(a, 360.0)
    if a <= -180.0:
        a += 360.0
    elif a > 180.0:
        a -= 360.0
    # avoid -0.0 display
    return 0.0 if abs(a) < 1e-12 else a


@dataclass
class ViewTransform:
    state: ViewState = field(default_factory=ViewState)
    width: float = 800.0
    height: float = 600.0

    # ------------------------------------------------------------------ matrices
    def linear(self) -> np.ndarray:
        """2x2 linear part M = S * R * F (slide -> view)."""
        s = self.state
        t = math.radians(s.rotation)
        c, si = math.cos(t), math.sin(t)
        fx = -1.0 if s.flip_h else 1.0
        fy = -1.0 if s.flip_v else 1.0
        return s.scale * np.array([[c * fx, -si * fy], [si * fx, c * fy]], dtype=float)

    def matrix(self) -> np.ndarray:
        """3x3 homogeneous slide -> view matrix."""
        m = self.linear()
        c = np.array([self.state.cx, self.state.cy])
        t = np.array([self.width / 2.0, self.height / 2.0]) - m @ c
        out = np.eye(3)
        out[:2, :2] = m
        out[:2, 2] = t
        return out

    def inverse_matrix(self) -> np.ndarray:
        return np.linalg.inv(self.matrix())

    # ------------------------------------------------------------------ mapping
    def to_view(self, x: float, y: float) -> tuple[float, float]:
        m = self.matrix()
        return (m[0, 0] * x + m[0, 1] * y + m[0, 2], m[1, 0] * x + m[1, 1] * y + m[1, 2])

    def to_slide(self, vx: float, vy: float) -> tuple[float, float]:
        m = self.inverse_matrix()
        return (m[0, 0] * vx + m[0, 1] * vy + m[0, 2], m[1, 0] * vx + m[1, 1] * vy + m[1, 2])

    def to_view_array(self, pts: np.ndarray) -> np.ndarray:
        pts = np.asarray(pts, dtype=float).reshape(-1, 2)
        m = self.matrix()
        return pts @ m[:2, :2].T + m[:2, 2]

    def to_slide_array(self, pts: np.ndarray) -> np.ndarray:
        pts = np.asarray(pts, dtype=float).reshape(-1, 2)
        m = self.inverse_matrix()
        return pts @ m[:2, :2].T + m[:2, 2]

    def visible_polygon(self) -> np.ndarray:
        """Viewport corners mapped to slide coordinates (4x2)."""
        return self.to_slide_array([[0, 0], [self.width, 0], [self.width, self.height], [0, self.height]])

    def visible_bbox(self) -> tuple[float, float, float, float]:
        p = self.visible_polygon()
        return float(p[:, 0].min()), float(p[:, 1].min()), float(p[:, 0].max()), float(p[:, 1].max())

    # ------------------------------------------------------------------ operations
    def zoom_at(self, factor: float, vx: float, vy: float, min_scale: float, max_scale: float) -> None:
        """Multiply zoom by *factor* keeping the slide point under (vx, vy) fixed."""
        px, py = self.to_slide(vx, vy)
        new_scale = min(max(self.state.scale * factor, min_scale), max_scale)
        self.state.scale = new_scale
        self._place(px, py, vx, vy)

    def _place(self, px: float, py: float, vx: float, vy: float) -> None:
        """Choose centre so that slide point (px,py) maps to view point (vx,vy)."""
        m = self.linear()
        d = np.linalg.solve(m, np.array([vx - self.width / 2.0, vy - self.height / 2.0]))
        self.state.cx = px - d[0]
        self.state.cy = py - d[1]

    def pan_view(self, dvx: float, dvy: float) -> None:
        """Pan by a displacement expressed in view pixels (content follows the mouse)."""
        m = self.linear()
        d = np.linalg.solve(m, np.array([dvx, dvy]))
        self.state.cx -= d[0]
        self.state.cy -= d[1]

    def set_rotation(self, angle: float) -> None:
        """Rotate about the viewport centre: the central slide point is preserved."""
        self.state.rotation = normalize_angle(angle)

    def fit(self, w0: float, h0: float, margin: float = 0.95) -> None:
        """Fit a w0 x h0 slide in the viewport for the current rotation."""
        t = math.radians(self.state.rotation)
        bw = abs(w0 * math.cos(t)) + abs(h0 * math.sin(t))
        bh = abs(w0 * math.sin(t)) + abs(h0 * math.cos(t))
        if bw <= 0 or bh <= 0:
            return
        self.state.scale = margin * min(self.width / bw, self.height / bh)
        self.state.cx = w0 / 2.0
        self.state.cy = h0 / 2.0

    def view_angle_of_slide_vector(self, dx: float, dy: float) -> float:
        """Screen angle (deg) of a slide-space direction vector."""
        m = self.linear()
        v = m @ np.array([dx, dy])
        return math.degrees(math.atan2(v[1], v[0]))


# ---------------------------------------------------------------------- polygon helpers
def polygon_area(pts) -> float:
    p = np.asarray(pts, dtype=float).reshape(-1, 2)
    if len(p) < 3:
        return 0.0
    x, y = p[:, 0], p[:, 1]
    return 0.5 * abs(float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))))


def polygon_perimeter(pts) -> float:
    p = np.asarray(pts, dtype=float).reshape(-1, 2)
    if len(p) < 2:
        return 0.0
    return float(np.sum(np.hypot(*(np.roll(p, -1, axis=0) - p).T)))


def point_in_polygon(x: float, y: float, pts) -> bool:
    p = np.asarray(pts, dtype=float).reshape(-1, 2)
    n = len(p)
    inside = False
    j = n - 1
    for i in range(n):
        xi, yi = p[i]
        xj, yj = p[j]
        if (yi > y) != (yj > y):
            xint = (xj - xi) * (y - yi) / (yj - yi + 1e-300) + xi
            if x < xint:
                inside = not inside
        j = i
    return inside


def ellipse_polygon(cx, cy, rx, ry, angle_deg, n: int = 72) -> np.ndarray:
    t = np.linspace(0, 2 * math.pi, n, endpoint=False)
    a = math.radians(angle_deg)
    ca, sa = math.cos(a), math.sin(a)
    x = rx * np.cos(t)
    y = ry * np.sin(t)
    return np.stack([cx + x * ca - y * sa, cy + x * sa + y * ca], axis=1)


def rect_polygon(cx, cy, rx, ry, angle_deg) -> np.ndarray:
    a = math.radians(angle_deg)
    ca, sa = math.cos(a), math.sin(a)
    loc = np.array([[-rx, -ry], [rx, -ry], [rx, ry], [-rx, ry]], dtype=float)
    return np.stack([cx + loc[:, 0] * ca - loc[:, 1] * sa, cy + loc[:, 0] * sa + loc[:, 1] * ca], axis=1)


def dist_point_segment(px, py, ax, ay, bx, by) -> float:
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    if L2 == 0:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L2))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def line_intersection(p1, p2, p3, p4):
    """Intersection of infinite lines p1p2 and p3p4, or None if parallel."""
    x1, y1 = p1
    x2, y2 = p2
    x3, y3 = p3
    x4, y4 = p4
    d = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(d) < 1e-12:
        return None
    a = x1 * y2 - y1 * x2
    b = x3 * y4 - y3 * x4
    return ((a * (x3 - x4) - (x1 - x2) * b) / d, (a * (y3 - y4) - (y1 - y2) * b) / d)
