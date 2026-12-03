"""Persistent application settings (QSettings with typed defaults)."""
from __future__ import annotations

import json

from PySide6.QtCore import QSettings

DEFAULTS = {
    "theme": "dark",
    "tile_cache_mb": 768,
    "tile_workers": 4,
    "use_gl": False,
    "apply_icc": True,
    "zoom_sensitivity": 1.0,
    "autosave_minutes": 3,
    "missing_region": "white",
    "viewer_background": "#2b2d31",
    "recent_files": "[]",
    "last_dir": "",
    "core_export": "{}",
}


class Settings:
    def __init__(self, qsettings: QSettings | None = None):
        self.q = qsettings or QSettings()

    def get(self, key: str, default=None):
        d = DEFAULTS.get(key, default)
        v = self.q.value(key, d)
        if v is None:
            return d
        try:
            if isinstance(d, bool):
                return v if isinstance(v, bool) else str(v).lower() in ("1", "true", "yes")
            if isinstance(d, int):
                return int(v)
            if isinstance(d, float):
                return float(v)
        except (TypeError, ValueError):
            return d
        return v

    def set(self, key: str, value) -> None:
        self.q.setValue(key, value)

    def get_json(self, key: str, default):
        try:
            return json.loads(self.get(key, json.dumps(default)))
        except (TypeError, ValueError):
            return default

    def set_json(self, key: str, value) -> None:
        self.set(key, json.dumps(value))

    def add_recent(self, path: str, limit: int = 12) -> None:
        rec = [p for p in self.get_json("recent_files", []) if p != path]
        rec.insert(0, path)
        self.set_json("recent_files", rec[:limit])
