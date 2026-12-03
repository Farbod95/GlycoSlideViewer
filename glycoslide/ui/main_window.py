"""Main application window."""
from __future__ import annotations

import datetime as _dt
import logging
import os
import threading

from PySide6.QtCore import QObject, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (QAction, QActionGroup, QDesktopServices, QIcon, QKeySequence, QPixmap,
                           QUndoGroup)
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDockWidget, QDoubleSpinBox, QFileDialog,
                               QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QInputDialog, QLabel,
                               QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox, QProgressDialog,
                               QPushButton, QSlider, QStackedWidget, QTableWidget, QTableWidgetItem, QTabWidget,
                               QToolBar, QToolButton, QVBoxLayout, QWidget)

from .. import APP_NAME, __version__
from ..core.logging_setup import app_data_dir, log_dir
from ..export.exporter import (CoreExportOptions, ExportCancelled, draw_overlays_on_export, export_cores,
                               export_region)
from ..io.base import SlideOpenError
from ..io.factory import FILE_FILTER, open_slide
from ..project.document import SlideDocument
from ..project.project import (PROJECT_EXT, build_project_dict, read_project, resolve_slide_path,
                               write_json_atomic)
from ..render.cache import TileCache
from ..render.overlays import TMADisplay
from ..render.viewer import MAG_PRESETS, SlideViewer
from ..tma import tableio
from ..tma.model import Core, TMAGrid
from . import tools as T
from .dialogs import (AssignCellDialog, CalibrationDialog, CoreExportDialog, DiagnosticsDialog, GridCreateDialog,
                      NamingDialog, PreferencesDialog, RegionExportDialog)
from .adjust_panel import AdjustPanel
from .navigator import Navigator
from .themes import apply_theme
from .tma_panel import TMAPanel

log = logging.getLogger(__name__)


class _Bridge(QObject):
    done = Signal(object, object, object, object)   # path, result, error, callback
    progress = Signal(int, int)
    finished = Signal(object, object)               # result, error


def _icon(name: str) -> QIcon:
    """Simple vector icons drawn at runtime (no external assets required)."""
    from PySide6.QtCore import QPointF, QRectF
    from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
    pm = QPixmap(32, 32)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    col = QApplication.palette().windowText().color()
    pen = QPen(col, 2.2)
    p.setPen(pen)
    if name == "open":
        p.drawPolyline(QPolygonF([QPointF(4, 9), QPointF(12, 9), QPointF(15, 12), QPointF(28, 12), QPointF(28, 26),
                                  QPointF(4, 26), QPointF(4, 9)]))
    elif name == "save":
        p.drawRect(QRectF(5, 5, 22, 22))
        p.drawRect(QRectF(10, 5, 12, 8))
    elif name == "fit":
        for a, b, c in (((4, 11), (4, 4), (11, 4)), ((21, 4), (28, 4), (28, 11)), ((28, 21), (28, 28), (21, 28)),
                        ((11, 28), (4, 28), (4, 21))):
            p.drawPolyline(QPolygonF([QPointF(*a), QPointF(*b), QPointF(*c)]))
    elif name == "1to1":
        p.drawText(QRectF(0, 0, 32, 32), Qt.AlignmentFlag.AlignCenter, "1:1")
    elif name in ("zoomin", "zoomout"):
        p.drawEllipse(QRectF(4, 4, 18, 18))
        p.drawLine(QPointF(19, 19), QPointF(28, 28))
        p.drawLine(QPointF(9, 13), QPointF(17, 13))
        if name == "zoomin":
            p.drawLine(QPointF(13, 9), QPointF(13, 17))
    elif name in ("rotl", "rotr"):
        p.drawArc(QRectF(6, 6, 20, 20), 90 * 16 if name == "rotl" else 0, 270 * 16)
        x = 6 if name == "rotl" else 26
        p.drawPolyline(QPolygonF([QPointF(x - 4, 12), QPointF(x, 17), QPointF(x + 4, 12)]))
    elif name == "rotate":
        p.drawEllipse(QRectF(5, 5, 22, 22))
        p.drawLine(QPointF(16, 16), QPointF(25, 9))
    elif name == "select":
        p.setBrush(col)
        p.drawPolygon(QPolygonF([QPointF(8, 4), QPointF(8, 26), QPointF(14, 20), QPointF(19, 28), QPointF(22, 26),
                                 QPointF(17, 19), QPointF(25, 19)]))
    elif name == "grid":
        p.setPen(QPen(QColor("#00b4ff"), 2))
        p.drawRect(QRectF(4, 4, 24, 24))
        for v in (12, 20):
            p.drawLine(QPointF(v, 4), QPointF(v, 28))
            p.drawLine(QPointF(4, v), QPointF(28, v))
    elif name == "core":
        p.setPen(QPen(QColor("#ff9f1a"), 2.2))
        p.drawEllipse(QRectF(6, 6, 20, 20))
    elif name == "export":
        p.drawRect(QRectF(5, 12, 22, 15))
        p.drawLine(QPointF(16, 3), QPointF(16, 19))
        p.drawPolyline(QPolygonF([QPointF(11, 8), QPointF(16, 3), QPointF(21, 8)]))
    elif name == "adjust":
        p.drawEllipse(QRectF(5, 5, 22, 22))
        p.setBrush(col)
        p.drawPie(QRectF(5, 5, 22, 22), 90 * 16, 180 * 16)
    elif name == "split":
        p.drawRect(QRectF(4, 6, 24, 20))
        p.setBrush(col)
        p.drawRect(QRectF(16, 6, 12, 20))
    elif name == "region":
        pen.setStyle(Qt.PenStyle.DashLine)
        p.setPen(pen)
        p.drawRect(QRectF(5, 7, 22, 18))
    p.end()
    return QIcon(pm)


