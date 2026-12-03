"""Application entry point."""
from __future__ import annotations

import argparse
import logging
import os
import sys


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="glycoslide", description="GlycoSlide Viewer – whole-slide image viewer "
                                 "and TMA grid manager (research use only)")
    ap.add_argument("files", nargs="*", help="slides or .gsproj projects to open")
    ap.add_argument("--diagnose", action="store_true", help="print dependency diagnostics and exit")
    ap.add_argument("--self-test", action="store_true",
                    help="check that this installation works (readers, rendering, export) and exit")
    ap.add_argument("--report", metavar="FILE", help="also write --diagnose / --self-test output to FILE")
    ap.add_argument("--no-recovery", action="store_true", help="do not offer to restore an autosaved session")
    ap.add_argument("--debug", action="store_true", help="verbose logging")
    args = ap.parse_args(argv)

    # High-DPI: Qt 6 enables scaling by default; keep fractional factors exact for 4K/150 % displays.
    os.environ.setdefault("QT_SCALE_FACTOR_ROUNDING_POLICY", "PassThrough")
    from PySide6.QtCore import QCoreApplication, Qt
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import QApplication

    from . import APP_NAME, ORG_NAME, __version__
    QCoreApplication.setOrganizationName(ORG_NAME)
    QCoreApplication.setApplicationName(APP_NAME)
    QCoreApplication.setApplicationVersion(__version__)
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication.instance() or QApplication(sys.argv[:1])

    from PySide6.QtGui import QIcon
    icon = os.path.join(os.path.dirname(os.path.abspath(__file__)), "resources", "icon.png")
    if os.path.exists(icon):
        app.setWindowIcon(QIcon(icon))

    if args.diagnose or args.self_test:
        if args.self_test:
            from .core.selftest import run_self_test
            code, text = run_self_test(args.report)
        else:
            from .core.diagnostics import diagnostics_text
            code, text = 0, diagnostics_text()
            if args.report:
                with open(args.report, "w", encoding="utf-8") as f:
                    f.write(text)
        _show_text(app, "GlycoSlide Viewer – " + ("self-test" if args.self_test else "diagnostics"), text)
        return code

    from .core.logging_setup import install_excepthook, setup_logging
    logpath = setup_logging(logging.DEBUG if args.debug else logging.INFO)
    install_excepthook(show_dialog=True)
    logging.getLogger("glycoslide").info("Starting %s %s (log: %s)", APP_NAME, __version__, logpath)

    from .core.settings import Settings
    from .ui.main_window import MainWindow
    from .ui.themes import apply_theme
    settings = Settings()
    apply_theme(app, settings.get("theme"))
    w = MainWindow(settings)
    w.show()
    if not args.no_recovery:
        w.check_recovery()
    if args.files:
        w.open_paths([os.path.abspath(f) for f in args.files])
    return app.exec()


def _show_text(app, title: str, text: str) -> None:
    """Print to the console, or show a dialog when running as a windowed .exe without one."""
    if sys.stdout is not None:
        try:
            print(text)
            sys.stdout.flush()
            return
        except Exception:
            pass
    if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
        return
    from PySide6.QtWidgets import QMessageBox
    box = QMessageBox(QMessageBox.Icon.Information, title, text.split("\n\n")[-1][:300] or title)
    box.setDetailedText(text)
    box.exec()


if __name__ == "__main__":
    sys.exit(main())
