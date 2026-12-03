"""Interactive viewport tools (navigation, TMA grid creation/editing, core placement)."""
from __future__ import annotations

import math
import time

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QCursor, QPainter, QPen, QPolygonF

from ..core.geometry import dist_point_segment, line_intersection
from ..render.overlays import HANDLE, core_handles
from ..render.viewer import grid_handles
from ..tma.model import Core, TMAGrid, split_core

LEFT = Qt.MouseButton.LeftButton


def _hit(handles, pos, r: float = HANDLE + 3) -> tuple | None:
    best, bd = None, r
    for h in handles:
        d = math.hypot(h[2][0] - pos.x(), h[2][1] - pos.y())
        if d <= bd:
            best, bd = h, d
    return best


class Tool:
    name = "tool"
    hint = ""

    def __init__(self, viewer):
        self.v = viewer

    def activate(self):
        if self.hint:
            self.v.message.emit(self.hint)

    def deactivate(self):
        pass

    def cursor(self):
        return QCursor(Qt.CursorShape.CrossCursor)

    def press(self, e):
        pass

    def move(self, e):
        pass

    def release(self, e):
        pass

    def double_click(self, e):
        pass

    def key(self, e) -> bool:
        return False

    def paint(self, p: QPainter):
        pass

    # helpers
    def slide(self, pos):
        return self.v.vt.to_slide(pos.x(), pos.y())

    def view(self, x, y):
        return QPointF(*self.v.vt.to_view(x, y))


