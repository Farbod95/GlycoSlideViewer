"""Multiresolution tile-based slide viewport.

Rendering strategy
------------------
* The viewport shows the slide through a pure coordinate transform (zoom, free
  rotation, flips).  Tiles are drawn with that transform; the slide is never
  rotated or resampled in memory, and each frame is drawn from the original tiles,
  so there is no cumulative interpolation.
* The pyramid level is chosen so that one level pixel maps to at least one device
  pixel (high-DPI aware); a coarser level is never stretched when a finer one is
  needed.  Beyond native resolution, level 0 is magnified (digital zoom).
* A whole-slide thumbnail and any cached coarser tiles are painted first, so the view
  never shows holes while finer tiles load asynchronously.
* Tiles carry a 1-pixel border from their neighbours, eliminating seams under
  rotation and smooth interpolation.
* The viewport widget can be a QOpenGLWidget (GPU-composited QPainter) or a plain
  raster widget (CPU fallback).
"""
from __future__ import annotations

import math
import time

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QImage, QPainter, QPen, QTransform
from PySide6.QtWidgets import QAbstractScrollArea, QWidget

from ..core.geometry import ViewTransform
from .overlays import TMADisplay, draw_scale_bar, draw_tma
from .tile_loader import TILE_SIZE, TileLoader, array_to_qimage

MAG_PRESETS = (1, 2, 5, 10, 20, 40, 60, 100)


def grid_handles(g, vt, detail: bool = True) -> list:
    out = []
    C = np.asarray(g.corners, float)
    V = vt.to_view_array(C)
    for i in range(4):
        out.append(("corner", i, (float(V[i, 0]), float(V[i, 1]))))
    for i in range(4):
        a, b = V[i], V[(i + 1) % 4]
        out.append(("edge", i, (float((a[0] + b[0]) / 2), float((a[1] + b[1]) / 2))))
    cx, cy = vt.to_view(*g.center())
    top = (V[0] + V[1]) / 2
    d = top - np.array([cx, cy])
    n = np.linalg.norm(d)
    d = d / n if n > 1e-6 else np.array([0.0, -1.0])
    out.append(("rotate", 0, (float(top[0] + d[0] * 30), float(top[1] + d[1] * 30))))
    out.append(("move", 0, (cx, cy)))
    if detail:
        pw = vt.state.scale * g.width / max(1, g.cols)
        ph = vt.state.scale * g.height / max(1, g.rows)
        if pw > 24:
            for c in range(1, g.cols):
                ut, ub = g.col_lines[c]
                out.append(("colend", (c, 0), vt.to_view(*g.uv_to_xy(ut, 0))))
                out.append(("colend", (c, 1), vt.to_view(*g.uv_to_xy(ub, 1))))
                out.append(("colmid", c, vt.to_view(*g.uv_to_xy((ut + ub) / 2, 0.5))))
        if ph > 24:
            for r in range(1, g.rows):
                vl, vr = g.row_lines[r]
                out.append(("rowend", (r, 0), vt.to_view(*g.uv_to_xy(0, vl))))
                out.append(("rowend", (r, 1), vt.to_view(*g.uv_to_xy(1, vr))))
                out.append(("rowmid", r, vt.to_view(*g.uv_to_xy(0.5, (vl + vr) / 2))))
    return out


