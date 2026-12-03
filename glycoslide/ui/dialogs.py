"""Dialogs: grid creation/naming, exports, calibration, preferences, diagnostics."""
from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ..export.exporter import CoreExportOptions, RegionExportOptions
from ..tma.naming import NamingScheme


def _buttons(dlg) -> QDialogButtonBox:
    bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    bb.accepted.connect(dlg.accept)
    bb.rejected.connect(dlg.reject)
    return bb


class ColorButton(QPushButton):
    def __init__(self, color: str = "#00b4ff", allow_none=False, parent=None):
        super().__init__(parent)
        self.allow_none = allow_none
        self.set_color(color)
        self.clicked.connect(self._pick)

    def set_color(self, c: str) -> None:
        self.color = c
        if c:
            self.setText(c)
            self.setStyleSheet(f"QPushButton {{ background: {c}; color: {'#000' if QColor(c).lightness() > 128 else '#fff'}; }}")
        else:
            self.setText("(grid colour)")
            self.setStyleSheet("")

    def _pick(self):
        c = QColorDialog.getColor(QColor(self.color or "#ffffff"), self, "Choose colour")
        if c.isValid():
            self.set_color(c.name())
            self.colorChanged()

    def colorChanged(self):  # overridable hook
        pass


# ===================================================================================== naming
class NamingWidget(QWidget):
    def __init__(self, naming: NamingScheme, rows: int, cols: int, grid_name: str, slide_name: str, parent=None):
        super().__init__(parent)
        self.rows, self.cols, self.grid_name, self.slide_name = rows, cols, grid_name, slide_name
        f = QFormLayout(self)
        f.setContentsMargins(0, 0, 0, 0)
        self.template = QComboBox()
        self.template.setEditable(True)
        self.template.addItems(["{row}{col}", "{grid}_{row}{col}", "{slide}_{grid}_{row}{col}", "Core{index}",
                                "{grid}_Core{index}"])
        self.template.setCurrentText(naming.template)
        self.row_style = QComboBox()
        self.row_style.addItems(["alpha", "numeric"])
        self.row_style.setCurrentText(naming.row_style)
        self.col_style = QComboBox()
        self.col_style.addItems(["numeric", "alpha"])
        self.col_style.setCurrentText(naming.col_style)
        self.origin = QComboBox()
        self.origin.addItems(list(NamingScheme.ORIGINS))
        self.origin.setCurrentText(naming.origin)
        self.pad = QSpinBox()
        self.pad.setRange(0, 4)
        self.pad.setValue(naming.zero_pad)
        self.start = QSpinBox()
        self.start.setRange(0, 1)
        self.start.setValue(naming.start)
        self.preview = QLabel()
        self.preview.setStyleSheet("color: palette(link);")
        f.addRow("Template", self.template)
        f.addRow("Row labels", self.row_style)
        f.addRow("Column labels", self.col_style)
        f.addRow("Numbering origin", self.origin)
        f.addRow("Zero padding", self.pad)
        f.addRow("First number", self.start)
        f.addRow("Example", self.preview)
        f.addRow(QLabel("<small>Placeholders: {row} {col} {grid} {slide} {index}</small>"))
        for w in (self.template, self.row_style, self.col_style, self.origin):
            (w.currentTextChanged if isinstance(w, QComboBox) else w.textChanged).connect(self.update_preview)
        self.pad.valueChanged.connect(self.update_preview)
        self.start.valueChanged.connect(self.update_preview)
        self.update_preview()

    def naming(self) -> NamingScheme:
        n = NamingScheme(template=self.template.currentText() or "{row}{col}", row_style=self.row_style.currentText(),
                         col_style=self.col_style.currentText(), zero_pad=self.pad.value(), start=self.start.value())
        n.origin = self.origin.currentText()
        return n

    def update_preview(self, *_):
        n = self.naming()
        r, c = max(1, self.rows), max(1, self.cols)
        ex = [n.core_label(0, 0, r, c, self.grid_name, self.slide_name),
              n.core_label(0, min(1, c - 1), r, c, self.grid_name, self.slide_name),
              n.core_label(r - 1, c - 1, r, c, self.grid_name, self.slide_name)]
        self.preview.setText(f"top-left {ex[0]}, next {ex[1]}, bottom-right {ex[2]}")