# ===================================================================================== select / edit
class SelectTool(Tool):
    """Default tool: pan, select and edit grids/cores through their handles."""
    name = "select"

    def __init__(self, viewer):
        super().__init__(viewer)
        self.op = None
        self.pressed = False
        self.pending = None

    def cursor(self):
        return QCursor(Qt.CursorShape.OpenHandCursor)

    def _grid_locked(self, k: Core) -> bool:
        g = self.v.doc.tma.grid_of(k)
        return bool(g and g.locked)

    def core_at(self, x, y):
        tma = self.v.doc.tma
        for k in reversed(tma.loose_cores):
            if k.contains(x, y):
                return k
        for g in reversed(tma.grids):
            if not g.visible:
                continue
            for k in reversed(g.cores):
                if k.contains(x, y):
                    return k
        return None

    def grid_at(self, x, y):
        for g in reversed(self.v.doc.tma.grids):
            if g.visible and g.contains(x, y):
                return g
        return None

    def line_at(self, pos, g):
        vt = self.v.vt
        for kind, n, fn in (("col", g.cols, g.col_line_xy), ("row", g.rows, g.row_line_xy)):
            for i in range(1, n):
                pts = vt.to_view_array(fn(i, 8))
                for a, b in zip(pts[:-1], pts[1:]):
                    if dist_point_segment(pos.x(), pos.y(), a[0], a[1], b[0], b[1]) < 4:
                        return (kind, g.uid, i)
        return None

    # ---------------------------------------------------------------- press/move/release
    def press(self, e):
        if e.button() != LEFT:
            return
        v = self.v
        pos = e.position()
        self.pressed = True
        self.press_pos = pos
        self.last_pos = pos
        self.last_t = time.perf_counter()
        self.moved = False
        self.pending = None
        sx, sy = self.slide(pos)
        g = v.selected_grid_object()
        if g is not None and g.visible and not g.locked:
            h = _hit(grid_handles(g, v.vt), pos)
            if h:
                self._begin("grid", h[0], h[1], (sx, sy), g)
                return
        for k in v.selected_core_objects():
            if self._grid_locked(k):
                continue
            h = _hit(core_handles(k, v.vt), pos)
            if h:
                self._begin("core", h[0], h[1], (sx, sy), None, [k])
                return
        k = self.core_at(sx, sy)
        shift = bool(e.modifiers() & (Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.ControlModifier))
        if k is not None:
            if k.uid in v.sel_cores and not self._grid_locked(k) and not shift:
                self._begin("core", "move", None, (sx, sy), None,
                            [c for c in v.selected_core_objects() if not self._grid_locked(c)])
                return
            self.pending = ("core", k, shift)
            return
        if g is not None:
            ln = self.line_at(pos, g)
            if ln:
                self.pending = ("line", ln, False)
                return
        gg = self.grid_at(sx, sy)
        self.pending = ("grid", gg, False) if gg else ("none", None, False)

    def _begin(self, target, kind, data, start, grid=None, cores=None):
        doc = self.v.doc
        self.op = {"target": target, "kind": kind, "data": data, "start": start,
                   "before": doc.snapshot()}
        if grid is not None:
            self.op["grid_uid"] = grid.uid
            self.op["grid_d0"] = grid.to_dict()
        if cores:
            self.op["cores_d0"] = {k.uid: k.to_dict() for k in cores}

    def move(self, e):
        pos = e.position()
        if not self.pressed:
            self._hover(pos)
            return
        if not self.moved and math.hypot(pos.x() - self.press_pos.x(), pos.y() - self.press_pos.y()) < 3:
            return
        self.moved = True
        if self.op:
            self._apply(self.slide(pos), e.modifiers())
            self.v.viewport().update()
            return
        d = pos - self.last_pos
        t = time.perf_counter()
        dt = max(1e-3, t - self.last_t)
        self.v._pan_velocity = (d.x() / dt * 0.016, d.y() / dt * 0.016)
        self.last_pos, self.last_t = pos, t
        self.v.viewport().setCursor(QCursor(Qt.CursorShape.ClosedHandCursor))
        self.v.pan_by_view(d.x(), d.y())

    def release(self, e):
        if e.button() != LEFT or not self.pressed:
            return
        self.pressed = False
        self.v._pan_velocity = (0.0, 0.0)
        self.v.viewport().setCursor(self.cursor())
        if self.op:
            op, self.op = self.op, None
            if self.moved:
                names = {"move": "Move", "rotate": "Rotate grid", "corner": "Adjust grid corner",
                         "edge": "Resize grid", "colend": "Adjust column line", "rowend": "Adjust row line",
                         "colmid": "Move column line", "rowmid": "Move row line", "rx": "Resize core",
                         "ry": "Resize core", "vertex": "Edit core vertex"}
                txt = names.get(op["kind"], "Edit")
                if op["kind"] == "move":
                    txt = "Move grid" if op["target"] == "grid" else "Move core"
                self.v.doc.commit(op["before"], txt)
            return
        if not self.moved and self.pending:
            kind, obj, shift = self.pending
            v = self.v
            if kind == "core":
                cores = set(v.sel_cores)
                if shift:
                    cores ^= {obj.uid}
                else:
                    cores = {obj.uid}
                v.set_selection(obj.grid_id or v.sel_grid, cores)
            elif kind == "line":
                v.set_selection(obj[1], [], obj)
            elif kind == "grid":
                v.set_selection(obj.uid, [])
            else:
                v.set_selection(None, [])
        self.pending = None

    def double_click(self, e):
        sx, sy = self.slide(e.position())
        k = self.core_at(sx, sy)
        if k is not None:
            x0, y0, x1, y1 = k.bbox()
            self.v.zoom_to_box(x0, y0, x1, y1)

    def _hover(self, pos):
        v = self.v
        g = v.selected_grid_object()
        cur = Qt.CursorShape.OpenHandCursor
        if g is not None and not g.locked:
            h = _hit(grid_handles(g, v.vt), pos)
            if h:
                cur = Qt.CursorShape.CrossCursor if h[0] == "rotate" else Qt.CursorShape.SizeAllCursor
        if cur == Qt.CursorShape.OpenHandCursor:
            for k in v.selected_core_objects():
                if _hit(core_handles(k, v.vt), pos):
                    cur = Qt.CursorShape.SizeAllCursor
                    break
                if k.contains(*self.slide(pos)):
                    cur = Qt.CursorShape.SizeAllCursor
        v.viewport().setCursor(QCursor(cur))

    # ---------------------------------------------------------------- applying edits
    def _apply(self, cur, mods):
        op = self.op
        sx, sy = op["start"]
        dx, dy = cur[0] - sx, cur[1] - sy
        tma = self.v.doc.tma
        if op["target"] == "grid":
            old = tma.grid(op["grid_uid"])
            if old is None:
                return
            idx = tma.grids.index(old)
            g = TMAGrid.from_dict(op["grid_d0"])
            tma.grids[idx] = g
            kind, data = op["kind"], op["data"]
            if kind == "move":
                g.translate(dx, dy)
            elif kind == "rotate":
                cx, cy = g.center()
                a0 = math.atan2(sy - cy, sx - cx)
                a1 = math.atan2(cur[1] - cy, cur[0] - cx)
                deg = math.degrees(a1 - a0)
                if mods & Qt.KeyboardModifier.ShiftModifier:
                    deg = round(deg)
                g.rotate(deg)
            elif kind == "corner":
                c0 = op["grid_d0"]["corners"][data]

                def fn(gg, i=data, c0=c0):
                    gg.corners[i] = [c0[0] + dx, c0[1] + dy]
                g.non_affine_edit(fn)
            elif kind == "edge":
                C = np.asarray(g.corners, float)
                i = data
                m0 = (C[i] + C[(i + 1) % 4]) / 2
                anchor = (C[(i + 2) % 4] + C[(i + 3) % 4]) / 2
                axis = m0 - anchor
                L = float(np.linalg.norm(axis))
                if L > 1e-6:
                    n = axis / L
                    s = max(0.02, (L + float(np.dot([dx, dy], n))) / L)
                    M = np.eye(2) + (s - 1) * np.outer(n, n)
                    t = anchor - M @ anchor
                    g.apply_affine(np.hstack([M, t[:, None]]))
            elif kind in ("colend", "colmid", "rowend", "rowmid"):
                u, vv = g.xy_to_uv(*cur)
                u0, v0 = g.xy_to_uv(sx, sy)
                if kind.startswith("col"):
                    lines, val, val0 = g.col_lines, u, u0
                else:
                    lines, val, val0 = g.row_lines, vv, v0
                idx_line = data[0] if kind.endswith("end") else data

                def bounds(end):
                    lo = lines[idx_line - 1][end] + 0.003
                    hi = lines[idx_line + 1][end] - 0.003
                    return lo, hi

                def fn(gg):
                    if kind.endswith("end"):
                        end = data[1]
                        lo, hi = bounds(end)
                        lines[idx_line][end] = min(max(val, lo), hi)
                    else:
                        for end in (0, 1):
                            lo, hi = bounds(end)
                            lines[idx_line][end] = min(max(lines[idx_line][end] + (val - val0), lo), hi)
                g.non_affine_edit(fn)
        else:
            for uid, d0 in op["cores_d0"].items():
                k = tma.core(uid)
                if k is None:
                    continue
                fresh = Core.from_dict(d0)
                k.__dict__.update(fresh.__dict__)
                kind = op["kind"]
                if kind == "move":
                    k.translate(dx, dy)
                elif kind in ("rx", "ry"):
                    a = math.radians(k.angle)
                    vx, vy = cur[0] - k.cx, cur[1] - k.cy
                    if kind == "rx":
                        r = abs(vx * math.cos(a) + vy * math.sin(a))
                    else:
                        r = abs(-vx * math.sin(a) + vy * math.cos(a))
                    r = max(2.0, r)
                    if mods & Qt.KeyboardModifier.ShiftModifier:
                        k.rx = k.ry = r
                    elif kind == "rx":
                        k.rx = r
                    else:
                        k.ry = r
                elif kind == "vertex":
                    p0 = d0["points"][op["data"]]
                    k.points[op["data"]] = [p0[0] + dx, p0[1] + dy]
                k.modified = True

    def nudge_selection(self, dx_view: float, dy_view: float) -> bool:
        v = self.v
        m = v.vt.linear()
        d = np.linalg.solve(m, np.array([dx_view, dy_view], float))
        cores = [k for k in v.selected_core_objects() if not self._grid_locked(k)]
        if cores:
            def fn():
                for k in cores:
                    k.translate(d[0], d[1])
                    k.modified = True
            v.doc.edit("Nudge core", fn)
            return True
        g = v.selected_grid_object()
        if g is not None and not g.locked:
            v.doc.edit("Nudge grid", lambda: g.translate(d[0], d[1]))
            return True
        return False

    def key(self, e) -> bool:
        return False


