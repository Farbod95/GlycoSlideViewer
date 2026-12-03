"""TMA Grid Manager: hierarchy, editable core table, core correction, review mode, display settings."""
from __future__ import annotations

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt
from PySide6.QtGui import QBrush, QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QGridLayout,
                               QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QProgressBar,
                               QPushButton, QSpinBox, QStyledItemDelegate, QTableView, QTabWidget, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from ..render.overlays import DISPLAY_MODES
from ..tma.model import CORE_STATUSES, REVIEW_STATES, STATUS_LABELS, merge_cores
from .dialogs import ColorButton

COLS = [("grid", "Grid"), ("core", "Core ID"), ("row", "Row"), ("col", "Col"), ("patient", "Patient ID"),
        ("status", "Status"), ("excluded", "Excl."), ("review", "Review"), ("analysis", "Analysis"),
        ("size", "Core size"), ("barea", "Boundary area"), ("tarea", "Tissue area"), ("tissue", "Tissue type"),
        ("cond", "Condition"), ("comment", "Comments")]
EDITABLE = {"core", "patient", "status", "review", "tissue", "cond", "comment"}
FIELD = {"core": "label", "patient": "patient_id", "tissue": "tissue_type", "cond": "condition",
         "comment": "comment", "status": "status", "review": "review"}


class CoreTableModel(QAbstractTableModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.doc = None
        self.cores = []
        self.filter = "all"

    def set_doc(self, doc):
        self.doc = doc
        self.refresh()

    def refresh(self):
        self.beginResetModel()
        if self.doc is None:
            self.cores = []
        else:
            tma = self.doc.tma
            f = self.filter
            if f == "all":
                self.cores = tma.all_cores()
            elif f == "loose":
                self.cores = list(tma.loose_cores)
            elif f == "flagged":
                self.cores = [k for k in tma.all_cores() if k.review == "flagged"]
            elif f == "unsuitable":
                self.cores = [k for k in tma.all_cores() if not k.suitable_for_analysis]
            else:
                g = tma.grid(f)
                self.cores = list(g.cores) if g else []
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.cores)

    def columnCount(self, parent=QModelIndex()):
        return len(COLS)

    def headerData(self, s, o, role=Qt.ItemDataRole.DisplayRole):
        if o == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return COLS[s][1]
        return None

    def _value(self, k, key):
        g = self.doc.tma.grid_of(k)
        if key == "grid":
            return g.name if g else "(independent)"
        if key == "core":
            return k.label
        if key == "row":
            return g.naming.row_label(k.row, g.rows) if (g and k.row is not None) else ""
        if key == "col":
            return g.naming.col_label(k.col, g.cols) if (g and k.col is not None) else ""
        if key == "patient":
            return k.patient_id
        if key == "status":
            return STATUS_LABELS.get(k.status, k.status)
        if key == "excluded":
            return ""
        if key == "review":
            return k.review
        if key == "analysis":
            return k.analysis_status()
        if key == "size":
            w, h = k.size_px()
            return f"{self.doc.length_text(w)} × {self.doc.length_text(h)}"
        if key == "barea":
            return self.doc.area_text(k.boundary_area_px())
        if key == "tarea":
            return self.doc.area_text(k.tissue_area_px) if k.tissue_area_px is not None else "not measured"
        if key == "tissue":
            return k.tissue_type
        if key == "cond":
            return k.condition
        if key == "comment":
            return k.comment
        return ""

    def data(self, idx, role=Qt.ItemDataRole.DisplayRole):
        if not idx.isValid():
            return None
        k = self.cores[idx.row()]
        key = COLS[idx.column()][0]
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole):
            if role == Qt.ItemDataRole.EditRole and key in ("status", "review"):
                return getattr(k, FIELD[key])
            return self._value(k, key)
        if role == Qt.ItemDataRole.CheckStateRole and key == "excluded":
            return Qt.CheckState.Checked if k.excluded else Qt.CheckState.Unchecked
        if role == Qt.ItemDataRole.ForegroundRole:
            if key == "status" and k.status != "ok":
                return QBrush(QColor("#ff9500" if k.status != "missing" else "#ff453a"))
            if key == "analysis":
                return QBrush(QColor("#34c759" if k.suitable_for_analysis else "#8e8e93"))
            if key == "review" and k.review == "flagged":
                return QBrush(QColor("#ff9500"))
        if role == Qt.ItemDataRole.UserRole:
            return k.uid
        return None

    def flags(self, idx):
        f = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        key = COLS[idx.column()][0]
        if key in EDITABLE:
            f |= Qt.ItemFlag.ItemIsEditable
        if key == "excluded":
            f |= Qt.ItemFlag.ItemIsUserCheckable
        return f

    def setData(self, idx, value, role=Qt.ItemDataRole.EditRole):
        if not idx.isValid() or self.doc is None:
            return False
        k = self.cores[idx.row()]
        key = COLS[idx.column()][0]
        doc = self.doc
        if key == "excluded" and role == Qt.ItemDataRole.CheckStateRole:
            v = (Qt.CheckState(value) == Qt.CheckState.Checked) if not isinstance(value, bool) else value
            doc.edit("Exclude core" if v else "Include core", lambda: setattr(k, "excluded", v))
            return True
        if key in EDITABLE and role == Qt.ItemDataRole.EditRole:
            val = str(value).strip()
            if getattr(k, FIELD[key]) == val:
                return False

            def fn():
                setattr(k, FIELD[key], val)
                if key == "core":
                    k.label_custom = True
            doc.edit(f"Edit {COLS[idx.column()][1]}", fn)
            return True
        return False


