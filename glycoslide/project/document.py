"""An open slide together with its view state, TMA grids, bookmarks and undo history."""
from __future__ import annotations

import os
import uuid

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QUndoCommand, QUndoStack

from ..core.geometry import ViewState
from ..io.base import Calibration, SlideReader
from ..render.adjust import Adjustments
from ..tma.model import TMAState


class SnapshotCommand(QUndoCommand):
    """Undoable TMA edit stored as before/after snapshots of the slide's TMA state."""

    def __init__(self, doc: "SlideDocument", before: dict, after: dict, text: str):
        super().__init__(text)
        self.doc = doc
        self.before = before
        self.after = after
        self._first = True

    def redo(self):
        if self._first:      # the edit has already been applied interactively
            self._first = False
            return
        self.doc.restore_tma(self.after)

    def undo(self):
        self.doc.restore_tma(self.before)


class SlideDocument(QObject):
    tma_changed = Signal()
    calibration_changed = Signal()

    def __init__(self, reader: SlideReader, parent=None):
        super().__init__(parent)
        self.reader = reader
        self.uid = uuid.uuid4().hex[:12]
        self.path = os.path.abspath(reader.path)
        self.name = os.path.splitext(os.path.basename(reader.path))[0]
        if self.name.lower().endswith(".ome"):
            self.name = self.name[:-4]
        self.view = ViewState()
        self.view_initialised = False
        self.tma = TMAState()
        self.manual_calibration: Calibration | None = None
        self.bookmarks: list[dict] = []
        self.undo_stack = QUndoStack(self)
        self.thumbnail = None   # RGBA ndarray set by the loader
        self.adjustments = Adjustments()   # display-only, per slide
        self.dirty = False

    # ------------------------------------------------------------------ calibration
    @property
    def calibration(self) -> Calibration:
        if self.manual_calibration is not None and self.manual_calibration.valid:
            return self.manual_calibration
        return self.reader.calibration

    def set_manual_calibration(self, mpp: float | None) -> None:
        self.manual_calibration = Calibration(mpp, mpp, "manual") if mpp else None
        self.calibration_changed.emit()
        self.dirty = True

    @property
    def objective_power(self) -> float | None:
        return self.reader.objective_power

    def length_text(self, px: float, decimals: int = 1) -> str:
        cal = self.calibration
        if cal.valid:
            um = px * cal.mpp
            if um >= 1000:
                return f"{um / 1000:.{max(decimals, 2)}f} mm"
            return f"{um:.{decimals}f} µm"
        return f"{px:.0f} px"

    def area_text(self, px2: float) -> str:
        cal = self.calibration
        if cal.valid:
            um2 = px2 * cal.mpp_x * cal.mpp_y
            if um2 >= 1e6:
                return f"{um2 / 1e6:.4f} mm²"
            return f"{um2:.0f} µm²"
        return f"{px2:.0f} px²"

    # ------------------------------------------------------------------ TMA undo support
    def snapshot(self) -> dict:
        return self.tma.to_dict()

    def restore_tma(self, d: dict) -> None:
        self.tma = TMAState.from_dict(d)
        self.dirty = True
        self.tma_changed.emit()

    def commit(self, before: dict, text: str) -> None:
        after = self.snapshot()
        if after == before:
            return
        self.undo_stack.push(SnapshotCommand(self, before, after, text))
        self.dirty = True
        self.tma_changed.emit()

    def edit(self, text: str, fn) -> None:
        """Apply *fn()* as a single undoable TMA edit."""
        before = self.snapshot()
        fn()
        self.commit(before, text)

    # ------------------------------------------------------------------ serialisation
    def to_dict(self, project_dir: str | None = None) -> dict:
        rel = None
        if project_dir:
            try:
                rel = os.path.relpath(self.path, project_dir)
            except ValueError:   # different drive on Windows
                rel = None
        return {
            "path": self.path, "relative_path": rel, "name": self.name,
            "view": self.view.to_dict(),
            "rotation_deg": self.view.rotation,
            "manual_mpp": self.manual_calibration.mpp if self.manual_calibration else None,
            "metadata_mpp": [self.reader.calibration.mpp_x, self.reader.calibration.mpp_y],
            "level0_dimensions": list(self.reader.dimensions),
            "bookmarks": self.bookmarks,
            "display_adjustments": self.adjustments.to_dict(),
            "tma": self.tma.to_dict(),
        }

    def load_dict(self, d: dict) -> None:
        self.view = ViewState.from_dict(d.get("view", {}))
        self.view_initialised = "view" in d
        mpp = d.get("manual_mpp")
        self.manual_calibration = Calibration(mpp, mpp, "manual") if mpp else None
        self.bookmarks = list(d.get("bookmarks", []))
        self.adjustments = Adjustments.from_dict(d.get("display_adjustments"))
        self.tma = TMAState.from_dict(d.get("tma"))
        self.undo_stack.clear()
        self.dirty = False