# ===================================================================================== view rotation
class RotateViewTool(Tool):
    name = "rotate"
    hint = "Drag around the viewport centre to rotate the slide (Shift: 1° steps)."

    def cursor(self):
        return QCursor(Qt.CursorShape.SizeAllCursor)

    def press(self, e):
        if e.button() != LEFT:
            return
        c = (self.v.vt.width / 2, self.v.vt.height / 2)
        self.a0 = math.atan2(e.position().y() - c[1], e.position().x() - c[0])
        self.r0 = self.v.vt.state.rotation
        self.active = True

    def move(self, e):
        if not getattr(self, "active", False):
            return
        c = (self.v.vt.width / 2, self.v.vt.height / 2)
        a = math.atan2(e.position().y() - c[1], e.position().x() - c[0])
        deg = self.r0 + math.degrees(a - self.a0)
        if e.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            deg = round(deg)
        else:
            deg = round(deg, 1)
        self.v.set_rotation(deg)

    def release(self, e):
        self.active = False

    def paint(self, p):
        c = QPointF(self.v.vt.width / 2, self.v.vt.height / 2)
        p.setPen(QPen(QColor("#ffd60a"), 1.0, Qt.PenStyle.DashLine))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(c, 40, 40)
        p.drawLine(c - QPointF(8, 0), c + QPointF(8, 0))
        p.drawLine(c - QPointF(0, 8), c + QPointF(0, 8))


