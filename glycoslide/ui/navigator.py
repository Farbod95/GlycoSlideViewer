"""Slide overview navigator: whole-slide thumbnail with the current viewport outline."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QSizePolicy, QWidget


class Navigator(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.viewer = None
        self.setMinimumSize(160, 120)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self._drag = False

    def sizeHint(self):
        return QSize(280, 210)

    def set_viewer(self, viewer) -> None:
        if self.viewer is not None:
            try:
                self.viewer.view_changed.disconnect(self.update)
                self.viewer.doc.tma_changed.disconnect(self.update)
            except (RuntimeError, TypeError):
                pass
        self.viewer = viewer
        if viewer is not None:
            viewer.view_changed.connect(self.update)
            viewer.doc.tma_changed.connect(self.update)
        self.update()

    def _geom(self):
        v = self.viewer
        W0, H0 = v.reader.dimensions
        s = min((self.width() - 8) / W0, (self.height() - 8) / H0)
        ox = (self.width() - W0 * s) / 2
        oy = (self.height() - H0 * s) / 2
        return s, ox, oy

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), self.palette().base())
        v = self.viewer
        if v is None or v.thumb is None:
            p.setPen(self.palette().placeholderText().color())
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "No slide")
            return
        s, ox, oy = self._geom()
        W0, H0 = v.reader.dimensions
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        p.fillRect(QRectF(ox, oy, W0 * s, H0 * s), QColor(255, 255, 255))
        p.drawImage(QRectF(ox, oy, W0 * s, H0 * s), v.thumb)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        for g in v.doc.tma.grids:
            if not g.visible:
                continue
            pts = np.asarray(g.corners, float) * s + [ox, oy]
            p.setPen(QPen(QColor(g.color), 1.2))
            p.drawPolygon(QPolygonF([QPointF(*q) for q in pts]))
        poly = v.vt.visible_polygon() * s + [ox, oy]
        p.setPen(QPen(QColor("#ff3b30"), 1.8))
        p.setBrush(QColor(255, 59, 48, 30))
        p.drawPolygon(QPolygonF([QPointF(*q) for q in poly]))

    def _goto(self, pos):
        if self.viewer is None:
            return
        s, ox, oy = self._geom()
        self.viewer.center_on((pos.x() - ox) / s, (pos.y() - oy) / s)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag = True
            self._goto(e.position())

    def mouseMoveEvent(self, e):
        if self._drag:
            self._goto(e.position())

    def mouseReleaseEvent(self, e):
        self._drag = False

    def wheelEvent(self, e):
        if self.viewer is not None:
            self.viewer.zoom_by(1.0015 ** e.angleDelta().y())
