"""Thread-safe, byte-budgeted LRU tile cache."""
from __future__ import annotations

import threading
from collections import OrderedDict


class TileCache:
    def __init__(self, max_bytes: int = 512 * 1024 * 1024):
        self._max = int(max_bytes)
        self._data: "OrderedDict[tuple, tuple[object, int]]" = OrderedDict()
        self._bytes = 0
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0

    @property
    def max_bytes(self) -> int:
        return self._max

    def set_max_bytes(self, n: int) -> None:
        with self._lock:
            self._max = int(n)
            self._evict()

    @property
    def used_bytes(self) -> int:
        return self._bytes

    def __len__(self) -> int:
        return len(self._data)

    def get(self, key):
        with self._lock:
            v = self._data.get(key)
            if v is None:
                self.misses += 1
                return None
            self._data.move_to_end(key)
            self.hits += 1
            return v[0]

    def peek(self, key):
        """Lookup without touching LRU order or statistics."""
        with self._lock:
            v = self._data.get(key)
            return None if v is None else v[0]

    def __contains__(self, key) -> bool:
        with self._lock:
            return key in self._data

    def put(self, key, value, nbytes: int) -> None:
        with self._lock:
            old = self._data.pop(key, None)
            if old is not None:
                self._bytes -= old[1]
            self._data[key] = (value, int(nbytes))
            self._bytes += int(nbytes)
            self._evict()

    def _evict(self) -> None:
        while self._bytes > self._max and len(self._data) > 1:
            _, (_, n) = self._data.popitem(last=False)
            self._bytes -= n

    def clear(self, prefix=None) -> None:
        with self._lock:
            if prefix is None:
                self._data.clear()
                self._bytes = 0
                return
            for k in [k for k in self._data if k[0] == prefix]:
                self._bytes -= self._data.pop(k)[1]