# ===================================================================================== rectangle-based tools
class RectTool(Tool):
    shape = "rect"

    def press(self, e):
        if e.button() == LEFT:
            self.p0 = self.p1 = e.position()

    def move(self, e):
        if getattr(self, "p0", None) is not None:
            self.p1 = e.position()
            self.v.viewport().update()

    def release(self, e):
        if e.button() != LEFT or getattr(self, "p0", None) is None:
            return
        p0, p1 = self.p0, e.position()
        self.p0 = None
        self.v.viewport().update()
        x0, x1 = sorted((p0.x(), p1.x()))
        y0, y1 = sorted((p0.y(), p1.y()))
        if x1 - x0 < 6 or y1 - y0 < 6:
            return
        self.finish(x0, y0, x1, y1)

    def key(self, e) -> bool:
        if e.key() == Qt.Key.Key_Escape:
            self.p0 = None
            self.v.finish_tool()
            return True
        return False

    def paint(self, p):
        if getattr(self, "p0", None) is None:
            return
        r = QRectF(self.p0, self.p1).normalized()
        p.setPen(QPen(QColor("#ffd60a"), 1.5, Qt.PenStyle.DashLine))
        p.setBrush(QColor(255, 214, 10, 30))
        if self.shape == "ellipse":
            p.drawEllipse(r)
        else:
            p.drawRect(r)

    def finish(self, x0, y0, x1, y1):
        raise NotImplementedError


class GridRectTool(RectTool):
    name = "grid_rect"
    hint = "Create TMA grid (rectangle): drag a rectangle over the cores. Esc cancels."

    def finish(self, x0, y0, x1, y1):
        corners = self.v.vt.to_slide_array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]]).tolist()
        self.v.finish_tool()
        self.v.request_grid.emit({"corners": corners})


class RegionTool(RectTool):
    name = "region"
    hint = "Export region: drag a rectangle. Esc cancels."

    def finish(self, x0, y0, x1, y1):
        poly = self.v.vt.to_slide_array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]])
        self.v.finish_tool()
        self.v.request_region.emit(poly)