class GridCreateDialog(QDialog):
    def __init__(self, doc, spec: dict, default_name: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Create TMA Grid")
        self.doc = doc
        lay = QVBoxLayout(self)
        f = QFormLayout()
        self.name = QLineEdit(default_name)
        self.rows = QSpinBox()
        self.rows.setRange(1, 200)
        self.rows.setValue(int(spec.get("rows", 6)))
        self.cols = QSpinBox()
        self.cols.setRange(1, 200)
        self.cols.setValue(int(spec.get("cols", 8)))
        fixed = "col_lines" in spec
        self.rows.setEnabled(not fixed)
        self.cols.setEnabled(not fixed)
        cal = doc.calibration
        self.unit_um = cal.valid
        self.diam = QDoubleSpinBox()
        self.diam.setDecimals(1)
        self.diam.setRange(0, 1e6)
        self.diam.setSpecialValueText("automatic (80 % of spacing)")
        self.diam.setSuffix(" µm" if self.unit_um else " px")
        f.addRow("Grid name", self.name)
        f.addRow("Rows", self.rows)
        f.addRow("Columns", self.cols)
        f.addRow("Core diameter", self.diam)
        lay.addLayout(f)
        gb = QGroupBox("Core identifiers")
        gl = QVBoxLayout(gb)
        self.naming_w = NamingWidget(NamingScheme(), self.rows.value(), self.cols.value(), default_name, doc.name)
        gl.addWidget(self.naming_w)
        lay.addWidget(gb)
        self.rows.valueChanged.connect(self._sync)
        self.cols.valueChanged.connect(self._sync)
        self.name.textChanged.connect(self._sync)
        lay.addWidget(_buttons(self))

    def _sync(self, *_):
        self.naming_w.rows, self.naming_w.cols = self.rows.value(), self.cols.value()
        self.naming_w.grid_name = self.name.text()
        self.naming_w.update_preview()

    def core_diameter_px(self) -> float | None:
        v = self.diam.value()
        if v <= 0:
            return None
        return v / self.doc.calibration.mpp if self.unit_um else v


class NamingDialog(QDialog):
    def __init__(self, grid, slide_name: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Core naming – {grid.name}")
        lay = QVBoxLayout(self)
        self.w = NamingWidget(grid.naming, grid.rows, grid.cols, grid.name, slide_name)
        lay.addWidget(self.w)
        self.keep_custom = QCheckBox("Keep manually edited identifiers")
        self.keep_custom.setChecked(True)
        lay.addWidget(self.keep_custom)
        lay.addWidget(_buttons(self))


# ===================================================================================== exports
class CoreExportDialog(QDialog):
    SCOPES = [("selected", "Selected core(s)"), ("grid", "All cores in selected grid"),
              ("approved", "All approved cores"), ("all", "All cores (all grids)")]

    def __init__(self, doc, opts: CoreExportOptions, counts: dict, last_dir: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Export TMA cores")
        self.doc = doc
        lay = QVBoxLayout(self)
        f = QFormLayout()
        self.scope = QComboBox()
        for key, label in self.SCOPES:
            self.scope.addItem(f"{label} ({counts.get(key, 0)})", key)
        if counts.get("selected", 0) == 0:
            self.scope.setCurrentIndex(1 if counts.get("grid", 0) else 3)
        self.fmt = QComboBox()
        self.fmt.addItems(["png", "tiff", "jpeg"])
        self.fmt.setCurrentText(opts.fmt)
        self.ds = QDoubleSpinBox()
        self.ds.setRange(1, 256)
        self.ds.setDecimals(2)
        self.ds.setValue(opts.downsample)
        self.ds.setSpecialValueText("1 (native scanner resolution)")
        self.res_info = QLabel()
        self.crop = QComboBox()
        for k, t in (("core", "Core boundary (ellipse / polygon)"), ("cell", "Grid cell"), ("bbox", "Core bounding rectangle")):
            self.crop.addItem(t, k)
        self.crop.setCurrentIndex(["core", "cell", "bbox"].index(opts.crop))
        self.bg = QComboBox()
        self.bg.addItems(["transparent", "white", "black"])
        self.bg.setCurrentText(opts.background)
        self.margin = QDoubleSpinBox()
        self.margin.setRange(0, 1e5)
        self.margin.setValue(opts.margin_px)
        self.margin.setSuffix(" px (level 0)")
        self.orient = QComboBox()
        for k, t in (("original", "Original slide orientation (no resampling)"),
                     ("view", "As displayed (current rotation/flip – resampled)"),
                     ("grid", "Grid-aligned (rotation corrected – resampled)")):
            self.orient.addItem(t, k)
        self.orient.setCurrentIndex(["original", "view", "grid"].index(opts.orientation))
        self.interp = QComboBox()
        self.interp.addItems(["bilinear", "bicubic", "nearest"])
        self.interp.setCurrentText(opts.interpolation)
        self.icc = QCheckBox("Apply embedded ICC profile (sRGB output)")
        self.icc.setChecked(opts.colour_managed)
        self.icc.setEnabled(bool(doc.reader.icc_profile))
        self.sb = QCheckBox("Burn in scale bar")
        self.sb.setChecked(opts.scale_bar)
        self.sb.setEnabled(doc.calibration.valid)
        if not doc.calibration.valid:
            self.sb.setToolTip("Unavailable: the slide has no valid spatial calibration")
        self.lbl = QCheckBox("Burn in core identifier")
        self.lbl.setChecked(opts.label)
        self.adj = QCheckBox("Use adjusted colours (as displayed)")
        self.adj.setEnabled(doc.adjustments.active)
        self.adj.setChecked(opts.adjusted and doc.adjustments.active)
        self.adj.setToolTip(("Current adjustments: " + doc.adjustments.describe()) if doc.adjustments.active
                            else "No display adjustments are active: original colours are exported")
        self.q = QSpinBox()
        self.q.setRange(50, 100)
        self.q.setValue(opts.jpeg_quality)
        self.comp = QComboBox()
        self.comp.addItems(["zlib", "lzw", "none", "jpeg"])
        self.comp.setCurrentText(opts.tiff_compression)
        self.tpl = QLineEdit(opts.filename_template)
        self.tpl.setToolTip("Placeholders: {slide} {grid} {core} {row} {col} {patient} {index}")
        self.inc_missing = QCheckBox("Include cores marked missing")
        self.inc_missing.setChecked(opts.include_missing)
        self.inc_excl = QCheckBox("Include excluded cores")
        self.inc_excl.setChecked(opts.include_excluded)
        self.out = QLineEdit(last_dir)
        b = QPushButton("…")
        b.clicked.connect(self._browse)
        row = QHBoxLayout()
        row.addWidget(self.out)
        row.addWidget(b)
        f.addRow("Cores", self.scope)
        f.addRow("Format", self.fmt)
        f.addRow("Downsample", self.ds)
        f.addRow("", self.res_info)
        f.addRow("Crop", self.crop)
        f.addRow("Background outside crop", self.bg)
        f.addRow("Margin", self.margin)
        f.addRow("Orientation", self.orient)
        f.addRow("Rotation interpolation", self.interp)
        f.addRow("JPEG quality", self.q)
        f.addRow("TIFF compression", self.comp)
        f.addRow("File names", self.tpl)
        f.addRow(self.icc)
        f.addRow(self.sb)
        f.addRow(self.lbl)
        f.addRow(self.adj)
        f.addRow(self.inc_missing)
        f.addRow(self.inc_excl)
        f.addRow("Output folder", row)
        lay.addLayout(f)
        note = QLabel("<small>Pixels are read from the source image (not the screen). A metadata JSON and CSV "
                      "file documenting coordinates, calibration and processing are written alongside.</small>")
        note.setWordWrap(True)
        lay.addWidget(note)
        lay.addWidget(_buttons(self))
        self.ds.valueChanged.connect(self._info)
        self.fmt.currentTextChanged.connect(self._info)
        self.orient.currentIndexChanged.connect(self._info)
        self._info()

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "Output folder", self.out.text())
        if d:
            self.out.setText(d)

    def _info(self, *_):
        cal = self.doc.calibration
        ds = self.ds.value()
        txt = f"{cal.mpp * ds:.4f} µm/px" if cal.valid else "uncalibrated"
        if ds > 1:
            txt += " – area-averaged from the pyramid"
        self.res_info.setText(txt)
        self.interp.setEnabled(self.orient.currentData() != "original")
        self.q.setEnabled(self.fmt.currentText() == "jpeg" or self.comp.currentText() == "jpeg")
        self.comp.setEnabled(self.fmt.currentText() == "tiff")
        if self.fmt.currentText() == "jpeg" and self.bg.currentText() == "transparent":
            self.bg.setCurrentText("white")

    def accept(self):
        if not self.out.text().strip():
            self._browse()
            if not self.out.text().strip():
                return
        super().accept()

    def options(self) -> CoreExportOptions:
        return CoreExportOptions(fmt=self.fmt.currentText(), downsample=self.ds.value(), crop=self.crop.currentData(),
                                 background=self.bg.currentText(), margin_px=self.margin.value(),
                                 orientation=self.orient.currentData(), interpolation=self.interp.currentText(),
                                 colour_managed=self.icc.isChecked(), scale_bar=self.sb.isChecked(),
                                 label=self.lbl.isChecked(), jpeg_quality=self.q.value(),
                                 tiff_compression=self.comp.currentText(), filename_template=self.tpl.text(),
                                 include_missing=self.inc_missing.isChecked(),
                                 include_excluded=self.inc_excl.isChecked(), adjusted=self.adj.isChecked())


class RegionExportDialog(QDialog):
    def __init__(self, doc, box, last_dir: str, parent=None, note: str = ""):
        super().__init__(parent)
        self.setWindowTitle("Export region from source image")
        self.doc, self.box = doc, box
        lay = QVBoxLayout(self)
        x0, y0, x1, y1 = box
        info = QLabel(f"Region (level-0 px): x {x0:.0f}–{x1:.0f}, y {y0:.0f}–{y1:.0f}  "
                      f"({x1 - x0:.0f} × {y1 - y0:.0f} px; {doc.length_text(x1 - x0)} × {doc.length_text(y1 - y0)})")
        info.setWordWrap(True)
        lay.addWidget(info)
        if note:
            n = QLabel(f"<small>{note}</small>")
            n.setWordWrap(True)
            lay.addWidget(n)
        f = QFormLayout()
        self.fmt = QComboBox()
        self.fmt.addItems(["tiff", "bigtiff", "png", "jpeg"])
        self.ds = QDoubleSpinBox()
        self.ds.setRange(1, 1024)
        self.ds.setDecimals(2)
        self.ds.setValue(1.0)
        self.ds.setSpecialValueText("1 (native scanner resolution)")
        self.dims = QLabel()
        self.comp = QComboBox()
        self.comp.addItems(["zlib", "lzw", "jpeg", "none"])
        self.q = QSpinBox()
        self.q.setRange(50, 100)
        self.q.setValue(95)
        self.bg = QComboBox()
        self.bg.addItems(["white", "black", "transparent"])
        self.icc = QCheckBox("Apply embedded ICC profile")
        self.icc.setChecked(True)
        self.icc.setEnabled(bool(doc.reader.icc_profile))
        self.sb = QCheckBox("Burn in scale bar (PNG/JPEG)")
        self.sb.setEnabled(doc.calibration.valid)
        self.ov = QCheckBox("Burn in TMA grid/core outlines (PNG/JPEG)")
        self.adj = QCheckBox("Use adjusted colours (as displayed)")
        self.adj.setEnabled(doc.adjustments.active)
        if doc.adjustments.active:
            self.adj.setToolTip("Current adjustments: " + doc.adjustments.describe())
        self.dpi = QCheckBox("Write resolution (DPI) metadata")
        self.dpi.setChecked(True)
        self.path = QLineEdit(os.path.join(last_dir or os.path.expanduser("~"), f"{doc.name}_region.tif"))
        b = QPushButton("…")
        b.clicked.connect(self._browse)
        row = QHBoxLayout()
        row.addWidget(self.path)
        row.addWidget(b)
        f.addRow("Format", self.fmt)
        f.addRow("Downsample", self.ds)
        f.addRow("Output size", self.dims)
        f.addRow("TIFF compression", self.comp)
        f.addRow("JPEG quality", self.q)
        f.addRow("Missing-data background", self.bg)
        f.addRow(self.icc)
        f.addRow(self.dpi)
        f.addRow(self.sb)
        f.addRow(self.ov)
        f.addRow(self.adj)
        f.addRow("File", row)
        lay.addLayout(f)
        lay.addWidget(_buttons(self))
        self.ds.valueChanged.connect(self._update)
        self.fmt.currentTextChanged.connect(self._fmt_changed)
        self._update()

    def _fmt_changed(self, fmt):
        ext = {"tiff": ".tif", "bigtiff": ".tif", "png": ".png", "jpeg": ".jpg"}[fmt]
        base = os.path.splitext(self.path.text())[0]
        self.path.setText(base + ext)
        self._update()

    def _browse(self):
        p, _ = QFileDialog.getSaveFileName(self, "Export region", self.path.text())
        if p:
            self.path.setText(p)

    def _update(self, *_):
        x0, y0, x1, y1 = self.box
        ds = self.ds.value()
        w, h = int(round((x1 - x0) / ds)), int(round((y1 - y0) / ds))
        mp = w * h / 1e6
        txt = f"{w} × {h} px ({mp:.1f} MP, ~{w * h * 3 / 2 ** 20:.0f} MB uncompressed)"
        if self.fmt.currentText() in ("png", "jpeg") and w * h > 300e6:
            txt += " – too large for PNG/JPEG, use TIFF"
        self.dims.setText(txt)

    def options(self) -> RegionExportOptions:
        return RegionExportOptions(fmt=self.fmt.currentText(), downsample=self.ds.value(),
                                   colour_managed=self.icc.isChecked(), tiff_compression=self.comp.currentText(),
                                   jpeg_quality=self.q.value(), write_dpi=self.dpi.isChecked(),
                                   background=self.bg.currentText(), scale_bar=self.sb.isChecked(),
                                   overlays=self.ov.isChecked(), adjusted=self.adj.isChecked())


# ===================================================================================== misc dialogs
class CalibrationDialog(QDialog):
    def __init__(self, doc, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Spatial calibration")
        lay = QVBoxLayout(self)
        rc = doc.reader.calibration
        lay.addWidget(QLabel("Scanner metadata: " + (f"{rc.mpp_x:.5f} × {rc.mpp_y:.5f} µm/px" if rc.valid else
                                                     "no calibration found")))
        self.use_manual = QCheckBox("Use manual calibration (overrides metadata)")
        self.use_manual.setChecked(doc.manual_calibration is not None)
        self.mpp = QDoubleSpinBox()
        self.mpp.setDecimals(5)
        self.mpp.setRange(0.00001, 1000)
        self.mpp.setValue(doc.manual_calibration.mpp if doc.manual_calibration else (rc.mpp or 0.25))
        self.mpp.setSuffix(" µm/px")
        f = QFormLayout()
        f.addRow(self.use_manual)
        f.addRow("Micrometres per level-0 pixel", self.mpp)
        lay.addLayout(f)
        hint = QLabel("<small>Enter the value from a calibrated reference (e.g. a stage micrometer imaged with the "
                      "same scanner settings). Measurements are reported in µm only with valid calibration; "
                      "manual calibration is labelled as such in exports.</small>")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        lay.addWidget(_buttons(self))

    def value(self) -> float | None:
        return self.mpp.value() if self.use_manual.isChecked() else None


class PreferencesDialog(QDialog):
    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Preferences")
        self.s = settings
        f = QFormLayout(self)
        self.theme = QComboBox()
        self.theme.addItems(["dark", "light"])
        self.theme.setCurrentText(settings.get("theme"))
        self.cache = QSpinBox()
        self.cache.setRange(64, 32768)
        self.cache.setSingleStep(128)
        self.cache.setSuffix(" MB")
        self.cache.setValue(settings.get("tile_cache_mb"))
        self.workers = QSpinBox()
        self.workers.setRange(1, 16)
        self.workers.setValue(settings.get("tile_workers"))
        self.gl = QCheckBox("Use OpenGL (GPU) compositing when available")
        self.gl.setChecked(settings.get("use_gl"))
        self.icc = QCheckBox("Apply embedded ICC colour profiles")
        self.icc.setChecked(settings.get("apply_icc"))
        self.sens = QDoubleSpinBox()
        self.sens.setRange(0.2, 5)
        self.sens.setSingleStep(0.1)
        self.sens.setValue(settings.get("zoom_sensitivity"))
        self.autosave = QSpinBox()
        self.autosave.setRange(1, 60)
        self.autosave.setSuffix(" min")
        self.autosave.setValue(settings.get("autosave_minutes"))
        self.missing = QComboBox()
        self.missing.addItems(["white", "checker", "background"])
        self.missing.setCurrentText(settings.get("missing_region"))
        f.addRow("Theme", self.theme)
        f.addRow("Tile cache limit", self.cache)
        f.addRow("Tile loader threads (new tabs)", self.workers)
        f.addRow(self.gl)
        f.addRow(self.icc)
        f.addRow("Zoom sensitivity", self.sens)
        f.addRow("Recovery autosave every", self.autosave)
        f.addRow("Unscanned / transparent areas", self.missing)
        f.addRow(_buttons(self))

    def apply(self):
        s = self.s
        s.set("theme", self.theme.currentText())
        s.set("tile_cache_mb", self.cache.value())
        s.set("tile_workers", self.workers.value())
        s.set("use_gl", self.gl.isChecked())
        s.set("apply_icc", self.icc.isChecked())
        s.set("zoom_sensitivity", self.sens.value())
        s.set("autosave_minutes", self.autosave.value())
        s.set("missing_region", self.missing.currentText())


class DiagnosticsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        from ..core.diagnostics import run_diagnostics
        from ..core.logging_setup import log_dir
        self.setWindowTitle("Dependency diagnostics")
        self.resize(720, 380)
        lay = QVBoxLayout(self)
        rows = run_diagnostics()
        t = QTableWidget(len(rows), 3)
        t.setHorizontalHeaderLabels(["Component", "Status", "Details"])
        for i, (n, ok, v) in enumerate(rows):
            t.setItem(i, 0, QTableWidgetItem(n))
            it = QTableWidgetItem("OK" if ok else "missing")
            it.setForeground(QColor("#34c759" if ok else "#ff453a"))
            t.setItem(i, 1, it)
            t.setItem(i, 2, QTableWidgetItem(v))
        t.horizontalHeader().setStretchLastSection(True)
        t.resizeColumnsToContents()
        lay.addWidget(t)
        lay.addWidget(QLabel(f"Log folder: {log_dir()}"))
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)


class AssignCellDialog(QDialog):
    def __init__(self, doc, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Associate core with grid cell")
        self.doc = doc
        f = QFormLayout(self)
        self.grid = QComboBox()
        self.grid.addItem("(no grid – independent core)", None)
        for g in doc.tma.grids:
            self.grid.addItem(g.name, g.uid)
        self.row = QSpinBox()
        self.col = QSpinBox()
        f.addRow("Grid", self.grid)
        f.addRow("Row (1-based)", self.row)
        f.addRow("Column (1-based)", self.col)
        f.addRow(_buttons(self))
        self.grid.currentIndexChanged.connect(self._limits)
        self._limits()

    def _limits(self, *_):
        g = self.doc.tma.grid(self.grid.currentData())
        self.row.setEnabled(g is not None)
        self.col.setEnabled(g is not None)
        if g:
            self.row.setRange(1, g.rows)
            self.col.setRange(1, g.cols)

    def result_value(self):
        g = self.doc.tma.grid(self.grid.currentData())
        return g, (self.row.value() - 1 if g else None), (self.col.value() - 1 if g else None)


__all__ = ["GridCreateDialog", "NamingDialog", "CoreExportDialog", "RegionExportDialog", "CalibrationDialog",
           "PreferencesDialog", "DiagnosticsDialog", "AssignCellDialog", "ColorButton", "Qt"]
