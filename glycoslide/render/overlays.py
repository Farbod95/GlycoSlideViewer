"""Non-destructive vector overlays drawn on top of the slide (TMA grids, cores, scale bar).

Overlays are drawn in viewport coordinates from slide-space geometry each frame, so
they stay aligned with the tissue at any magnification, rotation and flip.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF

DISPLAY_MODES = {
    "all": "All overlays",
    "grid_and_cores": "Grid and core boundaries",
    "grid_only": "Grid lines only",
    "cores_only": "Core boundaries only",
    "labels_only": "Core identifiers only",
    "none": "Original image (no overlays)",
}

STATUS_COLORS = {"missing": "#ff3b30", "damaged": "#ff9500", "folded": "#ff9500", "insufficient": "#ffcc00"}
HANDLE = 5.0   # half-size of editing handles in view px


@dataclass
class TMADisplay:
    mode: str = "all"
    grid_color: str = ""          # "" = use each grid's own colour
    grid_width: float = 1.5
    grid_opacity: float = 0.85
    core_color: str = ""          # "" = grid colour
    core_width: float = 1.6
    label_size: int = 11
    show_labels: bool = True
    show_cells: bool = True
    show_cores: bool = True
    show_missing: bool = True

    def flags(self) -> tuple[bool, bool, bool]:
        """(grid lines, core boundaries, labels) visibility after applying the mode."""
        m = self.mode
        grid = m in ("all", "grid_and_cores", "grid_only") and self.show_cells
        cores = m in ("all", "grid_and_cores", "cores_only") and self.show_cores
        labels = m in ("all", "labels_only") and self.show_labels
        return grid, cores, labels

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict | None) -> "TMADisplay":
        t = cls()
        for k, v in (d or {}).items():
            if hasattr(t, k):
                setattr(t, k, v)
        return t


def _qcolor(hexstr: str, alpha: float = 1.0) -> QColor:
    c = QColor(hexstr)
    c.setAlphaF(max(0.0, min(1.0, alpha)))
    return c


def _poly(vt, pts) -> QPolygonF:
    v = vt.to_view_array(pts)
    return QPolygonF([QPointF(float(x), float(y)) for x, y in v])


def draw_text_halo(p: QPainter, x: float, y: float, text: str, color: QColor, size: int,
                   align_center: bool = True) -> None:
    f = QFont(p.font())
    f.setPixelSize(max(6, int(size)))
    f.setBold(True)
    p.setFont(f)
    fm = p.fontMetrics()
    w = fm.horizontalAdvance(text)
    tx = x - w / 2.0 if align_center else x
    ty = y + fm.ascent() / 2.0 - 1
    path = QPainterPath()
    path.addText(QPointF(tx, ty), f, text)
    p.setPen(QPen(QColor(0, 0, 0, 170), 3.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                  Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(path)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    p.drawPath(path)


def draw_handle(p: QPainter, x: float, y: float, color: QColor, shape: str = "square") -> None:
    p.setPen(QPen(QColor(0, 0, 0), 1.0))
    p.setBrush(color)
    r = HANDLE
    if shape == "circle":
        p.drawEllipse(QPointF(x, y), r, r)
    elif shape == "diamond":
        p.drawPolygon(QPolygonF([QPointF(x, y - r - 1), QPointF(x + r + 1, y), QPointF(x, y + r + 1),
                                 QPointF(x - r - 1, y)]))
    else:
        p.drawRect(QRectF(x - r, y - r, 2 * r, 2 * r))


def core_color(core, grid_color: str, disp: TMADisplay) -> QColor:
    if core.excluded:
        return QColor("#9e9e9e")
    if core.status in STATUS_COLORS:
        return QColor(STATUS_COLORS[core.status])
    return QColor(disp.core_color or grid_color)


def draw_tma(p: QPainter, vt, doc, disp: TMADisplay, sel_grid: str | None, sel_cores: set,
             sel_line, handles_fn) -> None:
    grid_on, cores_on, labels_on = disp.flags()
    if not (grid_on or cores_on or labels_on):
        return
    W, H = vt.width, vt.height
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    def visible(pts) -> bool:
        v = vt.to_view_array(pts)
        return not (v[:, 0].max() < -50 or v[:, 1].max() < -50 or v[:, 0].min() > W + 50 or v[:, 1].min() > H + 50)

    for g in doc.tma.grids:
        if not g.visible:
            continue
        frame = np.asarray(g.corners, float)
        if not visible(frame):
            continue
        gcol = disp.grid_color or g.color
        sel = (g.uid == sel_grid)
        if grid_on:
            pen = QPen(_qcolor(gcol, disp.grid_opacity), disp.grid_width * (1.6 if sel else 1.0))
            pen.setCosmetic(True)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPolygon(_poly(vt, frame))
            for c in range(1, g.cols):
                p.drawPolyline(_poly(vt, g.col_line_xy(c)))
            for r in range(1, g.rows):
                p.drawPolyline(_poly(vt, g.row_line_xy(r)))
            if sel_line is not None and sel_line[1] == g.uid:
                kind, _, idx = sel_line
                pts = g.col_line_xy(idx) if kind == "col" else g.row_line_xy(idx)
                hp = QPen(QColor("#ffffff"), 3.0, Qt.PenStyle.DashLine)
                p.setPen(hp)
                p.drawPolyline(_poly(vt, pts))
        _draw_cores(p, vt, doc, g.cores, gcol, disp, cores_on, labels_on, sel_cores, visible)
        if sel and not g.locked:
            for kind, data, (hx, hy) in handles_fn(g):
                color = QColor("#ffffff")
                shape = "square"
                if kind == "rotate":
                    color, shape = QColor("#ffd60a"), "circle"
                elif kind == "move":
                    color, shape = QColor(gcol), "diamond"
                elif kind in ("colend", "rowend"):
                    color, shape = QColor(gcol).lighter(150), "circle"
                elif kind in ("colmid", "rowmid"):
                    color, shape = QColor(gcol), "diamond"
                draw_handle(p, hx, hy, color, shape)
            if g.rows and g.cols:
                tl = vt.to_view(*frame[0])
                tr = vt.to_view(*frame[1])
                mid = ((tl[0] + tr[0]) / 2, (tl[1] + tr[1]) / 2)
                rot = [h for h in handles_fn(g) if h[0] == "rotate"]
                if rot:
                    p.setPen(QPen(QColor("#ffd60a"), 1.0, Qt.PenStyle.DotLine))
                    p.drawLine(QPointF(*mid), QPointF(*rot[0][2]))
        elif sel and g.locked:
            c = vt.to_view(*frame[0])
            draw_text_halo(p, c[0] + 4, c[1] - 10, "🔒 locked", QColor("#ffffff"), 11, align_center=False)
        if labels_on and grid_on:
            c = vt.to_view(*frame[0])
            draw_text_halo(p, c[0], c[1] - 12, g.name, _qcolor(gcol, 1.0), disp.label_size + 1, align_center=False)
    _draw_cores(p, vt, doc, doc.tma.loose_cores, "#ffffff", disp, cores_on, labels_on, sel_cores, visible)


def _draw_cores(p, vt, doc, cores, gcol, disp, cores_on, labels_on, sel_cores, visible) -> None:
    for k in cores:
        poly = k.polygon(48)
        if not visible(poly):
            continue
        is_sel = k.uid in sel_cores
        col = core_color(k, gcol, disp)
        vpoly = _poly(vt, poly)
        vb = vpoly.boundingRect()
        if cores_on or is_sel:
            if k.status == "missing":
                if disp.show_missing:
                    pen = QPen(_qcolor(STATUS_COLORS["missing"], 0.9), 1.5, Qt.PenStyle.DashLine)
                    p.setPen(pen)
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.drawPolygon(vpoly)
                    p.drawLine(vb.topLeft(), vb.bottomRight())
                    p.drawLine(vb.topRight(), vb.bottomLeft())
            else:
                style = Qt.PenStyle.DashLine if k.excluded else Qt.PenStyle.SolidLine
                pen = QPen(col, disp.core_width * (2.0 if is_sel else 1.0), style)
                p.setPen(pen)
                p.setBrush(QBrush(_qcolor(col.name(), 0.12)) if is_sel else Qt.BrushStyle.NoBrush)
                p.drawPolygon(vpoly)
            for ex in k.exclusions:
                p.setPen(QPen(QColor("#ff3b30"), 1.2))
                p.setBrush(QBrush(QColor(255, 59, 48, 90), Qt.BrushStyle.BDiagPattern))
                p.drawPolygon(_poly(vt, ex))
            mr = 0.33 * min(vb.width(), vb.height())
            mx, my = vb.center().x() + mr, vb.center().y() - mr
            if k.review == "approved" and k.status != "missing":
                cx, cy = mx + 4, my - 4
                p.setPen(QPen(QColor("#34c759"), 2.5))
                p.drawPolyline(QPolygonF([QPointF(cx - 9, cy + 4), QPointF(cx - 5, cy + 8), QPointF(cx + 2, cy - 1)]))
            elif k.review == "flagged":
                cx, cy = mx, my
                p.setPen(QPen(QColor(0, 0, 0), 1))
                p.setBrush(QColor("#ff9500"))
                p.drawEllipse(QPointF(cx, cy), 4, 4)
        if labels_on and k.label and max(vb.width(), vb.height()) >= 14:
            cx, cy = vb.center().x(), vb.center().y()
            size = disp.label_size
            if vb.width() < 60:
                size = max(7, min(size, int(vb.width() / 3)))
            draw_text_halo(p, cx, cy, k.label, QColor("#ffffff"), size)
        if is_sel:
            for kind, data, (hx, hy) in core_handles(k, vt):
                draw_handle(p, hx, hy, QColor("#ffffff"), "circle" if kind == "vertex" else "square")


def core_handles(k, vt) -> list:
    out = []
    if k.shape == "polygon":
        for i, (x, y) in enumerate(k.points):
            out.append(("vertex", i, vt.to_view(x, y)))
        return out
    a = math.radians(k.angle)
    ax = (k.cx + k.rx * math.cos(a), k.cy + k.rx * math.sin(a))
    ay = (k.cx - k.ry * math.sin(a), k.cy + k.ry * math.cos(a))
    out.append(("rx", 0, vt.to_view(*ax)))
    out.append(("ry", 0, vt.to_view(*ay)))
    return out


def nice_length(target_um: float) -> float:
    if target_um <= 0:
        return 0
    e = math.floor(math.log10(target_um))
    for m in (1, 2, 5, 10):
        v = m * 10 ** e
        if v >= target_um:
            return v
    return 10 ** (e + 1)


def draw_scale_bar(p: QPainter, vt, doc, dark: bool) -> None:
    """Calibrated scale bar (only drawn when spatial calibration is valid)."""
    cal = doc.calibration
    if not cal.valid:
        return
    um_per_view_px = cal.mpp / vt.state.scale
    length_um = nice_length(um_per_view_px * 120)
    length_px = length_um / um_per_view_px
    x1 = vt.width - 24
    x0 = x1 - length_px
    y = vt.height - 28
    text = f"{length_um / 1000:g} mm" if length_um >= 1000 else f"{length_um:g} µm"
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(0, 0, 0, 120))
    p.drawRoundedRect(QRectF(x0 - 8, y - 22, length_px + 16, 32), 4, 4)
    p.setBrush(QColor("#ffffff"))
    p.drawRect(QRectF(x0, y, length_px, 4))
    if cal.source == "manual":
        text += " (manual calibration)"
    draw_text_halo(p, (x0 + x1) / 2, y - 9, text, QColor("#ffffff"), 12)