class CoreShapeTool(RectTool):
    """Method D: place individual elliptical/circular or rectangular cores (stays active)."""
    name = "core_shape"

    def __init__(self, viewer, shape="ellipse"):
        super().__init__(viewer)
        self.shape = shape
        self.hint = (f"Place {shape} core: drag its bounding box (repeat for more cores). "
                     "Hold Shift for a circle/square. Esc to finish.")

    def move(self, e):
        if getattr(self, "p0", None) is not None and e.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            d = e.position() - self.p0
            s = max(abs(d.x()), abs(d.y()))
            self.p1 = self.p0 + QPointF(math.copysign(s, d.x() or 1), math.copysign(s, d.y() or 1))
            self.v.viewport().update()
            return
        super().move(e)

    def release(self, e):
        if getattr(self, "p0", None) is not None and e.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            p0, p1 = self.p0, self.p1
            self.p0 = None
            x0, x1 = sorted((p0.x(), p1.x()))
            y0, y1 = sorted((p0.y(), p1.y()))
            if x1 - x0 >= 6:
                self.finish(x0, y0, x1, y1)
            self.v.viewport().update()
            return
        super().release(e)

    def finish(self, x0, y0, x1, y1):
        vt = self.v.vt
        cx, cy = vt.to_slide((x0 + x1) / 2, (y0 + y1) / 2)
        s = vt.state.scale
        a = vt.to_slide(1, 0)
        o = vt.to_slide(0, 0)
        ang = math.degrees(math.atan2(a[1] - o[1], a[0] - o[0])) % 360.0
        k = Core(shape="ellipse" if self.shape == "ellipse" else "rect", cx=cx, cy=cy,
                 rx=(x1 - x0) / 2 / s, ry=(y1 - y0) / 2 / s, angle=ang, modified=True)
        self.v.request_core.emit(k)


# ===================================================================================== point-based tools
class PolygonTool(Tool):
    """Click vertices; double-click or Enter finishes; Backspace removes the last point."""

    def __init__(self, viewer, on_finish, hint="", keep_active=False, min_points=3):
        super().__init__(viewer)
        self.pts: list = []
        self.on_finish = on_finish
        self.hint = hint or "Click polygon vertices; double-click or Enter to finish; Esc cancels."
        self.keep_active = keep_active
        self.min_points = min_points
        self.hover = None

    def activate(self):
        self.pts = []
        super().activate()

    def press(self, e):
        if e.button() == LEFT:
            self.pts.append(self.slide(e.position()))
            self.v.viewport().update()

    def move(self, e):
        self.hover = e.position()
        if self.pts:
            self.v.viewport().update()

    def double_click(self, e):
        # the second click of a double-click already added a (duplicate) point
        if len(self.pts) >= 2 and math.dist(self.pts[-1], self.pts[-2]) * self.v.vt.state.scale < 4:
            self.pts.pop()
        self._finish()

    def _finish(self):
        if len(self.pts) >= self.min_points:
            pts, self.pts = self.pts, []
            self.on_finish(pts)
        else:
            self.pts = []
        self.v.viewport().update()
        if not self.keep_active:
            self.v.finish_tool()

    def key(self, e) -> bool:
        k = e.key()
        if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._finish()
            return True
        if k == Qt.Key.Key_Backspace and self.pts:
            self.pts.pop()
            self.v.viewport().update()
            return True
        if k == Qt.Key.Key_Escape:
            self.pts = []
            self.v.finish_tool()
            return True
        return False

    def paint(self, p):
        if not self.pts:
            return
        pts = [self.view(*q) for q in self.pts]
        if self.hover is not None:
            pts.append(self.hover)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(QPen(QColor("#ffd60a"), 1.5, Qt.PenStyle.DashLine))
        p.setBrush(QColor(255, 214, 10, 25))
        p.drawPolygon(QPolygonF(pts)) if self.min_points >= 3 else p.drawPolyline(QPolygonF(pts))
        p.setPen(QPen(QColor("#000000"), 1))
        p.setBrush(QColor("#ffd60a"))
        for q in pts[:len(self.pts)]:
            p.drawEllipse(q, 3.5, 3.5)


class GridCornersTool(PolygonTool):
    """Method B: click the four corners of the array (any order)."""
    name = "grid_corners"

    def __init__(self, viewer):
        super().__init__(viewer, self._done, "Create TMA grid (corners): click the 4 outer corners of the array "
                         "(centres of the corner cores' cells). Esc cancels.", min_points=4)

    def press(self, e):
        super().press(e)
        if len(self.pts) == 4:
            self._finish()

    def _done(self, pts):
        vt = self.v.vt
        V = vt.to_view_array(pts[:4])
        c = V.mean(axis=0)
        order = np.argsort(np.arctan2(V[:, 1] - c[1], V[:, 0] - c[0]))  # TL, TR, BR, BL on screen
        corners = [list(pts[i]) for i in order]
        self.v.request_grid.emit({"corners": corners})


