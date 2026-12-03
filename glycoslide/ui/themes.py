"""Light and dark themes (Fusion style with a compact, neutral stylesheet)."""
from __future__ import annotations

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QStyleFactory

ACCENT = "#2f81f7"


def _palette(dark: bool) -> QPalette:
    p = QPalette()
    if dark:
        base, alt, win, text, mid = "#1e1f22", "#26282c", "#2b2d31", "#dfe1e5", "#3a3d43"
        disabled = "#80848c"
    else:
        base, alt, win, text, mid = "#ffffff", "#f3f4f6", "#eceef1", "#1f2328", "#c9ced6"
        disabled = "#9aa0a8"
    R = QPalette.ColorRole
    p.setColor(R.Window, QColor(win))
    p.setColor(R.WindowText, QColor(text))
    p.setColor(R.Base, QColor(base))
    p.setColor(R.AlternateBase, QColor(alt))
    p.setColor(R.ToolTipBase, QColor(base))
    p.setColor(R.ToolTipText, QColor(text))
    p.setColor(R.Text, QColor(text))
    p.setColor(R.Button, QColor(alt if dark else "#f7f8fa"))
    p.setColor(R.ButtonText, QColor(text))
    p.setColor(R.BrightText, QColor("#ff453a"))
    p.setColor(R.Highlight, QColor(ACCENT))
    p.setColor(R.HighlightedText, QColor("#ffffff"))
    p.setColor(R.Link, QColor(ACCENT))
    p.setColor(R.Mid, QColor(mid))
    p.setColor(R.PlaceholderText, QColor(disabled))
    for role in (R.Text, R.WindowText, R.ButtonText):
        p.setColor(QPalette.ColorGroup.Disabled, role, QColor(disabled))
    return p


def apply_theme(app: QApplication, name: str) -> None:
    dark = name != "light"
    app.setStyle(QStyleFactory.create("Fusion"))
    app.setPalette(_palette(dark))
    border = "#3a3d43" if dark else "#c9ced6"
    hover = "#34373d" if dark else "#e2e5ea"
    app.setStyleSheet(f"""
        QToolBar {{ spacing: 2px; padding: 2px; border: none; }}
        QToolButton {{ padding: 3px 5px; border-radius: 4px; }}
        QToolButton:hover {{ background: {hover}; }}
        QToolButton:checked {{ background: {ACCENT}; color: white; }}
        QDockWidget::title {{ padding: 4px 6px; font-weight: 600; }}
        QStatusBar QLabel {{ padding: 0 6px; }}
        QStatusBar::item {{ border: none; }}
        QTabBar::tab {{ padding: 4px 10px; }}
        QGroupBox {{ border: 1px solid {border}; border-radius: 4px; margin-top: 12px; padding-top: 6px; }}
        QGroupBox::title {{ subcontrol-origin: margin; left: 8px; padding: 0 3px; }}
        QHeaderView::section {{ padding: 3px; }}
    """)
