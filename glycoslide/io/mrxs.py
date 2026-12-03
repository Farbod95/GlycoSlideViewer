"""MRXS (3DHISTECH MIRAX) companion-directory validation and diagnostics.

An MRXS slide consists of ``Name.mrxs`` plus a directory ``Name/`` that contains
``Slidedat.ini``, an index file (normally ``Index.dat``) and one or more ``Data*.dat``
files.  OpenSlide needs all of them.  This module checks the structure before
OpenSlide is invoked so that users get an actionable message instead of a generic
"unsupported format" error.
"""
from __future__ import annotations

import configparser
import os
from dataclasses import dataclass, field

SUPPORTED_IMAGE_FORMATS = {"JPEG", "PNG", "BMP24"}   # formats handled by OpenSlide's MIRAX driver


@dataclass
class MrxsReport:
    mrxs_path: str
    data_dir: str | None = None
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    info: dict[str, str] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.errors


def _read_ini(path: str) -> configparser.ConfigParser:
    cp = configparser.ConfigParser(strict=False, interpolation=None)
    cp.optionxform = str  # keep key case
    raw = open(path, "rb").read()
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            cp.read_string(raw.decode(enc))
            return cp
        except (UnicodeDecodeError, configparser.Error):
            continue
    raise configparser.Error("Slidedat.ini could not be parsed in any supported encoding")


def _find_ci(directory: str, name: str) -> str | None:
    """Case-insensitive file lookup (MRXS slides copied between OSes often change case)."""
    p = os.path.join(directory, name)
    if os.path.exists(p):
        return p
    try:
        for entry in os.listdir(directory):
            if entry.lower() == name.lower():
                return os.path.join(directory, entry)
    except OSError:
        pass
    return None


def validate_mrxs(path: str) -> MrxsReport:
    rep = MrxsReport(mrxs_path=path)
    if not os.path.isfile(path):
        rep.errors.append(f"The file does not exist: {path}")
        return rep
    base_dir = os.path.dirname(os.path.abspath(path))
    stem = os.path.splitext(os.path.basename(path))[0]
    data_dir = os.path.join(base_dir, stem)
    if not os.path.isdir(data_dir):
        alt = _find_ci(base_dir, stem)
        if alt and os.path.isdir(alt):
            data_dir = alt
        else:
            rep.errors.append(
                f"Companion data directory '{stem}' was not found next to the .mrxs file. "
                "An MRXS slide must be copied together with the folder of the same name.")
            return rep
    rep.data_dir = data_dir
    slidedat = _find_ci(data_dir, "Slidedat.ini")
    if not slidedat:
        rep.errors.append(f"'Slidedat.ini' is missing from {data_dir} (corrupted or incomplete copy).")
        return rep
    try:
        ini = _read_ini(slidedat)
    except Exception as exc:
        rep.errors.append(f"Slidedat.ini could not be read: corrupted metadata ({exc}).")
        return rep

    if ini.has_section("GENERAL"):
        g = ini["GENERAL"]
        for key in ("SLIDE_VERSION", "SLIDE_NAME", "OBJECTIVE_MAGNIFICATION", "CAMERA_IMAGE_DIVISIONS_PER_SIDE"):
            if key in g:
                rep.info[key] = g[key]
    else:
        rep.errors.append("Slidedat.ini has no [GENERAL] section: corrupted metadata.")

    index_name = "Index.dat"
    if ini.has_section("HIERARCHICAL") and "INDEXFILE" in ini["HIERARCHICAL"]:
        index_name = ini["HIERARCHICAL"]["INDEXFILE"]
    else:
        rep.errors.append("Slidedat.ini has no [HIERARCHICAL] INDEXFILE entry: corrupted metadata.")
    if not _find_ci(data_dir, index_name):
        rep.errors.append(f"Index file '{index_name}' is missing from the data directory.")

    if ini.has_section("DATAFILE"):
        df = ini["DATAFILE"]
        try:
            n = int(df.get("FILE_COUNT", "0"))
        except ValueError:
            n = 0
            rep.errors.append("[DATAFILE] FILE_COUNT is not a number: corrupted metadata.")
        missing = []
        for i in range(n):
            name = df.get(f"FILE_{i}")
            if name is None:
                rep.errors.append(f"[DATAFILE] FILE_{i} entry is missing.")
                continue
            if not _find_ci(data_dir, name):
                missing.append(name)
        if missing:
            shown = ", ".join(missing[:8]) + (" …" if len(missing) > 8 else "")
            rep.errors.append(f"{len(missing)} of {n} data file(s) are missing: {shown}")
        rep.info["Data files"] = str(n)
    else:
        rep.errors.append("Slidedat.ini has no [DATAFILE] section: corrupted metadata.")

    # Image compression of the main pyramid
    fmts = set()
    for sec in ini.sections():
        if sec.startswith("LAYER_0_LEVEL_") and sec.endswith("_SECTION") and "IMAGE_FORMAT" in ini[sec]:
            fmts.add(ini[sec]["IMAGE_FORMAT"].strip().upper())
    if fmts:
        rep.info["Tile compression"] = ", ".join(sorted(fmts))
        unsupported = fmts - SUPPORTED_IMAGE_FORMATS
        if unsupported:
            rep.errors.append(f"Unsupported tile compression: {', '.join(sorted(unsupported))} "
                              f"(OpenSlide supports {', '.join(sorted(SUPPORTED_IMAGE_FORMATS))}).")
    return rep