class LineTool(Tool):
    """Method C: draw grid lines by dragging.

    mode "new": collect horizontal and vertical lines, Enter/double-click builds a grid
    whose outer lines form the frame and inner lines the (possibly uneven, tilted) boundaries.
    mode "insert": each drawn line is inserted into the selected grid.
    """
    name = "lines"

    def __init__(self, viewer, mode="new"):
        super().__init__(viewer)
        self.mode = mode
        self.lines: list = []
        self.p0 = None
        self.p1 = None
        self.hint = ("Draw grid lines: drag along each row and column boundary including the outer "
                     "frame lines; Enter or double-click builds the grid. Esc cancels."
                     if mode == "new" else
                     "Insert grid line: drag a line across the selected grid. Esc to finish.")

    def activate(self):
        self.lines = []
        super().activate()

    def press(self, e):
        if e.button() == LEFT:
            self.p0 = self.p1 = e.position()

    def move(self, e):
        if self.p0 is not None:
            self.p1 = e.position()
            self.v.viewport().update()

    def release(self, e):
        if self.p0 is None or e.button() != LEFT:
            return
        p0, p1 = self.p0, e.position()
        self.p0 = None
        if math.hypot(p1.x() - p0.x(), p1.y() - p0.y()) < 10:
            self.v.viewport().update()
            return
        a, b = self.slide(p0), self.slide(p1)
        if self.mode == "insert":
            self._insert(a, b)
        else:
            self.lines.append((a, b))
        self.v.viewport().update()

    def double_click(self, e):
        if self.mode == "new":
            self._build()

    def key(self, e) -> bool:
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.mode == "new":
            self._build()
            return True
        if e.key() == Qt.Key.Key_Backspace and self.lines:
            self.lines.pop()
            self.v.viewport().update()
            return True
        if e.key() == Qt.Key.Key_Escape:
            self.lines = []
            self.v.finish_tool()
            return True
        return False

    def _insert(self, a, b):
        g = self.v.selected_grid_object()
        if g is None or g.locked:
            self.v.message.emit("Select an unlocked grid first.")
            return
        ua, va = g.xy_to_uv(*a)
        ub, vb = g.xy_to_uv(*b)
        name = self.v.doc.name
        if abs(vb - va) >= abs(ub - ua):
            s = (ub - ua) / (vb - va)
            ut, ubm = ua + s * (0 - va), ua + s * (1 - va)
            if not (0 < ut < 1 and 0 < ubm < 1):
                self.v.message.emit("The line must cross the grid between its left and right edges.")
                return
            self.v.doc.edit("Insert column line", lambda: g.insert_col_line(ut, ubm, name))
        else:
            s = (vb - va) / (ub - ua)
            vl, vr = va + s * (0 - ua), va + s * (1 - ua)
            if not (0 < vl < 1 and 0 < vr < 1):
                self.v.message.emit("The line must cross the grid between its top and bottom edges.")
                return
            self.v.doc.edit("Insert row line", lambda: g.insert_row_line(vl, vr, name))

    def _build(self):
        res = build_grid_from_lines(self.lines, self.v.vt)
        if isinstance(res, str):
            self.v.message.emit(res)
            return
        self.lines = []
        self.v.finish_tool()
        self.v.request_grid.emit(res)

    def paint(self, p):
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(QPen(QColor("#ffd60a"), 2.0))
        for a, b in self.lines:
            p.drawLine(self.view(*a), self.view(*b))
        if self.p0 is not None:
            p.setPen(QPen(QColor("#ffd60a"), 1.5, Qt.PenStyle.DashLine))
            p.drawLine(self.p0, self.p1)


