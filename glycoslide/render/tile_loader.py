"""Asynchronous, prioritised, cancellable tile loading."""
from __future__ import annotations

import heapq
import logging
import threading
import time

import numpy as np
from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QImage

from .cache import TileCache

log = logging.getLogger(__name__)

TILE_SIZE = 256
OVERLAP = 1   # each tile carries a 1-px border from its neighbours (prevents seams)


def array_to_qimage(arr: np.ndarray) -> QImage:
    arr = np.ascontiguousarray(arr)
    h, w = arr.shape[:2]
    img = QImage(arr.data, w, h, 4 * w, QImage.Format.Format_RGBA8888)
    return img.copy()  # detach from numpy buffer


class TileLoader(QObject):
    """Worker pool that reads tiles for one slide.

    ``request`` replaces the pending queue: tiles that are no longer wanted (because
    the user panned, zoomed or rotated) are dropped before being read.  Tiles
    already being decoded are allowed to finish and go to the shared cache.
    Cache values are ``(QImage, origin_x, origin_y)`` in level coordinates.
    """

    tile_ready = Signal(object)

    def __init__(self, reader, slide_uid: str, cache: TileCache, workers: int = 4, parent=None):
        super().__init__(parent)
        self.reader = reader
        self.uid = slide_uid
        self.cache = cache
        self._heap: list = []
        self._pending: set = set()
        self._inflight: set = set()
        self._failed: set = set()
        self._cv = threading.Condition()
        self._running = True
        self._lat: list[float] = []
        self.loaded_count = 0
        self._threads = [threading.Thread(target=self._run, name=f"tiles-{i}", daemon=True)
                         for i in range(max(1, workers))]
        for t in self._threads:
            t.start()

    # ------------------------------------------------------------------ API
    def key(self, level: int, tx: int, ty: int) -> tuple:
        return (self.uid, level, tx, ty)

    def request(self, items: list[tuple[float, tuple]]) -> None:
        with self._cv:
            self._heap = []
            self._pending = set()
            for prio, key in items:
                if key in self._pending or key in self._inflight or key in self._failed:
                    continue
                if self.cache.peek(key) is not None:
                    continue
                self._pending.add(key)
                self._heap.append((prio, key))
            heapq.heapify(self._heap)
            self._cv.notify_all()

    def cancel_all(self) -> None:
        with self._cv:
            self._heap = []
            self._pending.clear()

    @property
    def pending(self) -> int:
        return len(self._pending) + len(self._inflight)

    @property
    def mean_latency_ms(self) -> float:
        lat = self._lat[-200:]
        return 1000.0 * sum(lat) / len(lat) if lat else 0.0

    def shutdown(self) -> None:
        with self._cv:
            self._running = False
            self._heap = []
            self._cv.notify_all()
        for t in self._threads:
            t.join(timeout=2.0)

    # ------------------------------------------------------------------ worker
    def read_tile(self, level: int, tx: int, ty: int):
        lw, lh = self.reader.level_dimensions[level]
        x0 = max(0, tx * TILE_SIZE - OVERLAP)
        y0 = max(0, ty * TILE_SIZE - OVERLAP)
        x1 = min(lw, (tx + 1) * TILE_SIZE + OVERLAP)
        y1 = min(lh, (ty + 1) * TILE_SIZE + OVERLAP)
        arr = self.reader.read_region(level, x0, y0, x1 - x0, y1 - y0)
        return array_to_qimage(arr), x0, y0

    def _run(self) -> None:
        while True:
            with self._cv:
                while self._running and not self._heap:
                    self._cv.wait()
                if not self._running:
                    return
                _, key = heapq.heappop(self._heap)
                self._pending.discard(key)
                if self.cache.peek(key) is not None:
                    continue
                self._inflight.add(key)
            t0 = time.perf_counter()
            try:
                _, level, tx, ty = key
                value = self.read_tile(level, tx, ty)
                img = value[0]
                self.cache.put(key, value, img.sizeInBytes())
                self._lat.append(time.perf_counter() - t0)
                if len(self._lat) > 1000:
                    del self._lat[:500]
                self.loaded_count += 1
                ok = True
            except Exception as exc:
                log.warning("Tile %s could not be read: %s", key, exc)
                ok = False
            with self._cv:
                self._inflight.discard(key)
                if not ok:
                    self._failed.add(key)
            if ok and self._running:
                try:
                    self.tile_ready.emit(key)
                except RuntimeError:  # receiver deleted during shutdown
                    return