class SlideViewer(QAbstractScrollArea):
    view_changed = Signal()
    cursor_moved = Signal(object)          # (x, y) in slide coords or None
    selection_changed = Signal()
    tile_status = Signal()
    tool_finished = Signal()
    request_grid = Signal(object)          # corners (4x2 list) for a new grid
    request_core = Signal(object)          # Core proposal from placement tool
    request_region = Signal(object)        # slide-space polygon of a selected region
    context_requested = Signal(object, object)   # slide point, global QPoint
    message = Signal(str)
    compare_changed = Signal()

    def __init__(self, doc, cache, settings, parent=None, use_gl: bool = False):
        super().__init__(parent)
        self.doc = doc
        self.reader = doc.reader
        self.settings = settings
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFrameShape(QAbstractScrollArea.Shape.NoFrame)
        self.gl_active = False
        if use_gl:
            self.enable_gl(True)
        vp = self.viewport()
        vp.setMouseTracking(True)
        vp.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(200, 150)

        self.vt = ViewTransform(doc.view)
        self.loader = TileLoader(self.reader, doc.uid, cache, workers=int(settings.get("tile_workers", 4)))
        self.loader.tile_ready.connect(self._on_tile)
        self.cache = cache
        self.thumb = array_to_qimage(doc.thumbnail) if doc.thumbnail is not None else None

        self.interpolate = True
        self.show_scale_bar = True
        self.missing_style = settings.get("missing_region", "white")
        self.background = QColor(settings.get("viewer_background", "#2b2d31"))
        self.display = TMADisplay()
        self.sensitivity = float(settings.get("zoom_sensitivity", 1.0))
        self.min_scale = 1e-4
        self.max_scale = 64.0
        self.current_level = 0
        self.compare_mode = "off"         # off | split | original
        self.compare_split = 0.5          # divider position (fraction of the width)
        self._drag_split = False

        self.sel_grid: str | None = None
        self.sel_cores: set[str] = set()
        self.sel_line = None           # ("col"|"row", grid_uid, index)

        self.history: list = []
        self.history_pos = -1
        self._hist_timer = QTimer(self, singleShot=True, interval=700, timeout=self._record_history)
        self._repaint_timer = QTimer(self, singleShot=True, interval=16, timeout=self.viewport().update)
        self._pan_velocity = (0.0, 0.0)
        self._last_paint_ms = 0.0

        from ..ui.tools import SelectTool
        self.default_tool = SelectTool(self)
        self.tool = self.default_tool
        self.doc.tma_changed.connect(self._on_tma_changed)

    # ------------------------------------------------------------------ GL
    def enable_gl(self, on: bool) -> bool:
        if on:
            try:
                from PySide6.QtOpenGLWidgets import QOpenGLWidget
                w = QOpenGLWidget()
                self.setViewport(w)
                self.gl_active = True
            except Exception:
                self.setViewport(QWidget())
                self.gl_active = False
        else:
            self.setViewport(QWidget())
            self.gl_active = False
        vp = self.viewport()
        vp.setMouseTracking(True)
        vp.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        return self.gl_active

    # ------------------------------------------------------------------ lifecycle
    def shutdown(self) -> None:
        try:
            self.loader.tile_ready.disconnect(self._on_tile)
        except Exception:
            pass
        self.loader.shutdown()

    def _on_tile(self, key) -> None:
        if not self._repaint_timer.isActive():
            self._repaint_timer.start()
        self.tile_status.emit()

    def _on_tma_changed(self) -> None:
        # drop selections that no longer exist (undo/redo)
        if self.sel_grid and self.doc.tma.grid(self.sel_grid) is None:
            self.sel_grid = None
        self.sel_cores = {u for u in self.sel_cores if self.doc.tma.core(u) is not None}
        self.viewport().update()

    # ------------------------------------------------------------------ view ops
    @property
    def dpr(self) -> float:
        return float(self.viewport().devicePixelRatioF() or 1.0)

    def _sync_size(self) -> None:
        self.vt.width = max(1, self.viewport().width())
        self.vt.height = max(1, self.viewport().height())

    def fit(self) -> None:
        self._sync_size()
        w, h = self.reader.dimensions
        self.vt.fit(w, h)
        self.min_scale = min(self.vt.state.scale * 0.25, 1.0)
        self._changed()

    def ensure_initial_view(self) -> None:
        self._sync_size()
        w, h = self.reader.dimensions
        tmp = ViewTransform(self.vt.state.copy(), self.vt.width, self.vt.height)
        tmp.fit(w, h)
        self.min_scale = min(tmp.state.scale * 0.25, 1.0)
        if not self.doc.view_initialised:
            self.vt.fit(w, h)
            self.doc.view_initialised = True
        self._changed()

    def zoom_by(self, factor: float, vx: float | None = None, vy: float | None = None) -> None:
        self._sync_size()
        if vx is None:
            vx, vy = self.vt.width / 2, self.vt.height / 2
        self.vt.zoom_at(factor, vx, vy, self.min_scale, self.max_scale)
        self._changed()

    def set_scale(self, scale: float) -> None:
        self._sync_size()
        self.vt.state.scale = min(max(scale, self.min_scale), self.max_scale)
        self._changed()

    def actual_pixels(self) -> None:
        """One level-0 pixel per *device* pixel (true 1:1 on high-DPI screens)."""
        self.set_scale(1.0 / self.dpr)

    def pan_by_view(self, dx: float, dy: float) -> None:
        self.vt.pan_view(dx, dy)
        self._changed()

    def center_on(self, x: float, y: float, scale: float | None = None) -> None:
        self._sync_size()
        self.vt.state.cx, self.vt.state.cy = float(x), float(y)
        if scale is not None:
            self.vt.state.scale = min(max(scale, self.min_scale), self.max_scale)
        self._changed()

    def zoom_to_box(self, x0, y0, x1, y1, margin: float = 1.3) -> None:
        self._sync_size()
        w, h = max(1.0, x1 - x0), max(1.0, y1 - y0)
        t = math.radians(self.vt.state.rotation)
        bw = abs(w * math.cos(t)) + abs(h * math.sin(t))
        bh = abs(w * math.sin(t)) + abs(h * math.cos(t))
        s = min(self.vt.width / (bw * margin), self.vt.height / (bh * margin))
        self.center_on((x0 + x1) / 2, (y0 + y1) / 2, s)

    def set_rotation(self, deg: float) -> None:
        self.vt.set_rotation(deg)
        self._changed()

    def rotate_by(self, deg: float) -> None:
        self.set_rotation(self.vt.state.rotation + deg)

    def set_flip(self, h: bool | None = None, v: bool | None = None) -> None:
        if h is not None:
            self.vt.state.flip_h = bool(h)
        if v is not None:
            self.vt.state.flip_v = bool(v)
        self._changed()

    def _changed(self) -> None:
        self.viewport().update()
        self.view_changed.emit()
        self._hist_timer.start()

    # ------------------------------------------------------------------ magnification
    def native_magnification(self) -> tuple[float | None, str]:
        """Scanner (optical) magnification of level 0 and how it was obtained."""
        if self.doc.objective_power:
            return float(self.doc.objective_power), "scanner metadata"
        cal = self.doc.calibration
        if cal.valid:
            return 10.0 / cal.mpp, "estimated from µm/px (0.25 µm/px ≈ 40×)"
        return None, "unknown"

    def magnification(self) -> float | None:
        native, _ = self.native_magnification()
        if native is None:
            return None
        return native * self.vt.state.scale * self.dpr

    def set_magnification(self, mag: float) -> None:
        native, _ = self.native_magnification()
        if native is None:
            self.set_scale(mag / 40.0 / self.dpr)   # relative: 40x preset == native
            return
        self.set_scale(mag / native / self.dpr)

    def is_digital_zoom(self) -> bool:
        return self.vt.state.scale * self.dpr > 1.0001

    # ------------------------------------------------------------------ history
    def _record_history(self) -> None:
        st = self.vt.state.copy()
        if self.history_pos >= 0:
            last = self.history[self.history_pos]
            if (abs(last.cx - st.cx) < 1 and abs(last.cy - st.cy) < 1 and abs(last.scale / st.scale - 1) < 1e-3
                    and last.rotation == st.rotation):
                return
        self.history = self.history[:self.history_pos + 1]
        self.history.append(st)
        if len(self.history) > 200:
            self.history.pop(0)
        self.history_pos = len(self.history) - 1

    def history_back(self) -> None:
        if self.history_pos > 0:
            self.history_pos -= 1
            self._apply_state(self.history[self.history_pos])

    def history_forward(self) -> None:
        if self.history_pos < len(self.history) - 1:
            self.history_pos += 1
            self._apply_state(self.history[self.history_pos])

    def _apply_state(self, st) -> None:
        s = self.vt.state
        s.cx, s.cy, s.scale, s.rotation, s.flip_h, s.flip_v = st.cx, st.cy, st.scale, st.rotation, st.flip_h, st.flip_v
        self.viewport().update()
        self.view_changed.emit()

    # ------------------------------------------------------------------ selection
    def set_selection(self, grid: str | None = None, cores=None, line=None, emit: bool = True) -> None:
        self.sel_grid = grid
        self.sel_cores = set(cores or [])
        self.sel_line = line
        self.viewport().update()
        if emit:
            self.selection_changed.emit()

    def selected_core_objects(self) -> list:
        return [k for k in (self.doc.tma.core(u) for u in self.sel_cores) if k is not None]

    def selected_grid_object(self):
        return self.doc.tma.grid(self.sel_grid)

    def set_tool(self, tool) -> None:
        if self.tool is not None and self.tool is not tool:
            self.tool.deactivate()
        self.tool = tool or self.default_tool
        self.tool.activate()
        self.viewport().setCursor(self.tool.cursor())
        self.viewport().update()

    def finish_tool(self) -> None:
        self.set_tool(self.default_tool)
        self.tool_finished.emit()

    # ------------------------------------------------------------------ painting
    def level_for_scale(self) -> int:
        ds = 1.0 / max(1e-9, self.vt.state.scale * self.dpr)
        return self.reader.best_level_for_downsample(ds)

    def _qtransform(self) -> QTransform:
        m = self.vt.matrix()
        return QTransform(m[0, 0], m[1, 0], m[0, 1], m[1, 1], m[0, 2], m[1, 2])

    def _visible_tiles(self, level: int, expand_view: float = 0.0, shift=(0.0, 0.0)):
        """Tiles of *level* intersecting the (optionally expanded/shifted) viewport."""
        ds = self.reader.level_downsamples[level]
        lw, lh = self.reader.level_dimensions[level]
        W, H = self.vt.width, self.vt.height
        ex = expand_view
        poly = self.vt.to_slide_array([[-ex + shift[0], -ex + shift[1]], [W + ex + shift[0], -ex + shift[1]],
                                       [W + ex + shift[0], H + ex + shift[1]], [-ex + shift[0], H + ex + shift[1]]])
        x0, y0 = poly.min(axis=0)
        x1, y1 = poly.max(axis=0)
        T = TILE_SIZE * ds
        ntx, nty = int(math.ceil(lw / TILE_SIZE)), int(math.ceil(lh / TILE_SIZE))
        tx0, ty0 = max(0, int(x0 // T)), max(0, int(y0 // T))
        tx1, ty1 = min(ntx - 1, int(x1 // T)), min(nty - 1, int(y1 // T))
        if tx1 < tx0 or ty1 < ty0:
            return []
        if (tx1 - tx0 + 1) * (ty1 - ty0 + 1) > 6000:
            return []
        txs, tys = np.meshgrid(np.arange(tx0, tx1 + 1), np.arange(ty0, ty1 + 1))
        txs, tys = txs.ravel(), tys.ravel()
        # precise test: tile rectangle (in view space) overlaps the viewport rectangle
        corners = np.stack([np.stack([txs * T, tys * T], 1), np.stack([(txs + 1) * T, tys * T], 1),
                            np.stack([(txs + 1) * T, (tys + 1) * T], 1), np.stack([txs * T, (tys + 1) * T], 1)], 1)
        v = self.vt.to_view_array(corners.reshape(-1, 2)).reshape(-1, 4, 2)
        vmin, vmax = v.min(axis=1), v.max(axis=1)
        ok = ((vmax[:, 0] >= -ex + shift[0]) & (vmin[:, 0] <= W + ex + shift[0]) &
              (vmax[:, 1] >= -ex + shift[1]) & (vmin[:, 1] <= H + ex + shift[1]))
        ctr = (vmin + vmax) / 2
        dist = np.hypot(ctr[:, 0] - W / 2 - shift[0], ctr[:, 1] - H / 2 - shift[1])
        return [(float(dist[i]), int(txs[i]), int(tys[i])) for i in np.nonzero(ok)[0]]

    def _draw_tile(self, p: QPainter, value, level: int, tx: int, ty: int) -> None:
        """Draw one tile clipped to its own cell.

        The image carries a 1-px border from its neighbours, so interpolation at the
        cell edge samples the true neighbouring pixels; the clip makes adjacent cells
        partition the screen exactly (no gaps, no double painting)."""
        img, ox, oy = value
        ds = self.reader.level_downsamples[level]
        lw, lh = self.reader.level_dimensions[level]
        cx0, cy0 = tx * TILE_SIZE, ty * TILE_SIZE
        cx1, cy1 = min(lw, cx0 + TILE_SIZE), min(lh, cy0 + TILE_SIZE)
        p.setClipRect(QRectF(cx0 * ds, cy0 * ds, (cx1 - cx0) * ds, (cy1 - cy0) * ds))
        p.drawImage(QRectF(ox * ds, oy * ds, img.width() * ds, img.height() * ds), img)

    def _paint_slide(self, p: QPainter):
        """Draw the slide layer (background, overview, tiles) with painter *p*.

        Returns (level, target tiles, missing tiles)."""
        W0, H0 = self.reader.dimensions
        p.fillRect(QRectF(0, 0, self.vt.width, self.vt.height), self.background)
        p.save()
        p.setTransform(self._qtransform(), True)
        if self.missing_style == "white":
            p.fillRect(QRectF(0, 0, W0, H0), QColor(255, 255, 255))
        elif self.missing_style == "checker":
            p.fillRect(QRectF(0, 0, W0, H0), QColor(205, 205, 205))
        smooth = self.interpolate or self.vt.state.scale * self.dpr < 1.0
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, smooth)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        if self.thumb is not None:
            p.drawImage(QRectF(0, 0, W0, H0), self.thumb)
        L = self.level_for_scale()
        self.current_level = L
        loader = self.loader
        target = self._visible_tiles(L)
        missing = [(d, tx, ty) for d, tx, ty in target if self.cache.peek(loader.key(L, tx, ty)) is None]
        if missing:
            # Coarser cached tiles fill the gaps while the target level loads.
            for lvl in range(self.reader.level_count - 1, L, -1):
                for _, tx, ty in self._visible_tiles(lvl):
                    v = self.cache.peek(loader.key(lvl, tx, ty))
                    if v is not None:
                        self._draw_tile(p, v, lvl, tx, ty)
        for _, tx, ty in target:
            v = self.cache.get(loader.key(L, tx, ty))
            if v is not None:
                self._draw_tile(p, v, L, tx, ty)
        p.setClipping(False)
        p.restore()
        return L, target, missing

    def _paint_adjusted(self, p: QPainter):
        """Render the slide layer off-screen, then show it adjusted / original / split.

        Adjustments act on this display frame only; tiles, cache and source stay original."""
        dpr = self.dpr
        dw = max(1, int(round(self.vt.width * dpr)))
        dh = max(1, int(round(self.vt.height * dpr)))
        frame = QImage(dw, dh, QImage.Format.Format_RGBA8888_Premultiplied)
        frame.setDevicePixelRatio(dpr)
        fp = QPainter(frame)
        res = self._paint_slide(fp)
        fp.end()
        mode = self.compare_mode
        adj = self.doc.adjustments
        p.drawImage(QPointF(0, 0), frame)             # original (also the area outside the slide)
        if mode == "original" or not adj.active:
            return res
        # Adjusted pixels are drawn only inside the slide outline: the workspace background
        # and other interface areas are never adjusted.
        W0, H0 = self.reader.dimensions
        p.save()
        p.setTransform(self._qtransform())
        p.setClipRect(QRectF(0, 0, W0, H0))
        p.resetTransform()
        a = np.frombuffer(frame.constBits(), np.uint8).reshape(dh, frame.bytesPerLine())[:, :dw * 4]
        a = a.reshape(dh, dw, 4)
        x0 = int(round(self.compare_split * dw)) if mode == "split" else 0
        x0 = min(max(x0, 0), dw)
        if x0 < dw:
            sub = adj.apply(np.ascontiguousarray(a[:, x0:]))
            qi = QImage(sub.data, sub.shape[1], sub.shape[0], 4 * sub.shape[1],
                        QImage.Format.Format_RGBA8888_Premultiplied)
            qi.setDevicePixelRatio(dpr)
            p.drawImage(QPointF(x0 / dpr, 0), qi)    # *sub* stays alive until drawn
        p.restore()
        return res

    def _paint_compare_ui(self, p: QPainter) -> None:
        from .overlays import draw_text_halo
        W, H = self.vt.width, self.vt.height
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if self.compare_mode == "split":
            x = self.compare_split * W
            p.setPen(QPen(QColor(0, 0, 0, 160), 3))
            p.drawLine(QPointF(x, 0), QPointF(x, H))
            p.setPen(QPen(QColor("#ffffff"), 1.5))
            p.drawLine(QPointF(x, 0), QPointF(x, H))
            p.setBrush(QColor("#ffffff"))
            p.setPen(QPen(QColor(0, 0, 0), 1))
            p.drawEllipse(QPointF(x, H / 2), 7, 7)
            draw_text_halo(p, x - 70, 18, "Original", QColor("#ffffff"), 12, align_center=False)
            draw_text_halo(p, x + 12, 18, "Adjusted" if self.doc.adjustments.active else "Adjusted (none)",
                           QColor("#ffd60a"), 12, align_center=False)
        elif self.compare_mode == "original" and self.doc.adjustments.active:
            draw_text_halo(p, 12, 18, "ORIGINAL (adjustments hidden)", QColor("#ffffff"), 12, align_center=False)
        elif self.doc.adjustments.active:
            draw_text_halo(p, 12, 18, "Adjusted display", QColor("#ffd60a"), 11, align_center=False)

    def paintEvent(self, event) -> None:
        t0 = time.perf_counter()
        self._sync_size()
        p = QPainter(self.viewport())
        if self.doc.adjustments.active or self.compare_mode == "split":
            L, target, missing = self._paint_adjusted(p)
        else:
            L, target, missing = self._paint_slide(p)
        loader = self.loader

        # ---- overlays (view space) - never affected by image adjustments
        draw_tma(p, self.vt, self.doc, self.display, self.sel_grid, self.sel_cores, self.sel_line,
                 lambda g: grid_handles(g, self.vt))
        if self.show_scale_bar:
            draw_scale_bar(p, self.vt, self.doc, True)
        self._paint_compare_ui(p)
        self.tool.paint(p)
        p.end()

        # ---- tile requests: visible first, then predictive prefetch
        req = [(d, loader.key(L, tx, ty)) for d, tx, ty in missing]
        vx, vy = self._pan_velocity
        ring = self._visible_tiles(L, expand_view=TILE_SIZE * 0.75, shift=(-vx * 0.4, -vy * 0.4))
        have = {(tx, ty) for _, tx, ty in target}
        req += [(1e6 + d, loader.key(L, tx, ty)) for d, tx, ty in ring if (tx, ty) not in have]
        if L + 1 < self.reader.level_count:
            req += [(2e6 + d, loader.key(L + 1, tx, ty)) for d, tx, ty in self._visible_tiles(L + 1)]
        loader.request(req)
        self._last_paint_ms = (time.perf_counter() - t0) * 1000
        self.tile_status.emit()

    def set_compare_mode(self, mode: str) -> None:
        self.compare_mode = mode if mode in ("off", "split", "original") else "off"
        self.viewport().update()
        self.compare_changed.emit()

    def render_to_image(self, w: int, h: int) -> QImage:
        """Render the current view off-screen (used by tests)."""
        img = QImage(w, h, QImage.Format.Format_ARGB32)
        self.viewport().resize(w, h)
        self.viewport().render(img)
        return img

    # ------------------------------------------------------------------ events
    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        old_w, old_h = self.vt.width, self.vt.height
        self._sync_size()
        if (old_w, old_h) != (self.vt.width, self.vt.height):
            self.view_changed.emit()

    def wheelEvent(self, e) -> None:
        dy = e.angleDelta().y() or e.angleDelta().x()
        pos = e.position()
        if e.modifiers() & Qt.KeyboardModifier.AltModifier:
            step = 0.1 if e.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1.0
            self.rotate_by(step * (1 if dy > 0 else -1))
            return
        factor = math.pow(1.0015, dy * self.sensitivity)
        self.zoom_by(factor, pos.x(), pos.y())

    def _near_divider(self, pos) -> bool:
        return (self.compare_mode == "split"
                and abs(pos.x() - self.compare_split * self.vt.width) <= 6)

    def mousePressEvent(self, e) -> None:
        self.setFocus()
        if e.button() == Qt.MouseButton.LeftButton and self._near_divider(e.position()):
            self._drag_split = True
            return
        if e.button() == Qt.MouseButton.MiddleButton:
            self._mid_pan = e.position()
            return
        if e.button() == Qt.MouseButton.RightButton and self.tool is self.default_tool:
            x, y = self.vt.to_slide(e.position().x(), e.position().y())
            self.context_requested.emit((x, y), e.globalPosition().toPoint())
            return
        self.tool.press(e)

    def mouseMoveEvent(self, e) -> None:
        pos = e.position()
        x, y = self.vt.to_slide(pos.x(), pos.y())
        W0, H0 = self.reader.dimensions
        self.cursor_moved.emit((x, y) if 0 <= x < W0 and 0 <= y < H0 else None)
        if self._drag_split:
            self.compare_split = min(max(pos.x() / max(1.0, self.vt.width), 0.0), 1.0)
            self.viewport().update()
            return
        if e.buttons() == Qt.MouseButton.NoButton and self._near_divider(pos):
            self.viewport().setCursor(QCursor(Qt.CursorShape.SplitHCursor))
            return
        if getattr(self, "_mid_pan", None) is not None:
            d = pos - self._mid_pan
            self._mid_pan = pos
            self.pan_by_view(d.x(), d.y())
            return
        self.tool.move(e)

    def mouseReleaseEvent(self, e) -> None:
        if self._drag_split:
            self._drag_split = False
            return
        if e.button() == Qt.MouseButton.MiddleButton:
            self._mid_pan = None
            return
        self.tool.release(e)

    def mouseDoubleClickEvent(self, e) -> None:
        self.tool.double_click(e)

    def keyPressEvent(self, e) -> None:
        if self.tool.key(e):
            return
        k = e.key()
        step = 10 if e.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1
        arrows = {Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0), Qt.Key.Key_Up: (0, -1), Qt.Key.Key_Down: (0, 1)}
        if k in arrows:
            dx, dy = arrows[k]
            if self.default_tool.nudge_selection(dx * step, dy * step):
                return
            self.pan_by_view(-dx * 60 * step, -dy * 60 * step)
            return
        if k == Qt.Key.Key_Escape:
            self.finish_tool() if self.tool is not self.default_tool else self.set_selection(None, [])
            return
        super().keyPressEvent(e)

    def leaveEvent(self, e) -> None:
        self.cursor_moved.emit(None)
        super().leaveEvent(e)
