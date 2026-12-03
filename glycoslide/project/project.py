"""Project files (.gsproj, JSON) and crash-recovery autosave.

A project stores *references* to the original slides (absolute and relative paths),
never copies of the image data.
"""
from __future__ import annotations

import datetime as _dt
import json
import logging
import os
import tempfile

from .. import __version__

log = logging.getLogger(__name__)

PROJECT_EXT = ".gsproj"
FORMAT_VERSION = 1


def build_project_dict(docs, project_path: str | None, display: dict, export_prefs: dict,
                       active_index: int = 0) -> dict:
    pdir = os.path.dirname(os.path.abspath(project_path)) if project_path else None
    return {
        "format": "GlycoSlideProject",
        "format_version": FORMAT_VERSION,
        "app_version": __version__,
        "saved": _dt.datetime.now().isoformat(timespec="seconds"),
        "active_slide": active_index,
        "slides": [d.to_dict(pdir) for d in docs],
        "tma_display": display,
        "export_preferences": export_prefs,
    }


def write_json_atomic(path: str, data: dict) -> None:
    """Write via a temporary file and rename, so a crash never leaves a truncated project."""
    d = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp_", suffix=".json", dir=d)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=1, ensure_ascii=False)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def read_project(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if data.get("format") != "GlycoSlideProject":
        raise ValueError("Not a GlycoSlide project file.")
    if int(data.get("format_version", 0)) > FORMAT_VERSION:
        raise ValueError("The project was saved by a newer version of GlycoSlide Viewer.")
    return data


def resolve_slide_path(entry: dict, project_path: str | None) -> str | None:
    """Find a slide referenced by a project (absolute path first, then relative)."""
    p = entry.get("path")
    if p and os.path.exists(p):
        return p
    rel = entry.get("relative_path")
    if rel and project_path:
        cand = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(project_path)), rel))
        if os.path.exists(cand):
            return cand
    return None