class MainWindow(QMainWindow):
    def __init__(self, settings):
        super().__init__()
        self.settings = settings
        self.setWindowTitle(f"{APP_NAME} {__version__} – research use only")
        self.resize(1500, 950)
        self.setAcceptDrops(True)
        self.cache = TileCache(settings.get("tile_cache_mb") * 1024 * 1024)
        self.display = TMADisplay()
        self.project_path: str | None = None
        self.undo_group = QUndoGroup(self)
        self._bridge = _Bridge()
        self._bridge.done.connect(self._on_loaded)
        self._loading = 0
        self._rot_updating = False
        self._docs_order: list = []
        self._fullscreen_state = None

        self.stack = QStackedWidget()
        self.welcome = QLabel(f"<div style='font-size:20px;font-weight:600'>{APP_NAME}</div>"
                              "<div style='margin-top:8px'>Open a slide (Ctrl+O) or a project, or drop files here.</div>"
                              "<div style='margin-top:4px;color:gray'>MRXS · SVS · NDPI · SCN · VMS/VMU · BIF · "
                              "TIFF/BigTIFF/OME-TIFF · PNG · JPEG · BMP</div>"
                              "<div style='margin-top:14px;color:gray;font-size:11px'>For research use only – "
                              "not a clinically validated diagnostic device.</div>")
        self.welcome.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.tabs.currentChanged.connect(self._on_tab_changed)
        self.stack.addWidget(self.welcome)
        self.stack.addWidget(self.tabs)
        self.setCentralWidget(self.stack)

        self._build_actions()
        self._build_docks()
        self._build_menus()
        self._build_toolbar()
        self._build_status()
        self.tma_panel.load_display()

        self.status_timer = QTimer(self, interval=500, timeout=self.update_status)
        self.status_timer.start()
        self.autosave_timer = QTimer(self, timeout=self.autosave)
        self.autosave_timer.start(max(1, settings.get("autosave_minutes")) * 60_000)
        self._update_enabled()

    # ================================================================== helpers
    @property
    def viewer(self) -> SlideViewer | None:
        w = self.tabs.currentWidget()
        return w if isinstance(w, SlideViewer) else None

    @property
    def doc(self) -> SlideDocument | None:
        v = self.viewer
        return v.doc if v else None

    def viewers(self) -> list:
        return [self.tabs.widget(i) for i in range(self.tabs.count())]

    def _act(self, text, slot=None, shortcut=None, icon=None, checkable=False, tip=None) -> QAction:
        a = QAction(text, self)
        if icon:
            a.setIcon(_icon(icon))
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        if checkable:
            a.setCheckable(True)
        if tip:
            a.setStatusTip(tip)
            a.setToolTip(f"{text} – {tip}" if not shortcut else f"{text} ({QKeySequence(shortcut).toString()}) – {tip}")
        if slot:
            a.triggered.connect(slot)
        return a

    # ================================================================== actions
    def _build_actions(self):
        A = self._act
        self.a_open = A("Open slide…", self.open_dialog, QKeySequence.StandardKey.Open, "open", tip="Open whole-slide images")
        self.a_open_proj = A("Open project…", self.open_project_dialog, "Ctrl+Shift+O")
        self.a_save = A("Save project", self.save_project, QKeySequence.StandardKey.Save, "save", tip="Save project (.gsproj)")
        self.a_save_as = A("Save project as…", lambda: self.save_project(True), "Ctrl+Shift+S")
        self.a_close = A("Close slide", lambda: self.close_tab(self.tabs.currentIndex()), "Ctrl+W")
        self.a_exit = A("Exit", self.close, "Ctrl+Q")
        self.a_undo = self.undo_group.createUndoAction(self, "Undo")
        self.a_undo.setShortcut(QKeySequence.StandardKey.Undo)
        self.a_redo = self.undo_group.createRedoAction(self, "Redo")
        self.a_redo.setShortcuts([QKeySequence.StandardKey.Redo, QKeySequence("Ctrl+Y")])
        self.a_delete = A("Delete selected", self.delete_selected, QKeySequence.StandardKey.Delete)
        self.a_prefs = A("Preferences…", self.preferences, "Ctrl+,")

        self.a_fit = A("Fit to window", lambda: self.viewer and self.viewer.fit(), "Ctrl+0", "fit", tip="Show the whole slide")
        self.a_1to1 = A("Actual pixels (1:1)", lambda: self.viewer and self.viewer.actual_pixels(), "Ctrl+1", "1to1",
                        tip="One scanner pixel per screen device pixel")
        self.a_zin = A("Zoom in", lambda: self.viewer and self.viewer.zoom_by(1.5), QKeySequence.StandardKey.ZoomIn, "zoomin")
        self.a_zout = A("Zoom out", lambda: self.viewer and self.viewer.zoom_by(1 / 1.5), QKeySequence.StandardKey.ZoomOut, "zoomout")
        self.a_back = A("Back", lambda: self.viewer and self.viewer.history_back(), "Alt+Left", tip="Navigation history")
        self.a_fwd = A("Forward", lambda: self.viewer and self.viewer.history_forward(), "Alt+Right")
        self.a_full = A("Full-screen viewer", self.toggle_fullscreen, "F11", checkable=True)
        self.a_rotl = A("Rotate 90° counter-clockwise", lambda: self.rotate_by(-90), "Ctrl+Left", "rotl")
        self.a_rotr = A("Rotate 90° clockwise", lambda: self.rotate_by(90), "Ctrl+Right", "rotr")
        self.a_rot180 = A("Rotate 180°", lambda: self.rotate_by(180), "Ctrl+Down")
        self.a_rot0 = A("Reset rotation", lambda: self.set_rotation(0), "Ctrl+Up")
        self.a_fliph = A("Flip horizontally", lambda on: self.viewer and self.viewer.set_flip(h=on), checkable=True)
        self.a_flipv = A("Flip vertically", lambda on: self.viewer and self.viewer.set_flip(v=on), checkable=True)
        self.a_interp = A("Smooth interpolation", self._set_interp, "Ctrl+I", checkable=True,
                          tip="Disable for pixel-level inspection (nearest neighbour when magnified)")
        self.a_interp.setChecked(True)
        self.a_scalebar = A("Scale bar", self._set_scalebar, checkable=True)
        self.a_scalebar.setChecked(True)
        self.a_theme = A("Dark theme", self._toggle_theme, checkable=True)
        self.a_theme.setChecked(self.settings.get("theme") != "light")
        self.a_overlays = A("Show TMA overlays", self._toggle_overlays, "Ctrl+H", checkable=True)
        self.a_overlays.setChecked(True)
        self.a_bookmark = A("Add bookmark…", self.add_bookmark, "Ctrl+B")
        self.a_adjust = A("Image adjustments…", self.show_adjustments, "Ctrl+Shift+A",
                          tip="Brightness, contrast, gamma, saturation, colour balance (display only)")
        self.a_split = A("Compare: split view", lambda on: self.set_compare("split" if on else "off"), "F8",
                         checkable=True, tip="Original left, adjusted right; drag the divider")
        self.a_orig = A("Compare: show original", lambda on: self.set_compare("original" if on else "off"), "F9",
                        checkable=True, tip="Temporarily show the original pixels")
        self.a_adj_bypass = A("Adjustments on", self._toggle_adjust_enabled, "Ctrl+Alt+A", checkable=True)
        self.a_adj_bypass.setChecked(True)
        self.a_adj_reset = A("Reset adjustments", lambda: self.adjust_panel.reset_all(), "Ctrl+Alt+R")

        self.tool_group = QActionGroup(self)
        self.tool_group.setExclusive(True)
        self.a_select = A("Select / pan / edit", lambda: self.set_tool(None), "Esc", "select", True,
                          "Drag to pan; click to select; drag handles to edit")
        self.a_rotate_tool = A("Rotate (drag)", lambda: self.set_tool(T.RotateViewTool), icon="rotate",
                               checkable=True, tip="Interactive mouse rotation")
        self.a_grid_rect = A("Create TMA Grid", lambda: self.set_tool(T.GridRectTool), "Ctrl+G", "grid", True,
                             "Method A: drag a rectangle over the cores and enter rows/columns")
        self.a_grid_corners = A("Grid from 4 corners", lambda: self.set_tool(T.GridCornersTool), checkable=True,
                                tip="Method B: click the four corners (skewed grids supported)")
        self.a_grid_lines = A("Grid from drawn lines", lambda: self.set_tool(lambda v: T.LineTool(v, "new")),
                              checkable=True, tip="Method C: draw row and column lines")
        self.a_insert_line = A("Insert grid line", self._insert_line_tool, checkable=True,
                               tip="Draw an additional row/column line in the selected grid")
        self.a_core_ellipse = A("Place circular/elliptical core", lambda: self.set_tool(lambda v: T.CoreShapeTool(v, "ellipse")),
                                icon="core", checkable=True, tip="Method D: individual core placement")
        self.a_core_rect = A("Place rectangular core", lambda: self.set_tool(lambda v: T.CoreShapeTool(v, "rect")),
                             checkable=True)
        self.a_core_poly = A("Place polygonal core", self._core_poly_tool, checkable=True)
        self.a_region = A("Export region (draw)…", lambda: self.set_tool(T.RegionTool), icon="region", checkable=True,
                          tip="Drag a rectangle to export it from the source image")
        for a in (self.a_select, self.a_rotate_tool, self.a_grid_rect, self.a_grid_corners, self.a_grid_lines,
                  self.a_insert_line, self.a_core_ellipse, self.a_core_rect, self.a_core_poly, self.a_region):
            self.tool_group.addAction(a)
        self.a_select.setChecked(True)

        self.a_export_view = A("Export current viewport…", lambda: self.export_region_dialog(None), "Ctrl+E")
        self.a_export_cores = A("Export TMA cores…", self.export_cores_dialog, "Ctrl+Shift+E", "export",
                                tip="Export individual cores from the source image")
        self.a_calib = A("Spatial calibration…", self.calibration_dialog)
        self.a_diag = A("Dependency diagnostics…", lambda: DiagnosticsDialog(self).exec())
        self.a_clear_cache = A("Clear tile cache", lambda: (self.cache.clear(), self.update_all_viewers()))

    def _build_menus(self):
        mb = self.menuBar()
        m = mb.addMenu("&File")
        m.addActions([self.a_open, self.a_open_proj])
        self.recent_menu = m.addMenu("Open recent")
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        m.addSeparator()
        m.addActions([self.a_save, self.a_save_as, self.a_close])
        m.addSeparator()
        ex = m.addMenu("Export")
        ex.addActions([self.a_export_view, self.a_region, self.a_export_cores])
        ex.addSeparator()
        ex.addAction("Core table (CSV / Excel)…", self.export_core_table)
        ex.addAction("TMA grids (JSON)…", self.export_grids_json)
        ex.addAction("TMA grid geometry (CSV)…", self.export_grid_csv)
        im = m.addMenu("Import")
        im.addAction("TMA grids (JSON)…", self.import_grids_json)
        im.addAction("Core identifiers / patient data (CSV / Excel)…", self.import_core_table)
        m.addSeparator()
        m.addAction(self.a_exit)

        m = mb.addMenu("&Edit")
        m.addActions([self.a_undo, self.a_redo])
        m.addSeparator()
        m.addAction(self.a_delete)
        m.addSeparator()
        m.addAction(self.a_prefs)

        m = mb.addMenu("&View")
        m.addActions([self.a_fit, self.a_1to1, self.a_zin, self.a_zout])
        mm = m.addMenu("Magnification")
        for mag in MAG_PRESETS:
            mm.addAction(f"{mag}×", lambda mag=mag: self.set_magnification(mag))
        m.addActions([self.a_back, self.a_fwd])
        m.addSeparator()
        rm = m.addMenu("Rotation")
        rm.addActions([self.a_rotl, self.a_rotr, self.a_rot180, self.a_rot0, self.a_rotate_tool])
        rm.addSeparator()
        for step in (0.1, 0.5, 1, 5):
            rm.addAction(f"Rotate +{step}°", lambda s=step: self.rotate_by(s))
            rm.addAction(f"Rotate −{step}°", lambda s=step: self.rotate_by(-s))
        m.addActions([self.a_fliph, self.a_flipv])
        m.addSeparator()
        m.addActions([self.a_interp, self.a_scalebar, self.a_overlays, self.a_full, self.a_theme])
        m.addSeparator()
        m.addAction(self.a_bookmark)
        self.view_menu = m.addMenu("Panels")

        m = mb.addMenu("&Image")
        m.addAction(self.a_adjust)
        pm = m.addMenu("Adjustment presets")
        from ..render.adjust import PRESETS
        for name in PRESETS:
            pm.addAction(name, lambda n=name: self.adjust_panel.apply_preset(n))
        m.addActions([self.a_adj_bypass, self.a_adj_reset])
        m.addSeparator()
        m.addActions([self.a_split, self.a_orig])

        m = mb.addMenu("&TMA")
        m.addActions([self.a_grid_rect, self.a_grid_corners, self.a_grid_lines, self.a_insert_line])
        m.addSeparator()
        m.addActions([self.a_core_ellipse, self.a_core_rect, self.a_core_poly])
        m.addSeparator()
        m.addAction("Naming convention…", self.edit_naming)
        m.addAction("Duplicate grid", self.duplicate_grid)
        m.addAction("Delete grid…", self.delete_grid)
        m.addSeparator()
        m.addAction("Review mode", self.start_review, "Ctrl+R")
        m.addAction(self.a_export_cores)

        m = mb.addMenu("T&ools")
        m.addActions([self.a_calib, self.a_clear_cache, self.a_diag])

        m = mb.addMenu("&Help")
        m.addAction("User manual", self.open_manual, "F1")
        m.addAction("Open log folder", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(log_dir())))
        m.addAction("About", self.about)

        for d in (self.dock_slides, self.dock_nav, self.dock_props, self.dock_tma, self.dock_adjust):
            self.view_menu.addAction(d.toggleViewAction())

    def _build_toolbar(self):
        tb = self.addToolBar("Main")
        tb.setObjectName("main_toolbar")
        tb.setIconSize(QSize(20, 20))
        tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        tb.addActions([self.a_open, self.a_save])
        tb.addSeparator()
        tb.addActions([self.a_fit, self.a_1to1, self.a_zout, self.a_zin])
        self.mag_combo = QComboBox()
        self.mag_combo.setToolTip("Magnification presets. Above the scanner's objective this is digital zoom "
                                  "and adds no optical resolution.")
        self.mag_combo.addItem("Magnification", None)
        for mag in MAG_PRESETS:
            self.mag_combo.addItem(f"{mag}×", mag)
        self.mag_combo.activated.connect(self._mag_combo)
        tb.addWidget(self.mag_combo)
        tb.addSeparator()
        tb.addActions([self.a_rotl, self.a_rotr])
        self.tb_angle = QDoubleSpinBox()
        self.tb_angle.setRange(-180, 180)
        self.tb_angle.setDecimals(1)
        self.tb_angle.setSingleStep(0.1)
        self.tb_angle.setSuffix("°")
        self.tb_angle.setWrapping(True)
        self.tb_angle.setKeyboardTracking(False)
        self.tb_angle.setToolTip("Slide rotation angle")
        self.tb_angle.valueChanged.connect(lambda v: self._rot_updating or self.set_rotation(v))
        tb.addWidget(self.tb_angle)
        tb.addAction(self.a_rotate_tool)
        tb.addSeparator()
        tb.addAction(self.a_select)
        gb = QToolButton()
        gb.setDefaultAction(self.a_grid_rect)
        gb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        gm = QMenu(gb)
        gm.addActions([self.a_grid_rect, self.a_grid_corners, self.a_grid_lines, self.a_insert_line])
        gb.setMenu(gm)
        gb.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        tb.addWidget(gb)
        cb = QToolButton()
        cb.setDefaultAction(self.a_core_ellipse)
        cm = QMenu(cb)
        cm.addActions([self.a_core_ellipse, self.a_core_rect, self.a_core_poly])
        cb.setMenu(cm)
        cb.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        tb.addWidget(cb)
        tb.addSeparator()
        tb.addActions([self.a_region, self.a_export_cores])
        tb.addSeparator()
        self.a_adjust.setIcon(_icon("adjust"))
        self.a_split.setIcon(_icon("split"))
        tb.addActions([self.a_adjust, self.a_split])

    def _build_docks(self):
        # ---- left: slides & bookmarks
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(4, 4, 4, 4)
        v.addWidget(QLabel("Open slides"))
        self.slide_list = QListWidget()
        self.slide_list.currentRowChanged.connect(lambda r: r >= 0 and self.tabs.setCurrentIndex(r))
        v.addWidget(self.slide_list, 2)
        h = QHBoxLayout()
        v.addWidget(QLabel("Bookmarks"))
        self.bm_list = QListWidget()
        self.bm_list.itemDoubleClicked.connect(self._goto_bookmark)
        v.addWidget(self.bm_list, 2)
        b1 = QPushButton("Add")
        b1.clicked.connect(self.add_bookmark)
        b2 = QPushButton("Remove")
        b2.clicked.connect(self.remove_bookmark)
        h.addWidget(b1)
        h.addWidget(b2)
        v.addLayout(h)
        self.dock_slides = self._dock("Slides & Bookmarks", w, Qt.DockWidgetArea.LeftDockWidgetArea, "dock_slides")

        # ---- right: navigator
        self.navigator = Navigator()
        self.dock_nav = self._dock("Overview", self.navigator, Qt.DockWidgetArea.RightDockWidgetArea, "dock_nav")

        # ---- right: properties & view
        pw = QWidget()
        pv = QVBoxLayout(pw)
        pv.setContentsMargins(4, 4, 4, 4)
        rot = QGroupBox("Rotation")
        rg = QGridLayout(rot)
        self.rot_slider = QSlider(Qt.Orientation.Horizontal)
        self.rot_slider.setRange(-1800, 1800)
        self.rot_slider.setToolTip("Free rotation (0.1° resolution)")
        self.rot_slider.valueChanged.connect(lambda v: self._rot_updating or self.set_rotation(v / 10.0))
        self.rot_spin = QDoubleSpinBox()
        self.rot_spin.setRange(-180, 180)
        self.rot_spin.setDecimals(2)
        self.rot_spin.setSingleStep(0.1)
        self.rot_spin.setSuffix(" °")
        self.rot_spin.setWrapping(True)
        self.rot_spin.setKeyboardTracking(False)
        self.rot_spin.valueChanged.connect(lambda v: self._rot_updating or self.set_rotation(v))
        rg.addWidget(self.rot_slider, 0, 0, 1, 6)
        rg.addWidget(self.rot_spin, 0, 6, 1, 2)
        for i, s in enumerate((-5, -1, -0.5, -0.1, 0.1, 0.5, 1, 5)):
            b = QPushButton(f"{'+' if s > 0 else '−'}{abs(s):g}")
            b.setToolTip(f"Rotate {s:+g}°")
            b.setFixedWidth(42)
            b.clicked.connect(lambda _=False, s=s: self.rotate_by(s))
            rg.addWidget(b, 1, i)
        for i, (t, fn) in enumerate((("⟲ 90°", lambda: self.rotate_by(-90)), ("⟳ 90°", lambda: self.rotate_by(90)),
                                     ("180°", lambda: self.rotate_by(180)), ("Reset", lambda: self.set_rotation(0)))):
            b = QPushButton(t)
            b.clicked.connect(fn)
            rg.addWidget(b, 2, 2 * i, 1, 2)
        self.cb_fliph = QCheckBox("Flip horizontal")
        self.cb_flipv = QCheckBox("Flip vertical")
        self.cb_fliph.toggled.connect(self.a_fliph.setChecked)
        self.cb_flipv.toggled.connect(self.a_flipv.setChecked)
        self.a_fliph.toggled.connect(self.cb_fliph.setChecked)
        self.a_flipv.toggled.connect(self.cb_flipv.setChecked)
        rg.addWidget(self.cb_fliph, 3, 0, 1, 4)
        rg.addWidget(self.cb_flipv, 3, 4, 1, 4)
        pv.addWidget(rot)
        vo = QGroupBox("View")
        vf = QFormLayout(vo)
        self.cb_interp = QCheckBox("Smooth interpolation (off = pixel inspection)")
        self.cb_interp.setChecked(True)
        self.cb_interp.toggled.connect(self.a_interp.setChecked)
        self.a_interp.toggled.connect(self.cb_interp.setChecked)
        self.cb_icc = QCheckBox("Apply embedded ICC profile")
        self.cb_icc.toggled.connect(self._set_icc)
        self.cb_gl = QCheckBox("GPU (OpenGL) compositing")
        self.cb_gl.toggled.connect(self._set_gl)
        self.mag_info = QLabel()
        self.mag_info.setWordWrap(True)
        vf.addRow(self.cb_interp)
        vf.addRow(self.cb_icc)
        vf.addRow(self.cb_gl)
        vf.addRow(self.mag_info)
        pv.addWidget(vo)
        mg = QGroupBox("Slide metadata")
        mv = QVBoxLayout(mg)
        self.meta_table = QTableWidget(0, 2)
        self.meta_table.setHorizontalHeaderLabels(["Property", "Value"])
        self.meta_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.meta_table.verticalHeader().setVisible(False)
        self.meta_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        mv.addWidget(self.meta_table)
        self.assoc_combo = QComboBox()
        self.assoc_combo.currentIndexChanged.connect(self._show_assoc)
        self.assoc_label = QLabel()
        self.assoc_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.assoc_label.setMinimumHeight(80)
        mv.addWidget(QLabel("Associated images (label / macro)"))
        mv.addWidget(self.assoc_combo)
        mv.addWidget(self.assoc_label)
        cal = QPushButton("Spatial calibration…")
        cal.clicked.connect(self.calibration_dialog)
        mv.addWidget(cal)
        pv.addWidget(mg, 1)
        self.dock_props = self._dock("Slide & View", pw, Qt.DockWidgetArea.RightDockWidgetArea, "dock_props")

        # ---- right: TMA
        self.tma_panel = TMAPanel(self)
        self.dock_tma = self._dock("TMA Grid Manager", self.tma_panel, Qt.DockWidgetArea.RightDockWidgetArea, "dock_tma")
        self.adjust_panel = AdjustPanel(self)
        self.adjust_panel.changed.connect(self.update_status)
        self.dock_adjust = self._dock("Image Adjustments", self.adjust_panel, Qt.DockWidgetArea.RightDockWidgetArea,
                                      "dock_adjust")
        self.tabifyDockWidget(self.dock_props, self.dock_tma)
        self.tabifyDockWidget(self.dock_tma, self.dock_adjust)
        self.dock_tma.raise_()
        self.resizeDocks([self.dock_nav, self.dock_tma], [220, 700], Qt.Orientation.Vertical)
        self.resizeDocks([self.dock_tma], [470], Qt.Orientation.Horizontal)
        self.resizeDocks([self.dock_slides], [210], Qt.Orientation.Horizontal)

    def _dock(self, title, widget, area, name) -> QDockWidget:
        d = QDockWidget(title, self)
        d.setObjectName(name)
        d.setWidget(widget)
        d.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable | QDockWidget.DockWidgetFeature.DockWidgetMovable |
                      QDockWidget.DockWidgetFeature.DockWidgetFloatable)
        self.addDockWidget(area, d)
        return d

    def _build_status(self):
        sb = self.statusBar()
        self.s_mag = QLabel()
        self.s_cursor = QLabel()
        self.s_mpp = QLabel()
        self.s_level = QLabel()
        self.s_dims = QLabel()
        self.s_rot = QLabel()
        self.s_tiles = QLabel()
        self.s_mem = QLabel()
        self.s_adj = QLabel()
        sb.addPermanentWidget(self.s_adj)
        for w in (self.s_mag, self.s_cursor, self.s_mpp, self.s_level, self.s_dims, self.s_rot, self.s_tiles, self.s_mem):
            sb.addPermanentWidget(w)
        self.s_cursor.setMinimumWidth(230)

    # ================================================================== opening
    def open_dialog(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Open slides", self.settings.get("last_dir"), FILE_FILTER)
        if paths:
            self.settings.set("last_dir", os.path.dirname(paths[0]))
            self.open_paths(paths)

    def open_paths(self, paths):
        for p in paths:
            if p.lower().endswith(PROJECT_EXT):
                self.open_project(p)
            else:
                self.open_slide_async(p)

    def open_slide_async(self, path: str, callback=None):
        self._loading += 1
        QApplication.setOverrideCursor(Qt.CursorShape.BusyCursor)
        self.statusBar().showMessage(f"Opening {os.path.basename(path)} …")
        apply_icc = self.settings.get("apply_icc")

        def work():
            import time
            t0 = time.perf_counter()
            try:
                r = open_slide(path)
                r.apply_icc = apply_icc
                thumb = r.thumbnail(1024)
                res = (r, thumb, time.perf_counter() - t0)
                err = None
            except SlideOpenError as exc:
                res, err = None, exc
            except Exception as exc:
                log.exception("Unexpected error opening %s", path)
                res, err = None, SlideOpenError("Unexpected error while opening the file.",
                                                [f"{type(exc).__name__}: {exc}"])
            self._bridge.done.emit(path, res, err, callback)
        threading.Thread(target=work, daemon=True, name="open-slide").start()

    def _on_loaded(self, path, res, err, callback):
        self._loading -= 1
        if self._loading <= 0:
            self._loading = 0
            QApplication.restoreOverrideCursor()
        if err is not None:
            log.warning("Cannot open %s: %s", path, err.full_text())
            box = QMessageBox(QMessageBox.Icon.Warning, "Cannot open slide",
                              f"{os.path.basename(path)}\n\n{err.full_text()}")
            box.exec()
            self.statusBar().showMessage("Open failed", 5000)
            return
        reader, thumb, dt = res
        doc = SlideDocument(reader)
        doc.thumbnail = thumb
        if callback:
            callback(doc)
        self.add_document(doc)
        self.settings.add_recent(path)
        log.info("Opened %s (%s, %s) in %.2f s", path, reader.format_name, reader.dimensions, dt)
        self.statusBar().showMessage(f"Opened {os.path.basename(path)} in {dt:.2f} s", 5000)

    def add_document(self, doc: SlideDocument):
        v = SlideViewer(doc, self.cache, self.settings, use_gl=self.settings.get("use_gl"))
        v.display = self.display
        v.view_changed.connect(self._on_view_changed)
        v.cursor_moved.connect(self._on_cursor)
        v.request_grid.connect(self.create_grid)
        v.request_core.connect(self.place_core)
        v.request_region.connect(self._region_from_tool)
        v.context_requested.connect(self.context_menu)
        v.message.connect(lambda m: self.statusBar().showMessage(m, 8000))
        v.tool_finished.connect(lambda: self.a_select.setChecked(True))
        v.compare_changed.connect(self._sync_compare_actions)
        v.selection_changed.connect(self._update_enabled)
        doc.tma_changed.connect(self._update_enabled)
        self.undo_group.addStack(doc.undo_stack)
        idx = self.tabs.addTab(v, doc.name)
        self.tabs.setTabToolTip(idx, doc.path)
        self.stack.setCurrentWidget(self.tabs)
        self.tabs.setCurrentIndex(idx)
        QTimer.singleShot(0, v.ensure_initial_view)
        self._refresh_slide_list()

    def close_tab(self, idx: int) -> bool:
        if idx < 0:
            return True
        v = self.tabs.widget(idx)
        if v.doc.dirty and not self.project_path:
            r = QMessageBox.question(self, "Close slide", f"'{v.doc.name}' has unsaved TMA grids or bookmarks. "
                                     "Close anyway? (Save a project to keep them.)",
                                     QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            if r != QMessageBox.StandardButton.Yes:
                return False
        self.tabs.removeTab(idx)
        self.undo_group.removeStack(v.doc.undo_stack)
        v.shutdown()
        self.cache.clear(v.doc.uid)
        v.doc.reader.close()
        v.deleteLater()
        if self.tabs.count() == 0:
            self.stack.setCurrentWidget(self.welcome)
            self.navigator.set_viewer(None)
            self.tma_panel.set_viewer(None)
            self.adjust_panel.set_viewer(None)
        self._refresh_slide_list()
        return True

    def _refresh_slide_list(self):
        self.slide_list.blockSignals(True)
        self.slide_list.clear()
        for v in self.viewers():
            it = QListWidgetItem(f"{v.doc.name}  ({v.reader.format_name})")
            it.setToolTip(v.doc.path)
            self.slide_list.addItem(it)
        self.slide_list.setCurrentRow(self.tabs.currentIndex())
        self.slide_list.blockSignals(False)

    def _fill_recent(self):
        self.recent_menu.clear()
        for p in self.settings.get_json("recent_files", []):
            self.recent_menu.addAction(p, lambda p=p: self.open_paths([p]))

    # ================================================================== tab / status
    def _on_tab_changed(self, idx):
        v = self.viewer
        self.navigator.set_viewer(v)
        self.tma_panel.set_viewer(v)
        self.adjust_panel.set_viewer(v)
        if v is not None:
            self.undo_group.setActiveStack(v.doc.undo_stack)
            self._fill_metadata(v.doc)
            self._refresh_bookmarks()
            v.interpolate = self.a_interp.isChecked()
            v.show_scale_bar = self.a_scalebar.isChecked()
            self.cb_icc.blockSignals(True)
            self.cb_icc.setChecked(v.reader.apply_icc)
            self.cb_icc.setEnabled(bool(v.reader.icc_profile))
            self.cb_icc.blockSignals(False)
            self.cb_gl.blockSignals(True)
            self.cb_gl.setChecked(v.gl_active)
            self.cb_gl.blockSignals(False)
            self._sync_flip()
            self._sync_compare_actions()
            self.a_adj_bypass.blockSignals(True)
            self.a_adj_bypass.setChecked(v.doc.adjustments.enabled)
            self.a_adj_bypass.blockSignals(False)
        self.slide_list.blockSignals(True)
        self.slide_list.setCurrentRow(idx)
        self.slide_list.blockSignals(False)
        self._on_view_changed()
        self._update_enabled()

    def _sync_flip(self):
        v = self.viewer
        for a, val in ((self.a_fliph, v.vt.state.flip_h), (self.a_flipv, v.vt.state.flip_v)):
            a.blockSignals(True)
            a.setChecked(val)
            a.blockSignals(False)
        self.cb_fliph.blockSignals(True)
        self.cb_flipv.blockSignals(True)
        self.cb_fliph.setChecked(v.vt.state.flip_h)
        self.cb_flipv.setChecked(v.vt.state.flip_v)
        self.cb_fliph.blockSignals(False)
        self.cb_flipv.blockSignals(False)

    def _fill_metadata(self, doc):
        rows = list(doc.reader.describe().items())
        if doc.manual_calibration:
            rows.append(("Manual calibration", f"{doc.manual_calibration.mpp:.5f} µm/px (overrides metadata)"))
        rows += sorted(doc.reader.properties.items())
        self.meta_table.setRowCount(len(rows))
        for i, (k, val) in enumerate(rows):
            self.meta_table.setItem(i, 0, QTableWidgetItem(str(k)))
            self.meta_table.setItem(i, 1, QTableWidgetItem(str(val)[:500]))
        self.meta_table.resizeColumnToContents(0)
        self.assoc_combo.blockSignals(True)
        self.assoc_combo.clear()
        self.assoc_combo.addItems(doc.reader.associated_image_names())
        self.assoc_combo.blockSignals(False)
        self._show_assoc()

    def _show_assoc(self, *_):
        doc = self.doc
        name = self.assoc_combo.currentText()
        if not doc or not name:
            self.assoc_label.setText("none")
            self.assoc_label.setPixmap(QPixmap())
            return
        try:
            arr = doc.reader.associated_image(name)
            from ..render.tile_loader import array_to_qimage
            img = array_to_qimage(arr)
            self.assoc_label.setPixmap(QPixmap.fromImage(img).scaled(260, 160, Qt.AspectRatioMode.KeepAspectRatio,
                                                                     Qt.TransformationMode.SmoothTransformation))
        except Exception as exc:
            self.assoc_label.setText(f"cannot read: {exc}")

    def _on_view_changed(self):
        v = self.viewer
        if v is None:
            return
        self._rot_updating = True
        r = v.vt.state.rotation
        self.rot_slider.setValue(int(round(r * 10)))
        self.rot_spin.setValue(r)
        self.tb_angle.setValue(r)
        self._rot_updating = False
        self.update_status()

    def _on_cursor(self, pt):
        v = self.viewer
        if v is None or pt is None:
            self.s_cursor.setText("")
            return
        x, y = pt
        cal = v.doc.calibration
        t = f"x {x:,.0f}  y {y:,.0f} px"
        if cal.valid:
            t += f"  ({x * cal.mpp_x:,.1f}, {y * cal.mpp_y:,.1f} µm)"
        self.s_cursor.setText(t)

    def update_status(self):
        v = self.viewer
        if v is None:
            for w in (self.s_mag, self.s_mpp, self.s_level, self.s_dims, self.s_rot, self.s_tiles):
                w.setText("")
            self.s_mem.setText(self._mem_text())
            return
        mag = v.magnification()
        native, how = v.native_magnification()
        if mag is None:
            self.s_mag.setText(f"Zoom {v.vt.state.scale * v.dpr * 100:.1f}% of native")
            info = "Scanner magnification unknown: presets are relative (40× preset = native resolution)."
        else:
            dig = v.is_digital_zoom()
            self.s_mag.setText(f"{mag:.1f}×" + (" (digital)" if dig else ""))
            info = (f"Scanner magnification: {native:g}× ({how}). Display {mag:.1f}×"
                    + (f" – digital zoom {v.vt.state.scale * v.dpr:.2f}× beyond the scanned resolution; no "
                       "additional optical detail." if dig else " – within the scanned resolution."))
        self.mag_info.setText(info)
        cal = v.doc.calibration
        self.s_mpp.setText(f"{cal.mpp:.4f} µm/px ({cal.source})" if cal.valid else "uncalibrated")
        L = v.current_level
        self.s_level.setText(f"Level {L} (÷{v.reader.level_downsamples[L]:g})")
        w, h = v.reader.dimensions
        self.s_dims.setText(f"{w:,} × {h:,} px")
        self.s_rot.setText(f"Rot {v.vt.state.rotation:.1f}°" + (" ⇋" if v.vt.state.flip_h else "")
                           + (" ⇵" if v.vt.state.flip_v else ""))
        pend = v.loader.pending
        self.s_tiles.setText(f"Tiles: {'loading ' + str(pend) if pend else 'ready'} · "
                             f"{v.loader.mean_latency_ms:.0f} ms · cache {self.cache.used_bytes / 2 ** 20:.0f}/"
                             f"{self.cache.max_bytes / 2 ** 20:.0f} MB")
        self.s_mem.setText(self._mem_text())
        a = v.doc.adjustments
        self.a_adj_bypass.blockSignals(True)
        self.a_adj_bypass.setChecked(a.enabled)
        self.a_adj_bypass.blockSignals(False)
        if v.compare_mode == "split":
            self.s_adj.setText("<span style='color:#ff9f1a'>Split: original | adjusted</span>")
        elif v.compare_mode == "original" and a.active:
            self.s_adj.setText("<b>Original shown</b>")
        elif a.active:
            self.s_adj.setText("<span style='color:#ff9f1a'><b>Adjusted display</b></span>")
        else:
            self.s_adj.setText("")

    def _mem_text(self) -> str:
        try:
            import psutil
            return f"RAM {psutil.Process().memory_info().rss / 2 ** 20:.0f} MB"
        except Exception:
            return ""

    def _update_enabled(self):
        v = self.viewer
        has = v is not None
        for a in (self.a_save, self.a_save_as, self.a_close, self.a_fit, self.a_1to1, self.a_zin, self.a_zout,
                  self.a_rotl, self.a_rotr, self.a_rot180, self.a_rot0, self.a_fliph, self.a_flipv, self.a_region,
                  self.a_export_view, self.a_export_cores, self.a_grid_rect, self.a_grid_corners, self.a_grid_lines,
                  self.a_core_ellipse, self.a_core_rect, self.a_core_poly, self.a_rotate_tool, self.a_calib,
                  self.a_bookmark, self.a_back, self.a_fwd):
            a.setEnabled(has)
        for a in (self.a_adjust, self.a_split, self.a_orig, self.a_adj_bypass, self.a_adj_reset):
            a.setEnabled(has)
        self.a_insert_line.setEnabled(has and v.selected_grid_object() is not None)
        self.a_export_cores.setEnabled(has and bool(v.doc.tma.all_cores()))
        self.mag_combo.setEnabled(has)
        self.tb_angle.setEnabled(has)

    # ================================================================== view operations
    def set_rotation(self, deg):
        if self.viewer:
            self.viewer.set_rotation(deg)

    def rotate_by(self, deg):
        if self.viewer:
            self.viewer.rotate_by(deg)

    def set_magnification(self, mag):
        if self.viewer:
            self.viewer.set_magnification(mag)

    def _mag_combo(self, i):
        mag = self.mag_combo.itemData(i)
        if mag:
            self.set_magnification(mag)
        self.mag_combo.setCurrentIndex(0)

    def _set_interp(self, on):
        for v in self.viewers():
            v.interpolate = on
            v.viewport().update()

    def _set_scalebar(self, on):
        for v in self.viewers():
            v.show_scale_bar = on
            v.viewport().update()

    def _set_icc(self, on):
        v = self.viewer
        if v is None:
            return
        v.reader.apply_icc = on
        self.cache.clear(v.doc.uid)
        v.viewport().update()

    def _set_gl(self, on):
        v = self.viewer
        if v is None:
            return
        ok = v.enable_gl(on)
        if on and not ok:
            self.statusBar().showMessage("OpenGL is unavailable – using CPU rendering.", 6000)
            self.cb_gl.blockSignals(True)
            self.cb_gl.setChecked(False)
            self.cb_gl.blockSignals(False)
        self.settings.set("use_gl", bool(on and ok))
        v.viewport().update()

    def _toggle_theme(self, dark):
        self.settings.set("theme", "dark" if dark else "light")
        apply_theme(QApplication.instance(), "dark" if dark else "light")

    def _toggle_overlays(self, on):
        self.display.mode = "all" if on else "none"
        self.tma_panel.load_display()
        self.update_all_viewers()

    def update_all_viewers(self):
        for v in self.viewers():
            v.viewport().update()
        self.navigator.update()

    def toggle_fullscreen(self, on):
        if on:
            self._fullscreen_state = [d for d in (self.dock_slides, self.dock_nav, self.dock_props, self.dock_tma,
                                                  self.dock_adjust)
                                      if d.isVisible()]
            for d in self._fullscreen_state:
                d.hide()
            self.menuBar().hide()
            for tb in self.findChildren(QToolBar):
                tb.hide()
            self.showFullScreen()
        else:
            for d in self._fullscreen_state or []:
                d.show()
            self.menuBar().show()
            for tb in self.findChildren(QToolBar):
                tb.show()
            self.showNormal()

    def show_adjustments(self):
        self.dock_adjust.show()
        self.dock_adjust.raise_()

    def set_compare(self, mode):
        if self.viewer is not None:
            self.viewer.set_compare_mode(mode)

    def _sync_compare_actions(self):
        v = self.viewer
        if v is None:
            return
        for a, m in ((self.a_split, "split"), (self.a_orig, "original")):
            a.blockSignals(True)
            a.setChecked(v.compare_mode == m)
            a.blockSignals(False)
        self.update_status()

    def _toggle_adjust_enabled(self, on):
        v = self.viewer
        if v is not None:
            v.doc.adjustments.enabled = on
            self.adjust_panel.load()
            v.viewport().update()
            self.update_status()

    def set_tool(self, factory):
        v = self.viewer
        if v is None:
            return
        v.set_tool(factory(v) if factory else None)

    def _insert_line_tool(self):
        v = self.viewer
        if v is None or v.selected_grid_object() is None:
            self.statusBar().showMessage("Select a grid first.", 4000)
            self.a_select.setChecked(True)
            return
        self.set_tool(lambda vv: T.LineTool(vv, "insert"))

    def _core_poly_tool(self):
        self.set_tool(lambda v: T.PolygonTool(v, lambda pts: v.request_core.emit(
            Core(shape="polygon", points=[list(p) for p in pts], modified=True)),
            "Place polygonal core: click vertices, double-click/Enter to finish (repeat). Esc to stop.",
            keep_active=True))

    # ================================================================== bookmarks
    def add_bookmark(self):
        v = self.viewer
        if v is None:
            return
        name, ok = QInputDialog.getText(self, "Add bookmark", "Name:", text=f"Bookmark {len(v.doc.bookmarks) + 1}")
        if ok:
            v.doc.bookmarks.append({"name": name, "view": v.vt.state.to_dict(),
                                    "created": _dt.datetime.now().isoformat(timespec="seconds")})
            v.doc.dirty = True
            self._refresh_bookmarks()

    def remove_bookmark(self):
        v = self.viewer
        r = self.bm_list.currentRow()
        if v is not None and r >= 0:
            del v.doc.bookmarks[r]
            v.doc.dirty = True
            self._refresh_bookmarks()

    def _refresh_bookmarks(self):
        self.bm_list.clear()
        v = self.viewer
        if v is None:
            return
        for b in v.doc.bookmarks:
            self.bm_list.addItem(b["name"])

    def _goto_bookmark(self, item):
        v = self.viewer
        b = v.doc.bookmarks[self.bm_list.row(item)]
        from ..core.geometry import ViewState
        v._apply_state(ViewState.from_dict(b["view"]))
        v._changed()
        self._sync_flip()

    # ================================================================== TMA: creation
    def create_grid(self, spec: dict):
        v = self.viewer
        if v is None:
            return
        doc = v.doc
        dlg = GridCreateDialog(doc, spec, doc.tma.next_grid_name(), self)
        if not dlg.exec():
            self.a_select.setChecked(True)
            return
        if "col_lines" in spec:
            g = TMAGrid(rows=spec["rows"], cols=spec["cols"], corners=[list(map(float, p)) for p in spec["corners"]],
                        col_lines=spec["col_lines"], row_lines=spec["row_lines"])
        else:
            g = TMAGrid(rows=dlg.rows.value(), cols=dlg.cols.value(), corners=[list(map(float, p)) for p in spec["corners"]])
            g.reset_lines_uniform()
        g.name = dlg.name.text().strip() or doc.tma.next_grid_name()
        g.color = doc.tma.next_color()
        g.naming = dlg.naming_w.naming()
        g.core_diameter = dlg.core_diameter_px()
        g.rebuild_cores(doc.name)
        doc.edit(f"Create grid {g.name}", lambda: doc.tma.grids.append(g))
        v.set_selection(g.uid, [])
        self.dock_tma.raise_()
        self.tma_panel.tabs.setCurrentIndex(0)
        self.a_select.setChecked(True)
        self.statusBar().showMessage(f"Grid {g.name} created: {g.rows}×{g.cols}. Drag handles to adjust; "
                                     "click a core to correct it.", 8000)

    def place_core(self, core: Core):
        v = self.viewer
        doc = v.doc
        cx, cy = core.centroid()
        target = None
        for g in reversed(doc.tma.grids):
            if g.visible and not g.locked and g.contains(cx, cy):
                cell = g.cell_at(cx, cy)
                if cell:
                    target = (g, cell)
                    break

        def fn():
            if target is None:
                core.label = f"Core{len(doc.tma.loose_cores) + 1}"
                core.label_custom = True
                doc.tma.loose_cores.append(core)
                return
            g, (r, c) = target
            existing = g.core_for_cell(r, c)
            if len(existing) == 1 and not existing[0].modified:
                k = existing[0]          # correct the automatic core of this cell
                for f in ("shape", "cx", "cy", "rx", "ry", "angle", "points"):
                    setattr(k, f, getattr(core, f))
                k.modified = True
                core.uid = k.uid
                return
            core.grid_id, core.row, core.col = g.uid, r, c
            g.cores.append(core)
            g.relabel(doc.name)
            if existing:
                core.label = f"{existing[0].label}-{len(existing) + 1}"
                core.label_custom = True
            g.sort_cores()
        doc.edit("Place core", fn)
        v.set_selection(target[0].uid if target else v.sel_grid, [core.uid])

    # ================================================================== TMA: edits on selection
    def _sel_cores(self):
        v = self.viewer
        if v is None:
            return []
        return [k for k in v.selected_core_objects() if not (v.doc.tma.grid_of(k) and v.doc.tma.grid_of(k).locked)]

    def set_core_attr(self, attr, value):
        ks = self._sel_cores()
        if not ks:
            self.statusBar().showMessage("Select one or more cores first.", 4000)
            return

        def fn():
            for k in ks:
                setattr(k, attr, value)
        self.doc.edit(f"Set {attr}", fn)

    def set_core_shape(self, shape):
        ks = self._sel_cores()

        def fn():
            for k in ks:
                if k.shape == shape:
                    continue
                if shape == "polygon":
                    k.to_polygon_shape()
                else:
                    if k.shape == "polygon":
                        x0, y0, x1, y1 = k.bbox()
                        k.cx, k.cy, k.rx, k.ry = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2, (y1 - y0) / 2
                        k.angle = 0.0
                    k.shape = shape
                    k.points = []
                k.modified = True
        if ks:
            self.doc.edit("Change core shape", fn)

    def reset_cores(self):
        ks = [k for k in self._sel_cores() if k.grid_id]

        def fn():
            for k in ks:
                k.modified = False
                k.exclusions = []
                g = self.doc.tma.grid_of(k)
                if g:
                    g.update_auto_cores()
        if ks:
            self.doc.edit("Reset core to grid", fn)

    def clear_exclusions(self):
        ks = self._sel_cores()
        if ks:
            self.doc.edit("Clear excluded fragments", lambda: [setattr(k, "exclusions", []) for k in ks])

    def delete_selected(self):
        v = self.viewer
        if v is None:
            return
        ks = self._sel_cores()
        if ks:
            def fn():
                for k in ks:
                    v.doc.tma.remove_core(k)
            v.doc.edit(f"Delete {len(ks)} core(s)", fn)
            v.set_selection(v.sel_grid, [])
            return
        if v.sel_line is not None:
            self.tma_panel.delete_selected_line()
            return
        if v.sel_grid:
            self.delete_grid()

    def assign_core_cell(self):
        ks = self._sel_cores()
        if len(ks) != 1:
            QMessageBox.information(self, "Assign core", "Select exactly one core.")
            return
        dlg = AssignCellDialog(self.doc, self)
        if dlg.exec():
            g, r, c = dlg.result_value()
            k = ks[0]
            self.doc.edit("Assign core to cell", lambda: self.doc.tma.assign_core(k, g, r, c, self.doc.name))

    def _need_one_core(self):
        ks = self._sel_cores()
        if len(ks) != 1:
            self.statusBar().showMessage("Select exactly one (unlocked) core first.", 5000)
            return None
        return ks[0]

    def tool_redraw_boundary(self):
        k = self._need_one_core()
        if k is None:
            return
        doc = self.doc

        def done(pts):
            def fn():
                k.shape = "polygon"
                k.points = [list(p) for p in pts]
                k.modified = True
            doc.edit("Draw core boundary", fn)
        self.set_tool(lambda v: T.PolygonTool(v, done, f"Draw new boundary for {k.label}: click vertices, "
                                                       "double-click/Enter to finish."))

    def tool_exclude_fragment(self):
        k = self._need_one_core()
        if k is None:
            return
        doc = self.doc
        self.set_tool(lambda v: T.PolygonTool(v, lambda pts: doc.edit("Exclude fragment", lambda: k.exclusions.append(
            [list(p) for p in pts])), f"Outline the fragment to exclude from {k.label}."))

    def tool_split(self):
        if self._need_one_core() is not None:
            self.set_tool(T.SplitTool)

    def zoom_to_core(self, uid):
        v = self.viewer
        k = v.doc.tma.core(uid) if v else None
        if k is None:
            return
        x0, y0, x1, y1 = k.bbox()
        v.zoom_to_box(x0, y0, x1, y1, 1.6)
        v.set_selection(k.grid_id or v.sel_grid, [uid])

    def start_review(self):
        self.dock_tma.show()
        self.dock_tma.raise_()
        self.tma_panel.tabs.setCurrentWidget(self.tma_panel.review_tab)

    # ================================================================== TMA: grid ops
    def edit_naming(self):
        v = self.viewer
        g = v.selected_grid_object() if v else None
        if g is None:
            self.statusBar().showMessage("Select a grid first.", 4000)
            return
        dlg = NamingDialog(g, v.doc.name, self)
        if dlg.exec():
            n = dlg.w.naming()
            keep = dlg.keep_custom.isChecked()

            def fn():
                g.naming = n
                if not keep:
                    for k in g.cores:
                        k.label_custom = False
                g.relabel(v.doc.name)
            v.doc.edit("Change naming", fn)

    def duplicate_grid(self):
        v = self.viewer
        g = v.selected_grid_object() if v else None
        if g is None:
            return
        out = []
        v.doc.edit("Duplicate grid", lambda: out.append(v.doc.tma.duplicate_grid(g, (g.width * 0.05, g.height * 0.05))))
        if out:
            out[0].relabel(v.doc.name)
            v.set_selection(out[0].uid, [])

    def delete_grid(self):
        v = self.viewer
        g = v.selected_grid_object() if v else None
        if g is None:
            return
        if g.locked:
            QMessageBox.information(self, "Delete grid", f"Grid {g.name} is locked. Unlock it first.")
            return
        r = QMessageBox.question(self, "Delete grid", f"Delete grid {g.name} with {len(g.cores)} cores and all "
                                 "their annotations? (This can be undone.)")
        if r == QMessageBox.StandardButton.Yes:
            v.doc.edit(f"Delete grid {g.name}", lambda: v.doc.tma.grids.remove(g))
            v.set_selection(None, [])

    # ================================================================== context menu
    def context_menu(self, pt, gpos):
        v = self.viewer
        doc = v.doc
        x, y = pt
        m = QMenu(self)
        k = v.default_tool.core_at(x, y)
        g = v.default_tool.grid_at(x, y)
        if k is not None:
            if k.uid not in v.sel_cores:
                v.set_selection(k.grid_id or v.sel_grid, [k.uid])
            locked = bool(doc.tma.grid_of(k) and doc.tma.grid_of(k).locked)
            m.addSection(f"Core {k.label}")
            sm = m.addMenu("Status")
            from ..tma.model import CORE_STATUSES, STATUS_LABELS
            for s in CORE_STATUSES:
                a = sm.addAction(STATUS_LABELS[s], lambda s=s: self.set_core_attr("status", s))
                a.setCheckable(True)
                a.setChecked(k.status == s)
            m.addAction("Include in analysis" if k.excluded else "Exclude from analysis",
                        lambda: self.set_core_attr("excluded", not k.excluded))
            m.addAction("Approve", lambda: self.set_core_attr("review", "approved"))
            m.addAction("Flag for review", lambda: self.set_core_attr("review", "flagged"))
            m.addAction("Edit comment…", lambda: self._comment_dialog(k))
            m.addSeparator()
            for t, fn in (("Draw boundary polygon", self.tool_redraw_boundary), ("Exclude fragment", self.tool_exclude_fragment),
                          ("Split core", self.tool_split), ("Reset to grid", self.reset_cores),
                          ("Associate with cell…", self.assign_core_cell), ("Delete core", self.delete_selected)):
                a = m.addAction(t, fn)
                a.setEnabled(not locked)
            m.addAction("Zoom to core", lambda: self.zoom_to_core(k.uid))
            m.addAction("Export this core…", self.export_cores_dialog)
        if g is not None:
            m.addSection(f"Grid {g.name}")
            m.addAction("Select grid", lambda: v.set_selection(g.uid, []))
            m.addAction("Unlock grid" if g.locked else "Lock grid",
                        lambda: doc.edit("Lock grid", lambda: setattr(g, "locked", not g.locked)))
            m.addAction("Hide grid", lambda: doc.edit("Hide grid", lambda: setattr(g, "visible", False)))
            cell = g.cell_at(x, y)
            if cell and not g.core_for_cell(*cell) and not g.locked:
                m.addAction("Add missing core region to this cell", lambda: self._add_cell_core(g, cell))
            m.addAction("Naming…", lambda: (v.set_selection(g.uid, []), self.edit_naming()))
            m.addAction("Duplicate grid", lambda: (v.set_selection(g.uid, []), self.duplicate_grid()))
            m.addAction("Delete grid…", lambda: (v.set_selection(g.uid, []), self.delete_grid()))
        m.addSection("View")
        m.addAction("Centre here", lambda: v.center_on(x, y))
        m.addAction("Add bookmark…", self.add_bookmark)
        m.addAction("Export current viewport…", lambda: self.export_region_dialog(None))
        m.exec(gpos)

    def _add_cell_core(self, g, cell):
        r, c = cell
        k = Core(grid_id=g.uid, row=r, col=c)
        self.doc.edit("Add core", lambda: (g.cores.append(k), g.update_auto_cores(), g.relabel(self.doc.name), g.sort_cores()))
        self.viewer.set_selection(g.uid, [k.uid])

    def _comment_dialog(self, k):
        text, ok = QInputDialog.getMultiLineText(self, f"Comment – {k.label}", "Comment:", k.comment)
        if ok:
            self.doc.edit("Comment", lambda: setattr(k, "comment", text))

    # ================================================================== export
    def _run_background(self, title, fn):
        """Run fn(progress_cb, cancelled_cb) in a thread with a modal progress dialog."""
        dlg = QProgressDialog(title, "Cancel", 0, 100, self)
        dlg.setWindowModality(Qt.WindowModality.WindowModal)
        dlg.setMinimumDuration(300)
        dlg.setValue(0)
        bridge = _Bridge()
        state = {"cancel": False, "result": None, "error": None, "done": False}
        bridge.progress.connect(lambda i, n: dlg.setValue(int(100 * i / max(1, n))))
        dlg.canceled.connect(lambda: state.update(cancel=True))

        def work():
            try:
                state["result"] = fn(lambda i, n: bridge.progress.emit(i, n), lambda: state["cancel"])
            except Exception as exc:
                state["error"] = exc
                if not isinstance(exc, ExportCancelled):
                    log.exception("%s failed", title)
            state["done"] = True
        t = threading.Thread(target=work, daemon=True)
        t.start()
        while not state["done"]:
            QApplication.processEvents()
            t.join(0.03)
        dlg.close()
        bridge.deleteLater()
        return state["result"], state["error"]

    def export_cores_dialog(self):
        v = self.viewer
        if v is None:
            return
        doc = v.doc
        allc = doc.tma.all_cores()
        g = v.selected_grid_object()
        counts = {"selected": len(v.sel_cores), "grid": len(g.cores) if g else 0,
                  "approved": sum(1 for k in allc if k.review == "approved"), "all": len(allc)}
        opts = CoreExportOptions.from_dict(self.settings.get_json("core_export", {}))
        dlg = CoreExportDialog(doc, opts, counts, self.settings.get("last_export_dir", self.settings.get("last_dir")), self)
        if not dlg.exec():
            return
        opts = dlg.options()
        self.settings.set_json("core_export", opts.to_dict())
        out = dlg.out.text()
        self.settings.set("last_export_dir", out)
        scope = dlg.scope.currentData()
        cores = {"selected": v.selected_core_objects(), "grid": list(g.cores) if g else [],
                 "approved": [k for k in allc if k.review == "approved"], "all": allc}[scope]
        if not cores:
            QMessageBox.information(self, "Export cores", "No cores in the chosen scope.")
            return
        view_state = v.vt.state.copy()
        res, err = self._run_background(f"Exporting {len(cores)} cores…", lambda p, c: export_cores(
            doc, cores, out, opts, view_state, p, c))
        if isinstance(err, ExportCancelled):
            self.statusBar().showMessage("Export cancelled", 5000)
            return
        if err:
            QMessageBox.critical(self, "Export failed", str(err))
            return
        msg = f"Exported {len(res['cores'])} core image(s) to:\n{out}"
        if res["skipped"]:
            msg += f"\n\nSkipped {len(res['skipped'])} (missing/excluded – see export options)."
        if res["errors"]:
            msg += f"\n\n{len(res['errors'])} error(s): " + "; ".join(f"{e['core_id']}: {e['error']}" for e in res["errors"][:5])
        QMessageBox.information(self, "Export cores", msg)

    def _region_from_tool(self, poly):
        self.a_select.setChecked(True)
        x0, y0 = poly.min(axis=0)
        x1, y1 = poly.max(axis=0)
        note = ""
        if abs(self.viewer.vt.state.rotation) % 90 > 1e-6:
            note = ("The view is rotated: the region is exported in the original slide orientation as the "
                    "axis-aligned bounding box of the drawn rectangle (no resampling).")
        self.export_region_dialog((x0, y0, x1, y1), note)

    def export_region_dialog(self, box=None, note=""):
        v = self.viewer
        if v is None:
            return
        if box is None:
            x0, y0, x1, y1 = v.vt.visible_bbox()
            W0, H0 = v.reader.dimensions
            box = (max(0, x0), max(0, y0), min(W0, x1), min(H0, y1))
            if v.vt.state.rotation % 90 != 0:
                note = ("The view is rotated: the axis-aligned bounding box of the viewport is exported in the "
                        "original slide orientation (no resampling).")
        dlg = RegionExportDialog(v.doc, box, self.settings.get("last_export_dir", self.settings.get("last_dir")), self, note)
        if not dlg.exec():
            return
        path = dlg.path.text()
        self.settings.set("last_export_dir", os.path.dirname(path))
        opts = dlg.options()
        ov = draw_overlays_on_export(v.doc) if opts.overlays else None
        res, err = self._run_background("Exporting region…", lambda p, c: export_region(v.doc, box, path, opts, p, c, ov))
        if isinstance(err, ExportCancelled):
            try:
                os.remove(path)
            except OSError:
                pass
            self.statusBar().showMessage("Export cancelled", 5000)
            return
        if err:
            QMessageBox.critical(self, "Export failed", str(err))
            return
        self.statusBar().showMessage(f"Exported {res['output_size_px'][0]}×{res['output_size_px'][1]} px to {path}", 8000)

    # ================================================================== table / grid I/O
    def export_core_table(self):
        d = self.doc
        if d is None:
            return
        p, _ = QFileDialog.getSaveFileName(self, "Export core table", os.path.join(self.settings.get("last_dir"),
                                           f"{d.name}_cores.csv"), "CSV (*.csv);;Excel (*.xlsx)")
        if p:
            tableio.export_core_table(d, p)
            self.statusBar().showMessage(f"Core table written to {p}", 6000)

    def import_core_table(self):
        d = self.doc
        if d is None:
            return
        p, _ = QFileDialog.getOpenFileName(self, "Import core identifiers", self.settings.get("last_dir"),
                                           "Tables (*.csv *.tsv *.txt *.xlsx)")
        if not p:
            return
        out = []
        try:
            d.edit("Import core table", lambda: out.append(tableio.import_core_table(d, p, self.viewer.selected_grid_object())))
        except Exception as exc:
            QMessageBox.critical(self, "Import failed", str(exc))
            return
        n, warns = out[0]
        msg = f"Updated {n} core(s)."
        if warns:
            msg += "\n\nWarnings:\n" + "\n".join(warns[:20]) + ("\n…" if len(warns) > 20 else "")
        QMessageBox.information(self, "Import core table", msg)

    def export_grids_json(self):
        d = self.doc
        if d is None:
            return
        p, _ = QFileDialog.getSaveFileName(self, "Export TMA grids", os.path.join(self.settings.get("last_dir"),
                                           f"{d.name}_grids.json"), "JSON (*.json)")
        if p:
            tableio.export_grids_json(d, p)

    def export_grid_csv(self):
        d = self.doc
        if d is None:
            return
        p, _ = QFileDialog.getSaveFileName(self, "Export grid geometry", os.path.join(self.settings.get("last_dir"),
                                           f"{d.name}_grids.csv"), "CSV (*.csv)")
        if p:
            tableio.export_grid_csv(d, p)

    def import_grids_json(self):
        d = self.doc
        if d is None:
            return
        p, _ = QFileDialog.getOpenFileName(self, "Import TMA grids", self.settings.get("last_dir"), "JSON (*.json)")
        if p:
            out = []
            try:
                d.edit("Import grids", lambda: out.append(tableio.import_grids_json(d, p)))
                self.statusBar().showMessage(f"Imported {out[0]} grid(s)", 5000)
            except Exception as exc:
                QMessageBox.critical(self, "Import failed", str(exc))

    def calibration_dialog(self):
        d = self.doc
        if d is None:
            return
        dlg = CalibrationDialog(d, self)
        if dlg.exec():
            d.set_manual_calibration(dlg.value())
            self._fill_metadata(d)
            self.tma_panel.refresh()
            self.update_all_viewers()

    # ================================================================== project
    def _project_dict(self, path):
        return build_project_dict([v.doc for v in self.viewers()], path, self.display.to_dict(),
                                  self.settings.get_json("core_export", {}), self.tabs.currentIndex())

    def save_project(self, save_as=False) -> bool:
        if not self.viewers():
            return False
        path = self.project_path
        if save_as or not path:
            first = self.viewers()[0].doc
            path, _ = QFileDialog.getSaveFileName(self, "Save project", os.path.join(
                os.path.dirname(first.path), first.name + PROJECT_EXT), f"GlycoSlide project (*{PROJECT_EXT})")
            if not path:
                return False
            if not path.lower().endswith(PROJECT_EXT):
                path += PROJECT_EXT
        try:
            write_json_atomic(path, self._project_dict(path))
        except Exception as exc:
            QMessageBox.critical(self, "Save failed", str(exc))
            return False
        self.project_path = path
        for v in self.viewers():
            v.doc.dirty = False
            v.doc.undo_stack.setClean()
        self.settings.add_recent(path)
        self.setWindowTitle(f"{os.path.basename(path)} – {APP_NAME} {__version__}")
        self.statusBar().showMessage(f"Project saved: {path}", 5000)
        return True

    def open_project_dialog(self):
        p, _ = QFileDialog.getOpenFileName(self, "Open project", self.settings.get("last_dir"),
                                           f"GlycoSlide project (*{PROJECT_EXT})")
        if p:
            self.open_project(p)

    def open_project(self, path, recovered=False):
        try:
            data = read_project(path)
        except Exception as exc:
            QMessageBox.critical(self, "Cannot open project", str(exc))
            return
        if not self._confirm_discard():
            return
        while self.tabs.count():
            self.close_tab(0) if not self.viewers()[0].doc.dirty else self._force_close(0)
        self.display.__dict__.update(TMADisplay.from_dict(data.get("tma_display")).__dict__)
        self.tma_panel.load_display()
        if data.get("export_preferences"):
            self.settings.set_json("core_export", data["export_preferences"])
        base_path = data.get("recovery_of") if recovered else path
        self.project_path = None if recovered else path
        if not recovered:
            self.settings.add_recent(path)
            self.setWindowTitle(f"{os.path.basename(path)} – {APP_NAME} {__version__}")
        for entry in data.get("slides", []):
            sp = resolve_slide_path(entry, base_path or path)
            if sp is None:
                r = QMessageBox.question(self, "Slide not found", f"The slide\n{entry.get('path')}\ncould not be "
                                         "found. Locate it?")
                if r == QMessageBox.StandardButton.Yes:
                    sp, _ = QFileDialog.getOpenFileName(self, f"Locate {entry.get('name')}", "", FILE_FILTER)
                if not sp:
                    continue

            def cb(doc, entry=entry, recovered=recovered):
                doc.load_dict(entry)
                if recovered:
                    doc.dirty = True
                dims = entry.get("level0_dimensions")
                if dims and list(doc.reader.dimensions) != list(dims):
                    QMessageBox.warning(self, "Slide changed", f"{doc.name}: image dimensions differ from the "
                                        "project. Grids may be misaligned.")
            self.open_slide_async(sp, cb)
        if recovered:
            self.project_path = data.get("recovery_of")

    def _force_close(self, idx):
        self.tabs.widget(idx).doc.dirty = False
        self.close_tab(idx)

    def _confirm_discard(self) -> bool:
        if any(v.doc.dirty for v in self.viewers()):
            r = QMessageBox.question(self, "Unsaved changes", "Save the current project first?",
                                     QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard |
                                     QMessageBox.StandardButton.Cancel)
            if r == QMessageBox.StandardButton.Cancel:
                return False
            if r == QMessageBox.StandardButton.Save and not self.save_project():
                return False
            for v in self.viewers():
                v.doc.dirty = False
        return True

    @staticmethod
    def recovery_path() -> str:
        return os.path.join(app_data_dir(), "recovery", "autosave" + PROJECT_EXT)

    def autosave(self):
        if not self.viewers():
            return
        try:
            d = self._project_dict(self.project_path)
            d["recovery_of"] = self.project_path
            write_json_atomic(self.recovery_path(), d)
            log.info("Recovery autosave written")
        except Exception as exc:
            log.warning("Autosave failed: %s", exc)

    def check_recovery(self):
        p = self.recovery_path()
        if not os.path.exists(p):
            return
        t = _dt.datetime.fromtimestamp(os.path.getmtime(p)).strftime("%Y-%m-%d %H:%M")
        r = QMessageBox.question(self, "Recover session", f"GlycoSlide Viewer did not close normally. Restore the "
                                 f"session autosaved at {t} (slides, grids and core corrections)?")
        if r == QMessageBox.StandardButton.Yes:
            self.open_project(p, recovered=True)
        else:
            try:
                os.replace(p, p + ".discarded")
            except OSError:
                pass

    # ================================================================== misc
    def preferences(self):
        dlg = PreferencesDialog(self.settings, self)
        if dlg.exec():
            dlg.apply()
            apply_theme(QApplication.instance(), self.settings.get("theme"))
            self.a_theme.setChecked(self.settings.get("theme") != "light")
            self.cache.set_max_bytes(self.settings.get("tile_cache_mb") * 1024 * 1024)
            self.autosave_timer.setInterval(self.settings.get("autosave_minutes") * 60_000)
            for v in self.viewers():
                v.missing_style = self.settings.get("missing_region")
                v.sensitivity = self.settings.get("zoom_sensitivity")
                if v.reader.apply_icc != self.settings.get("apply_icc"):
                    v.reader.apply_icc = self.settings.get("apply_icc")
                    self.cache.clear(v.doc.uid)
                v.viewport().update()

    def open_manual(self):
        here = os.path.dirname(os.path.abspath(__file__))
        for cand in (os.path.join(here, "..", "..", "docs", "USER_MANUAL.md"),
                     os.path.join(here, "..", "docs", "USER_MANUAL.md")):
            if os.path.exists(cand):
                QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(cand)))
                return
        QMessageBox.information(self, "User manual", "docs/USER_MANUAL.md was not found next to the application.")

    def about(self):
        QMessageBox.about(self, f"About {APP_NAME}",
                          f"<b>{APP_NAME}</b> {__version__}<br>Whole-slide image viewer and TMA grid manager.<br><br>"
                          "<b>For research use only.</b> Not a medical device and not validated for diagnosis.<br><br>"
                          "Uses OpenSlide (LGPL-2.1), Qt/PySide6 (LGPL-3), tifffile (BSD), NumPy, Pillow, OpenCV.")

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if paths:
            self.open_paths(paths)

    def closeEvent(self, e):
        if not self._confirm_discard():
            e.ignore()
            return
        for v in self.viewers():
            v.shutdown()
            v.doc.reader.close()
        try:
            os.remove(self.recovery_path())
        except OSError:
            pass
        e.accept()