class ComboDelegate(QStyledItemDelegate):
    def createEditor(self, parent, option, idx):
        key = COLS[idx.column()][0]
        if key == "status":
            cb = QComboBox(parent)
            for s in CORE_STATUSES:
                cb.addItem(STATUS_LABELS[s], s)
            return cb
        if key == "review":
            cb = QComboBox(parent)
            for s in REVIEW_STATES:
                cb.addItem(s, s)
            return cb
        return super().createEditor(parent, option, idx)

    def setEditorData(self, editor, idx):
        if isinstance(editor, QComboBox):
            v = idx.data(Qt.ItemDataRole.EditRole)
            i = editor.findData(v)
            editor.setCurrentIndex(max(0, i))
            return
        super().setEditorData(editor, idx)

    def setModelData(self, editor, model, idx):
        if isinstance(editor, QComboBox):
            model.setData(idx, editor.currentData(), Qt.ItemDataRole.EditRole)
            return
        super().setModelData(editor, model, idx)


def _btn(text, tip, fn, checkable=False) -> QPushButton:
    b = QPushButton(text)
    b.setToolTip(tip)
    b.setCheckable(checkable)
    b.clicked.connect(fn)
    return b


class TMAPanel(QWidget):
    def __init__(self, main, parent=None):
        super().__init__(parent)
        self.main = main
        self.viewer = None
        self._updating = False
        self.review_list: list[str] = []
        self.review_pos = -1
        lay = QVBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        self.tabs = QTabWidget()
        lay.addWidget(self.tabs)
        self._build_grids_tab()
        self._build_cores_tab()
        self._build_review_tab()
        self._build_display_tab()
        self.setEnabled(False)

    # ================================================================== setup
    def _build_grids_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(4, 4, 4, 4)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Slide / grid / row / core", "Status"])
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.itemSelectionChanged.connect(self._tree_selected)
        self.tree.itemDoubleClicked.connect(self._tree_double)
        self.tree.itemChanged.connect(self._tree_item_changed)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        v.addWidget(self.tree, 3)
        gb = QGroupBox("Selected grid")
        f = QFormLayout(gb)
        self.g_name = QLineEdit()
        self.g_name.editingFinished.connect(self._grid_name)
        self.g_color = ColorButton()
        self.g_color.colorChanged = self._grid_color
        self.g_rows = QSpinBox()
        self.g_rows.setRange(1, 200)
        self.g_cols = QSpinBox()
        self.g_cols.setRange(1, 200)
        for s in (self.g_rows, self.g_cols):
            s.setKeyboardTracking(False)
            s.valueChanged.connect(self._grid_rows_cols)
        self.g_diam = QDoubleSpinBox()
        self.g_diam.setRange(0, 1e6)
        self.g_diam.setDecimals(1)
        self.g_diam.setSpecialValueText("auto")
        self.g_diam.setKeyboardTracking(False)
        self.g_diam.valueChanged.connect(self._grid_diam)
        self.g_hsp = QDoubleSpinBox()
        self.g_vsp = QDoubleSpinBox()
        for s in (self.g_hsp, self.g_vsp):
            s.setRange(0.1, 1e7)
            s.setDecimals(1)
            s.setKeyboardTracking(False)
            s.valueChanged.connect(self._grid_spacing)
        self.g_rot = QDoubleSpinBox()
        self.g_rot.setRange(-180, 180)
        self.g_rot.setDecimals(2)
        self.g_rot.setSingleStep(0.1)
        self.g_rot.setSuffix(" °")
        self.g_rot.setKeyboardTracking(False)
        self.g_rot.valueChanged.connect(self._grid_rot)
        self.g_lock = QCheckBox("Locked")
        self.g_lock.toggled.connect(self._grid_lock)
        self.g_vis = QCheckBox("Visible")
        self.g_vis.toggled.connect(self._grid_vis)
        lv = QHBoxLayout()
        lv.addWidget(self.g_lock)
        lv.addWidget(self.g_vis)
        f.addRow("Name", self.g_name)
        f.addRow("Colour", self.g_color)
        rc = QHBoxLayout()
        rc.addWidget(QLabel("Rows"))
        rc.addWidget(self.g_rows)
        rc.addWidget(QLabel("Cols"))
        rc.addWidget(self.g_cols)
        f.addRow(rc)
        f.addRow("Core diameter", self.g_diam)
        f.addRow("Column spacing", self.g_hsp)
        f.addRow("Row spacing", self.g_vsp)
        f.addRow("Grid rotation", self.g_rot)
        f.addRow(lv)
        bl = QGridLayout()
        bl.addWidget(_btn("Naming…", "Core identifier convention", self.main.edit_naming), 0, 0)
        bl.addWidget(_btn("Duplicate", "Duplicate this grid", self.main.duplicate_grid), 0, 1)
        bl.addWidget(_btn("Delete grid", "Delete this grid (asks for confirmation)", self.main.delete_grid), 0, 2)
        bl.addWidget(_btn("Even spacing", "Reset row/column lines to uniform spacing", self._grid_uniform), 1, 0)
        bl.addWidget(_btn("Reset cores", "Return all cores to the grid default position/shape", self._grid_reset_cores), 1, 1)
        bl.addWidget(_btn("Delete line", "Delete the selected row/column line", self.delete_selected_line), 1, 2)
        f.addRow(bl)
        self.grid_box = gb
        v.addWidget(gb, 2)
        self.tabs.addTab(w, "Grids")

    def _build_cores_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(4, 4, 4, 4)
        top = QHBoxLayout()
        self.filter = QComboBox()
        self.filter.currentIndexChanged.connect(self._filter_changed)
        top.addWidget(QLabel("Show"))
        top.addWidget(self.filter, 1)
        top.addWidget(_btn("Import…", "Import identifiers/patient data from CSV or Excel", self.main.import_core_table))
        top.addWidget(_btn("Export…", "Export the core table to CSV or Excel", self.main.export_core_table))
        v.addLayout(top)
        self.model = CoreTableModel(self)
        self.proxy = QSortFilterProxyModel(self)
        self.proxy.setSourceModel(self.model)
        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.setItemDelegate(ComboDelegate(self.table))
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.EditKeyPressed |
                                   QAbstractItemView.EditTrigger.SelectedClicked |
                                   QAbstractItemView.EditTrigger.AnyKeyPressed)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(22)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.selectionModel().selectionChanged.connect(self._table_selected)
        self.table.doubleClicked.connect(self._table_double)
        v.addWidget(self.table, 3)
        self.core_info = QLabel("No core selected")
        self.core_info.setWordWrap(True)
        v.addWidget(self.core_info)
        gb = QGroupBox("Core status")
        g = QGridLayout(gb)
        for i, s in enumerate(CORE_STATUSES):
            g.addWidget(_btn(STATUS_LABELS[s].replace(" tissue", ""), f"Mark selected core(s): {STATUS_LABELS[s]}",
                             lambda _=False, s=s: self.main.set_core_attr("status", s)), 0, i)
        g.addWidget(_btn("Exclude", "Exclude from analysis", lambda: self.main.set_core_attr("excluded", True)), 1, 0)
        g.addWidget(_btn("Include", "Include in analysis", lambda: self.main.set_core_attr("excluded", False)), 1, 1)
        g.addWidget(_btn("Approve", "Mark reviewed and approved", lambda: self.main.set_core_attr("review", "approved")), 1, 2)
        g.addWidget(_btn("Flag", "Flag for review", lambda: self.main.set_core_attr("review", "flagged")), 1, 3)
        g.addWidget(_btn("Unreview", "Reset review state", lambda: self.main.set_core_attr("review", "unreviewed")), 1, 4)
        v.addWidget(gb)
        gb2 = QGroupBox("Core boundary")
        g2 = QGridLayout(gb2)
        self.shape = QComboBox()
        self.shape.addItems(["ellipse", "rect", "polygon"])
        self.shape.activated.connect(lambda _i: self.main.set_core_shape(self.shape.currentText()))
        self.diam = QDoubleSpinBox()
        self.diam.setRange(1, 1e7)
        self.diam.setDecimals(1)
        self.diam.setKeyboardTracking(False)
        self.diam.valueChanged.connect(self._core_diam)
        g2.addWidget(QLabel("Shape"), 0, 0)
        g2.addWidget(self.shape, 0, 1)
        g2.addWidget(QLabel("Diameter"), 0, 2)
        g2.addWidget(self.diam, 0, 3)
        g2.addWidget(_btn("Draw polygon", "Redraw the boundary of the selected core as a polygon", self.main.tool_redraw_boundary), 1, 0)
        g2.addWidget(_btn("Exclude fragment", "Draw a region inside the core to exclude", self.main.tool_exclude_fragment), 1, 1)
        g2.addWidget(_btn("Split", "Split the selected core by drawing a line", self.main.tool_split), 1, 2)
        g2.addWidget(_btn("Merge", "Merge selected cores (convex hull)", self.merge_selected), 1, 3)
        g2.addWidget(_btn("Reset to grid", "Discard corrections and follow the grid cell", self.main.reset_cores), 2, 0)
        g2.addWidget(_btn("Clear exclusions", "Remove excluded fragments", self.main.clear_exclusions), 2, 1)
        g2.addWidget(_btn("Assign to cell…", "Associate with a grid cell", self.main.assign_core_cell), 2, 2)
        g2.addWidget(_btn("Delete", "Delete selected core(s)", self.main.delete_selected), 2, 3)
        v.addWidget(gb2)
        self.tabs.addTab(w, "Cores")

    def _build_review_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        f = QFormLayout()
        self.rv_filter = QComboBox()
        for k, t in (("all", "All cores"), ("unreviewed", "Unreviewed only"), ("flagged", "Flagged only"),
                     ("present", "All except missing")):
            self.rv_filter.addItem(t, k)
        self.rv_filter.currentIndexChanged.connect(self.build_review_list)
        self.rv_mag = QComboBox()
        for k in ("fit", "5", "10", "20", "40"):
            self.rv_mag.addItem("Fit core" if k == "fit" else f"{k}×", k)
        self.rv_auto = QCheckBox("Advance automatically after Approve / Exclude / Flag")
        self.rv_auto.setChecked(True)
        f.addRow("Review", self.rv_filter)
        f.addRow("Magnification", self.rv_mag)
        f.addRow(self.rv_auto)
        v.addLayout(f)
        self.rv_label = QLabel("–")
        self.rv_label.setStyleSheet("font-size: 18px; font-weight: 600;")
        self.rv_state = QLabel("")
        self.rv_progress = QProgressBar()
        v.addWidget(self.rv_label)
        v.addWidget(self.rv_state)
        v.addWidget(self.rv_progress)
        nav = QHBoxLayout()
        nav.addWidget(_btn("◀ Previous (P)", "Previous core", lambda: self.review_step(-1)))
        nav.addWidget(_btn("Next (N) ▶", "Next core", lambda: self.review_step(1)))
        self.rv_jump = QLineEdit()
        self.rv_jump.setPlaceholderText("Jump to core ID…")
        self.rv_jump.returnPressed.connect(self.review_jump)
        nav.addWidget(self.rv_jump)
        v.addLayout(nav)
        act = QHBoxLayout()
        act.addWidget(_btn("Approve (A)", "Approve current core", lambda: self.review_decide("review", "approved")))
        act.addWidget(_btn("Exclude (X)", "Exclude current core", lambda: self.review_decide("excluded", True)))
        act.addWidget(_btn("Flag (F)", "Flag current core", lambda: self.review_decide("review", "flagged")))
        act.addWidget(_btn("Edit boundary (B)", "Redraw boundary", self.main.tool_redraw_boundary))
        v.addLayout(act)
        self.rv_comment = QLineEdit()
        self.rv_comment.setPlaceholderText("Comment for current core (Enter to save)")
        self.rv_comment.returnPressed.connect(self.review_comment)
        v.addWidget(self.rv_comment)
        v.addWidget(QLabel("<small>Shortcuts while this tab is open: N/Space next, P previous, A approve, "
                           "X exclude, F flag, B edit boundary.</small>"))
        v.addStretch(1)
        self.review_tab = w
        self.tabs.addTab(w, "Review")
        self._shortcuts = []
        for key, fn in (("N", lambda: self.review_step(1)), ("Space", lambda: self.review_step(1)),
                        ("P", lambda: self.review_step(-1)), ("A", lambda: self.review_decide("review", "approved")),
                        ("X", lambda: self.review_decide("excluded", True)),
                        ("F", lambda: self.review_decide("review", "flagged")), ("B", self.main.tool_redraw_boundary)):
            sc = QShortcut(QKeySequence(key), self.main)
            sc.setContext(Qt.ShortcutContext.WindowShortcut)
            sc.activated.connect(fn)
            sc.setEnabled(False)
            self._shortcuts.append(sc)
        self.tabs.currentChanged.connect(self._tab_changed)

    def _build_display_tab(self):
        w = QWidget()
        f = QFormLayout(w)
        d = self.main.display
        self.d_mode = QComboBox()
        for k, t in DISPLAY_MODES.items():
            self.d_mode.addItem(t, k)
        self.d_mode.setCurrentIndex(list(DISPLAY_MODES).index(d.mode))
        self.d_gcol = ColorButton(d.grid_color, allow_none=True)
        self.d_gw = QDoubleSpinBox()
        self.d_gw.setRange(0.5, 8)
        self.d_gw.setSingleStep(0.5)
        self.d_gw.setValue(d.grid_width)
        self.d_op = QDoubleSpinBox()
        self.d_op.setRange(0.05, 1)
        self.d_op.setSingleStep(0.05)
        self.d_op.setValue(d.grid_opacity)
        self.d_ccol = ColorButton(d.core_color, allow_none=True)
        self.d_cw = QDoubleSpinBox()
        self.d_cw.setRange(0.5, 8)
        self.d_cw.setSingleStep(0.5)
        self.d_cw.setValue(d.core_width)
        self.d_ls = QSpinBox()
        self.d_ls.setRange(6, 40)
        self.d_ls.setValue(d.label_size)
        self.d_labels = QCheckBox("Core identifiers")
        self.d_labels.setChecked(d.show_labels)
        self.d_cells = QCheckBox("Grid cells / lines")
        self.d_cells.setChecked(d.show_cells)
        self.d_cores = QCheckBox("Core regions")
        self.d_cores.setChecked(d.show_cores)
        self.d_missing = QCheckBox("Missing-core indicators")
        self.d_missing.setChecked(d.show_missing)
        f.addRow("Display", self.d_mode)
        f.addRow("Grid-line colour", self.d_gcol)
        f.addRow("Grid-line thickness", self.d_gw)
        f.addRow("Grid opacity", self.d_op)
        f.addRow("Core boundary colour", self.d_ccol)
        f.addRow("Core boundary thickness", self.d_cw)
        f.addRow("Label size", self.d_ls)
        for c in (self.d_labels, self.d_cells, self.d_cores, self.d_missing):
            f.addRow(c)
            c.toggled.connect(self._display_changed)
        reset = QPushButton("Reset colours to grid colours")
        reset.clicked.connect(lambda: (self.d_gcol.set_color(""), self.d_ccol.set_color(""), self._display_changed()))
        f.addRow(reset)
        self.d_mode.currentIndexChanged.connect(self._display_changed)
        for s in (self.d_gw, self.d_op, self.d_cw, self.d_ls):
            s.valueChanged.connect(self._display_changed)
        self.d_gcol.colorChanged = self._display_changed
        self.d_ccol.colorChanged = self._display_changed
        self.tabs.addTab(w, "Display")

    # ================================================================== binding
    @property
    def doc(self):
        return self.viewer.doc if self.viewer else None

    def set_viewer(self, viewer):
        if self.viewer is not None:
            try:
                self.viewer.selection_changed.disconnect(self.sync_selection)
                self.viewer.doc.tma_changed.disconnect(self.refresh)
            except (RuntimeError, TypeError):
                pass
        self.viewer = viewer
        self.setEnabled(viewer is not None)
        if viewer is not None:
            viewer.selection_changed.connect(self.sync_selection)
            viewer.doc.tma_changed.connect(self.refresh)
        self.model.set_doc(viewer.doc if viewer else None)
        self.refresh()

    def refresh(self):
        self._updating = True
        try:
            cur = self.filter.currentData()
            self.filter.blockSignals(True)
            self.filter.clear()
            self.filter.addItem("All cores", "all")
            if self.doc:
                for g in self.doc.tma.grids:
                    self.filter.addItem(f"Grid {g.name}", g.uid)
            self.filter.addItem("Independent cores", "loose")
            self.filter.addItem("Flagged", "flagged")
            self.filter.addItem("Not suitable / pending", "unsuitable")
            i = self.filter.findData(cur)
            self.filter.setCurrentIndex(max(0, i))
            self.model.filter = self.filter.currentData() or "all"
            self.filter.blockSignals(False)
            self.model.refresh()
            self._rebuild_tree()
            self._update_grid_form()
            self._update_review_label()
        finally:
            self._updating = False
        self.sync_selection()

    def _rebuild_tree(self):
        t = self.tree
        t.blockSignals(True)
        t.clear()
        if self.doc is None:
            t.blockSignals(False)
            return
        root = QTreeWidgetItem([self.doc.name, f"{len(self.doc.tma.all_cores())} cores"])
        root.setData(0, Qt.ItemDataRole.UserRole, ("slide",))
        t.addTopLevelItem(root)
        for g in self.doc.tma.grids:
            gi = QTreeWidgetItem([g.name, f"{g.rows}×{g.cols}" + (" 🔒" if g.locked else "")])
            gi.setData(0, Qt.ItemDataRole.UserRole, ("grid", g.uid))
            gi.setFlags(gi.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            gi.setCheckState(0, Qt.CheckState.Checked if g.visible else Qt.CheckState.Unchecked)
            gi.setForeground(0, QBrush(QColor(g.color)))
            root.addChild(gi)
            rows = {}
            for k in g.cores:
                if k.row not in rows:
                    lab = g.naming.row_label(k.row, g.rows) if k.row is not None else "?"
                    ri = QTreeWidgetItem([f"Row {lab}", ""])
                    ri.setData(0, Qt.ItemDataRole.UserRole, ("row", g.uid, k.row))
                    gi.addChild(ri)
                    rows[k.row] = ri
                ci = QTreeWidgetItem([k.label, k.analysis_status()])
                ci.setData(0, Qt.ItemDataRole.UserRole, ("core", k.uid))
                if k.status != "ok" or k.excluded:
                    ci.setForeground(1, QBrush(QColor("#ff9500")))
                rows[k.row].addChild(ci)
        if self.doc.tma.loose_cores:
            li = QTreeWidgetItem(["Independent cores", str(len(self.doc.tma.loose_cores))])
            li.setData(0, Qt.ItemDataRole.UserRole, ("loose",))
            root.addChild(li)
            for k in self.doc.tma.loose_cores:
                ci = QTreeWidgetItem([k.label, k.analysis_status()])
                ci.setData(0, Qt.ItemDataRole.UserRole, ("core", k.uid))
                li.addChild(ci)
        root.setExpanded(True)
        for i in range(root.childCount()):
            root.child(i).setExpanded(root.child(i).data(0, Qt.ItemDataRole.UserRole)[0] == "grid"
                                      and root.child(i).childCount() <= 30)
        t.blockSignals(False)

    def _update_grid_form(self):
        g = self.viewer.selected_grid_object() if self.viewer else None
        self.grid_box.setEnabled(g is not None)
        if g is None:
            self.grid_box.setTitle("Selected grid (none)")
            return
        self.grid_box.setTitle(f"Selected grid – {g.name}")
        cal = self.doc.calibration
        unit = " µm" if cal.valid else " px"
        f = cal.mpp if cal.valid else 1.0
        widgets = (self.g_name, self.g_rows, self.g_cols, self.g_diam, self.g_hsp, self.g_vsp, self.g_rot,
                   self.g_lock, self.g_vis)
        for w in widgets:
            w.blockSignals(True)
        self.g_name.setText(g.name)
        self.g_color.set_color(g.color)
        self.g_rows.setValue(g.rows)
        self.g_cols.setValue(g.cols)
        self.g_diam.setSuffix(unit)
        self.g_diam.setValue((g.core_diameter or 0) * f)
        pw, ph = g.pitch()
        self.g_hsp.setSuffix(unit)
        self.g_vsp.setSuffix(unit)
        self.g_hsp.setValue(pw * f)
        self.g_vsp.setValue(ph * f)
        self.g_rot.setValue(g.angle)
        self.g_lock.setChecked(g.locked)
        self.g_vis.setChecked(g.visible)
        for w in widgets:
            w.blockSignals(False)
        for w in (self.g_name, self.g_rows, self.g_cols, self.g_diam, self.g_hsp, self.g_vsp, self.g_rot):
            w.setEnabled(not g.locked)

    def _px(self, value) -> float:
        cal = self.doc.calibration
        return value / cal.mpp if cal.valid else value

    # ================================================================== selection sync
    def sync_selection(self):
        if self.viewer is None:
            return
        self._updating = True
        try:
            sel = self.viewer.sel_cores
            sm = self.table.selectionModel()
            sm.blockSignals(True)
            sm.clearSelection()
            first = None
            for r in range(self.proxy.rowCount()):
                idx = self.proxy.index(r, 0)
                if idx.data(Qt.ItemDataRole.UserRole) in sel:
                    sm.select(idx, sm.SelectionFlag.Select | sm.SelectionFlag.Rows)
                    first = first or idx
            sm.blockSignals(False)
            self.table.viewport().update()
            if first is not None:
                self.table.scrollTo(first)
            self.tree.blockSignals(True)
            self.tree.clearSelection()
            it = self._find_tree_items(sel, self.viewer.sel_grid)
            for i in it:
                i.setSelected(True)
            if it:
                self.tree.scrollToItem(it[0])
            self.tree.blockSignals(False)
            self._update_grid_form()
            self._update_core_info()
        finally:
            self._updating = False

    def _find_tree_items(self, cores, grid):
        out = []

        def walk(item):
            d = item.data(0, Qt.ItemDataRole.UserRole)
            if d and ((d[0] == "core" and d[1] in cores) or (not cores and d[0] == "grid" and d[1] == grid)):
                out.append(item)
            for i in range(item.childCount()):
                walk(item.child(i))
        for i in range(self.tree.topLevelItemCount()):
            walk(self.tree.topLevelItem(i))
        return out

    def _update_core_info(self):
        ks = self.viewer.selected_core_objects() if self.viewer else []
        if not ks:
            self.core_info.setText("No core selected")
            return
        if len(ks) > 1:
            self.core_info.setText(f"{len(ks)} cores selected")
            return
        k = ks[0]
        w, h = k.size_px()
        d = self.doc
        g = d.tma.grid_of(k)
        cell = ""
        if g and k.row is not None:
            cell = f"Expected cell: {g.name} {g.naming.row_label(k.row, g.rows)}{g.naming.col_label(k.col, g.cols)}. "
        self.core_info.setText(
            f"<b>{k.label}</b> – {cell}Boundary: {k.shape}{' (user-corrected)' if k.modified else ' (follows grid)'}, "
            f"{d.length_text(w)} × {d.length_text(h)}, boundary area {d.area_text(k.boundary_area_px())}"
            f"{', ' + str(len(k.exclusions)) + ' excluded fragment(s)' if k.exclusions else ''}. "
            f"Analysis: {k.analysis_status()}.")
        self.shape.blockSignals(True)
        self.shape.setCurrentText(k.shape)
        self.shape.blockSignals(False)
        self.diam.blockSignals(True)
        cal = d.calibration
        self.diam.setSuffix(" µm" if cal.valid else " px")
        self.diam.setValue(2 * max(k.rx, k.ry) * (cal.mpp if cal.valid else 1) if k.shape != "polygon" else 0)
        self.diam.setEnabled(k.shape != "polygon")
        self.diam.blockSignals(False)

    def _tree_selected(self):
        if self._updating or self.viewer is None:
            return
        items = self.tree.selectedItems()
        cores, grid = [], None
        for it in items:
            d = it.data(0, Qt.ItemDataRole.UserRole)
            if not d:
                continue
            if d[0] == "grid":
                grid = d[1]
            elif d[0] == "row":
                grid = d[1]
                g = self.doc.tma.grid(d[1])
                cores += [k.uid for k in g.cores if k.row == d[2]]
            elif d[0] == "core":
                cores.append(d[1])
                k = self.doc.tma.core(d[1])
                grid = (k.grid_id if k else None) or grid
        self.viewer.set_selection(grid, cores)

    def _tree_double(self, item, col):
        d = item.data(0, Qt.ItemDataRole.UserRole)
        if not d or self.viewer is None:
            return
        if d[0] == "core":
            self.main.zoom_to_core(d[1])
        elif d[0] == "grid":
            g = self.doc.tma.grid(d[1])
            C = g.frame_polygon()
            self.viewer.zoom_to_box(C[:, 0].min(), C[:, 1].min(), C[:, 0].max(), C[:, 1].max(), 1.1)

    def _tree_item_changed(self, item, col):
        d = item.data(0, Qt.ItemDataRole.UserRole)
        if self._updating or not d or d[0] != "grid":
            return
        g = self.doc.tma.grid(d[1])
        vis = item.checkState(0) == Qt.CheckState.Checked
        if g and g.visible != vis:
            self.doc.edit("Show grid" if vis else "Hide grid", lambda: setattr(g, "visible", vis))

    def _table_selected(self, *_):
        if self._updating or self.viewer is None:
            return
        uids = {self.proxy.index(i.row(), 0).data(Qt.ItemDataRole.UserRole)
                for i in self.table.selectionModel().selectedRows()}
        grid = None
        for u in uids:
            k = self.doc.tma.core(u)
            if k and k.grid_id:
                grid = k.grid_id
        self.viewer.set_selection(grid, uids)

    def _table_double(self, idx):
        self.main.zoom_to_core(self.proxy.index(idx.row(), 0).data(Qt.ItemDataRole.UserRole))

    def _filter_changed(self, *_):
        if self._updating:
            return
        self.model.filter = self.filter.currentData() or "all"
        self.model.refresh()
        self.sync_selection()

    # ================================================================== grid edits
    def _g(self):
        g = self.viewer.selected_grid_object() if self.viewer else None
        return g if (g is not None and not self._updating) else None

    def _grid_name(self):
        g = self._g()
        name = self.g_name.text().strip()
        if g and name and name != g.name:
            def fn():
                g.name = name
                g.relabel(self.doc.name)
            self.doc.edit("Rename grid", fn)

    def _grid_color(self):
        g = self._g()
        if g:
            c = self.g_color.color
            self.doc.edit("Grid colour", lambda: setattr(g, "color", c))

    def _grid_rows_cols(self, *_):
        g = self._g()
        if g and not g.locked and (g.rows, g.cols) != (self.g_rows.value(), self.g_cols.value()):
            r, c = self.g_rows.value(), self.g_cols.value()
            self.doc.edit("Change rows/columns", lambda: g.set_rows_cols(r, c, self.doc.name))

    def _grid_diam(self, *_):
        g = self._g()
        if g and not g.locked:
            v = self.g_diam.value()
            px = self._px(v) if v > 0 else None

            def fn():
                g.core_diameter = px
                g.update_auto_cores()
            self.doc.edit("Core diameter", fn)

    def _grid_spacing(self, *_):
        g = self._g()
        if g and not g.locked:
            hs, vs = self._px(self.g_hsp.value()), self._px(self.g_vsp.value())
            self.doc.edit("Grid spacing", lambda: g.set_spacing(hs, vs))

    def _grid_rot(self, *_):
        g = self._g()
        if g and not g.locked:
            delta = self.g_rot.value() - g.angle
            self.doc.edit("Rotate grid", lambda: g.rotate(delta))

    def _grid_lock(self, on):
        g = self._g()
        if g:
            self.doc.edit("Lock grid" if on else "Unlock grid", lambda: setattr(g, "locked", on))

    def _grid_vis(self, on):
        g = self._g()
        if g:
            self.doc.edit("Show grid" if on else "Hide grid", lambda: setattr(g, "visible", on))

    def _grid_uniform(self):
        g = self._g()
        if g and not g.locked:
            self.doc.edit("Even grid spacing", lambda: g.non_affine_edit(lambda gg: gg.reset_lines_uniform()))

    def _grid_reset_cores(self):
        g = self._g()
        if g and not g.locked:
            def fn():
                for k in g.cores:
                    k.modified = False
                    k.exclusions = []
                g.update_auto_cores()
            self.doc.edit("Reset cores to grid", fn)

    def delete_selected_line(self):
        v = self.viewer
        if v is None or v.sel_line is None:
            self.main.statusBar().showMessage("Select a row or column line first (click it in the viewer).", 4000)
            return
        kind, uid, idx = v.sel_line
        g = self.doc.tma.grid(uid)
        if g is None or g.locked:
            return
        ok = []
        self.doc.edit("Delete grid line", lambda: ok.append(
            g.delete_col_line(idx, self.doc.name) if kind == "col" else g.delete_row_line(idx, self.doc.name)))
        v.set_selection(uid, [])

    def _core_diam(self, *_):
        if self._updating or self.viewer is None:
            return
        r = self._px(self.diam.value()) / 2
        ks = [k for k in self.viewer.selected_core_objects() if k.shape != "polygon"]
        if ks:
            def fn():
                for k in ks:
                    k.rx = k.ry = r
                    k.modified = True
            self.doc.edit("Core diameter", fn)

    def merge_selected(self):
        ks = self.viewer.selected_core_objects() if self.viewer else []
        if len(ks) < 2:
            QMessageBox.information(self, "Merge cores", "Select two or more core regions (Shift/Ctrl-click).")
            return
        hull = merge_cores(ks)
        keep = ks[0]
        tma = self.doc.tma

        def fn():
            keep.shape = "polygon"
            keep.points = hull.tolist()
            keep.modified = True
            for k in ks[1:]:
                keep.exclusions += k.exclusions
                tma.remove_core(k)
        self.doc.edit("Merge cores", fn)
        self.viewer.set_selection(keep.grid_id, [keep.uid])

    # ================================================================== review
    def _tab_changed(self, i):
        on = self.tabs.widget(i) is self.review_tab
        for sc in self._shortcuts:
            sc.setEnabled(on)
        if on:
            self.build_review_list()

    def build_review_list(self, *_):
        if self.doc is None:
            return
        f = self.rv_filter.currentData()
        cores = self.doc.tma.all_cores()
        if f == "unreviewed":
            cores = [k for k in cores if k.review == "unreviewed"]
        elif f == "flagged":
            cores = [k for k in cores if k.review == "flagged"]
        elif f == "present":
            cores = [k for k in cores if k.status != "missing"]
        cur = self.review_list[self.review_pos] if 0 <= self.review_pos < len(self.review_list) else None
        self.review_list = [k.uid for k in cores]
        self.review_pos = self.review_list.index(cur) if cur in self.review_list else -1
        self._update_review_label()

    def _update_review_label(self):
        if self.doc is None:
            return
        allc = self.doc.tma.all_cores()
        done = sum(1 for k in allc if k.review != "unreviewed" or k.excluded)
        self.rv_progress.setMaximum(max(1, len(allc)))
        self.rv_progress.setValue(done)
        self.rv_progress.setFormat(f"{done} / {len(allc)} cores reviewed")
        k = self.doc.tma.core(self.review_list[self.review_pos]) if 0 <= self.review_pos < len(self.review_list) else None
        if k is None:
            self.rv_label.setText("Press Next (N) to start")
            self.rv_state.setText(f"{len(self.review_list)} cores in this review list")
            return
        g = self.doc.tma.grid_of(k)
        self.rv_label.setText(f"{k.label}  ({self.review_pos + 1} / {len(self.review_list)})")
        self.rv_state.setText(f"{g.name if g else 'independent'} · status {STATUS_LABELS.get(k.status)} · "
                              f"review {k.review}{' · EXCLUDED' if k.excluded else ''} · {k.analysis_status()}"
                              + (f" · patient {k.patient_id}" if k.patient_id else ""))
        if not self.rv_comment.hasFocus():
            self.rv_comment.setText(k.comment)

    def review_step(self, d: int):
        if not self.review_list:
            self.build_review_list()
        if not self.review_list:
            return
        self.review_pos = max(0, min(len(self.review_list) - 1, self.review_pos + d))
        self._goto_review()

    def _goto_review(self):
        uid = self.review_list[self.review_pos]
        k = self.doc.tma.core(uid)
        if k is None:
            return
        mag = self.rv_mag.currentData()
        self.viewer.set_selection(k.grid_id, [uid])
        if mag == "fit":
            self.main.zoom_to_core(uid)
        else:
            cx, cy = k.centroid()
            self.viewer.center_on(cx, cy)
            self.viewer.set_magnification(float(mag))
        self._update_review_label()

    def review_jump(self):
        t = self.rv_jump.text().strip().lower()
        for i, uid in enumerate(self.review_list):
            k = self.doc.tma.core(uid)
            if k and k.label.lower() == t:
                self.review_pos = i
                self._goto_review()
                return
        self.main.statusBar().showMessage(f"Core '{self.rv_jump.text()}' is not in the review list.", 4000)

    def review_decide(self, attr, value):
        if not (0 <= self.review_pos < len(self.review_list)):
            return
        k = self.doc.tma.core(self.review_list[self.review_pos])
        if k is None:
            return
        self.doc.edit(f"Review {k.label}", lambda: setattr(k, attr, value))
        if self.rv_auto.isChecked() and self.review_pos < len(self.review_list) - 1:
            self.review_step(1)
        else:
            self._update_review_label()

    def review_comment(self):
        if not (0 <= self.review_pos < len(self.review_list)):
            return
        k = self.doc.tma.core(self.review_list[self.review_pos])
        text = self.rv_comment.text()
        if k is not None and k.comment != text:
            self.doc.edit("Comment", lambda: setattr(k, "comment", text))
        self.rv_comment.clearFocus()

    # ================================================================== display
    def _display_changed(self, *_):
        d = self.main.display
        d.mode = self.d_mode.currentData()
        d.grid_color = self.d_gcol.color
        d.grid_width = self.d_gw.value()
        d.grid_opacity = self.d_op.value()
        d.core_color = self.d_ccol.color
        d.core_width = self.d_cw.value()
        d.label_size = self.d_ls.value()
        d.show_labels = self.d_labels.isChecked()
        d.show_cells = self.d_cells.isChecked()
        d.show_cores = self.d_cores.isChecked()
        d.show_missing = self.d_missing.isChecked()
        self.main.update_all_viewers()

    def load_display(self):
        d = self.main.display
        for w in (self.d_mode, self.d_gw, self.d_op, self.d_cw, self.d_ls, self.d_labels, self.d_cells,
                  self.d_cores, self.d_missing):
            w.blockSignals(True)
        self.d_mode.setCurrentIndex(list(DISPLAY_MODES).index(d.mode) if d.mode in DISPLAY_MODES else 0)
        self.d_gcol.set_color(d.grid_color)
        self.d_ccol.set_color(d.core_color)
        self.d_gw.setValue(d.grid_width)
        self.d_op.setValue(d.grid_opacity)
        self.d_cw.setValue(d.core_width)
        self.d_ls.setValue(d.label_size)
        self.d_labels.setChecked(d.show_labels)
        self.d_cells.setChecked(d.show_cells)
        self.d_cores.setChecked(d.show_cores)
        self.d_missing.setChecked(d.show_missing)
        for w in (self.d_mode, self.d_gw, self.d_op, self.d_cw, self.d_ls, self.d_labels, self.d_cells,
                  self.d_cores, self.d_missing):
            w.blockSignals(False)
