"""Logging, fault handler and uncaught-exception handling."""
from __future__ import annotations

import faulthandler
import logging
import logging.handlers
import os
import sys
import traceback

_fault_file = None


def app_data_dir() -> str:
    try:
        from PySide6.QtCore import QStandardPaths
        d = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation)
    except Exception:
        d = ""
    if not d:
        d = os.path.join(os.path.expanduser("~"), ".glycoslide")
    os.makedirs(d, exist_ok=True)
    return d


def log_dir() -> str:
    d = os.path.join(app_data_dir(), "logs")
    os.makedirs(d, exist_ok=True)
    return d


def setup_logging(level=logging.INFO) -> str:
    global _fault_file
    d = log_dir()
    path = os.path.join(d, "glycoslide.log")
    root = logging.getLogger()
    root.setLevel(level)
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(threadName)s %(name)s: %(message)s")
    fh = logging.handlers.RotatingFileHandler(path, maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    fh.setFormatter(fmt)
    root.addHandler(fh)
    if sys.stderr is not None:
        sh = logging.StreamHandler()
        sh.setFormatter(fmt)
        sh.setLevel(logging.WARNING)
        root.addHandler(sh)
    try:
        _fault_file = open(os.path.join(d, "crash_trace.log"), "a", encoding="utf-8")
        faulthandler.enable(_fault_file)
    except Exception:
        pass
    return path


def install_excepthook(show_dialog=True) -> None:
    def hook(exc_type, exc, tb):
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        logging.getLogger("glycoslide").error("Uncaught exception:\n%s", text)
        if show_dialog:
            try:
                from PySide6.QtWidgets import QApplication, QMessageBox
                if QApplication.instance() is not None:
                    box = QMessageBox(QMessageBox.Icon.Critical, "Unexpected error",
                                      f"{exc_type.__name__}: {exc}\n\nThe error was logged; your work is "
                                      "protected by autosave. You can continue working.")
                    box.setDetailedText(text)
                    box.exec()
            except Exception:
                pass
    sys.excepthook = hook