def build_grid_from_lines(lines, vt):
    """Return a grid specification dict from drawn lines (slide coords) or an error message."""
    hs, vs = [], []
    for a, b in lines:
        va, vb = vt.to_view(*a), vt.to_view(*b)
        if abs(vb[0] - va[0]) >= abs(vb[1] - va[1]):
            hs.append((a, b, (va[1] + vb[1]) / 2))
        else:
            vs.append((a, b, (va[0] + vb[0]) / 2))
    if len(hs) < 2 or len(vs) < 2:
        return "Draw at least two horizontal and two vertical lines (the outer frame)."
    hs.sort(key=lambda t: t[2])
    vs.sort(key=lambda t: t[2])
    top, bottom, left, right = hs[0], hs[-1], vs[0], vs[-1]
    TL = line_intersection(top[0], top[1], left[0], left[1])
    TR = line_intersection(top[0], top[1], right[0], right[1])
    BR = line_intersection(bottom[0], bottom[1], right[0], right[1])
    BL = line_intersection(bottom[0], bottom[1], left[0], left[1])
    if None in (TL, TR, BR, BL):
        return "Frame lines are parallel; redraw them."
    g = TMAGrid(rows=len(hs) - 1, cols=len(vs) - 1, corners=[list(TL), list(TR), list(BR), list(BL)])
    col_lines = []
    for i, (a, b, _) in enumerate(vs):
        if i == 0:
            col_lines.append([0.0, 0.0])
            continue
        if i == len(vs) - 1:
            col_lines.append([1.0, 1.0])
            continue
        pt = line_intersection(a, b, TL, TR)
        pb = line_intersection(a, b, BL, BR)
        if pt is None or pb is None:
            return "A column line is parallel to the frame."
        col_lines.append([min(max(g.xy_to_uv(*pt)[0], 0.0), 1.0), min(max(g.xy_to_uv(*pb)[0], 0.0), 1.0)])
    row_lines = []
    for i, (a, b, _) in enumerate(hs):
        if i == 0:
            row_lines.append([0.0, 0.0])
            continue
        if i == len(hs) - 1:
            row_lines.append([1.0, 1.0])
            continue
        pl = line_intersection(a, b, TL, BL)
        pr = line_intersection(a, b, TR, BR)
        if pl is None or pr is None:
            return "A row line is parallel to the frame."
        row_lines.append([min(max(g.xy_to_uv(*pl)[1], 0.0), 1.0), min(max(g.xy_to_uv(*pr)[1], 0.0), 1.0)])
    return {"corners": g.corners, "rows": g.rows, "cols": g.cols, "col_lines": col_lines, "row_lines": row_lines}


class SplitTool(Tool):
    name = "split"
    hint = "Split core: drag a line across the selected core. Esc cancels."

    def press(self, e):
        if e.button() == LEFT:
            self.p0 = self.p1 = e.position()

    def move(self, e):
        if getattr(self, "p0", None) is not None:
            self.p1 = e.position()
            self.v.viewport().update()

    def release(self, e):
        if getattr(self, "p0", None) is None:
            return
        a, b = self.slide(self.p0), self.slide(e.position())
        self.p0 = None
        cores = self.v.selected_core_objects()
        if len(cores) != 1:
            self.v.message.emit("Select exactly one core to split.")
            self.v.finish_tool()
            return
        k = cores[0]
        res = split_core(k, a, b)
        if res is None:
            self.v.message.emit("The line does not split the core into two parts.")
            return
        k1, k2 = res
        tma = self.v.doc.tma

        def fn():
            container = tma.grid_of(k).cores if tma.grid_of(k) else tma.loose_cores
            i = container.index(k)
            container[i] = k1
            container.insert(i + 1, k2)
        self.v.doc.edit("Split core", fn)
        self.v.set_selection(self.v.sel_grid, [k1.uid, k2.uid])
        self.v.finish_tool()

    def key(self, e) -> bool:
        if e.key() == Qt.Key.Key_Escape:
            self.v.finish_tool()
            return True
        return False

    def paint(self, p):
        if getattr(self, "p0", None) is not None:
            p.setPen(QPen(QColor("#ff3b30"), 2.0, Qt.PenStyle.DashLine))
            p.drawLine(self.p0, self.p1)
