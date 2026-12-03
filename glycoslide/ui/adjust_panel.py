"""Image Adjustments panel: non-destructive display adjustments, presets and comparison."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDoubleSpinBox, QGridLayout, QGroupBox,
                               QHBoxLayout, QLabel, QPushButton, QRadioButton, QSlider, QToolButton, QVBoxLayout,
                               QWidget)

from ..render.adjust import PRESETS, RANGES, Adjustments, preset

GROUPS = (("Tone", ("brightness", "contrast", "gamma", "exposure")),
          ("Colour", ("saturation", "red", "green", "blue")))


class AdjustPanel(QWidget):
    changed = Signal()

    def __init__(self, main, parent=None):
        super().__init__(parent)
        self.main = main
        self.viewer = None
        self._loading = False
        self.rows: dict[str, tuple[QSlider, QDoubleSpinBox]] = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)

        top = QHBoxLayout()
        self.enable = QCheckBox("Adjustments on")
        self.enable.setChecked(True)
        self.enable.setToolTip("Temporarily bypass all adjustments without losing the settings")
        self.enable.toggled.connect(self._edited)
        top.addWidget(self.enable)
        top.addStretch(1)
        self.preset = QComboBox()
        self.preset.addItem("Presets…", None)
        for name in PRESETS:
            self.preset.addItem(name, name)
        self.preset.setToolTip("'Weak stain' darkens the near-white range and raises contrast and saturation so "
                               "faint chromogen stands out. Display only.")
        self.preset.activated.connect(self._apply_preset)
        top.addWidget(self.preset)
        lay.addLayout(top)

        for title, names in GROUPS:
            gb = QGroupBox(title)
            g = QGridLayout(gb)
            g.setColumnStretch(1, 1)
            for i, name in enumerate(names):
                lo, hi, neutral, step, label = RANGES[name]
                sl = QSlider(Qt.Orientation.Horizontal)
                sl.setRange(int(round(lo / step)), int(round(hi / step)))
                sp = QDoubleSpinBox()
                sp.setRange(lo, hi)
                sp.setSingleStep(step)
                sp.setDecimals(2)
                sp.setFixedWidth(72)
                rb = QToolButton()
                rb.setText("↺")
                rb.setToolTip(f"Reset {label.lower()}")
                sl.valueChanged.connect(lambda v, n=name: self._slider(n, v))
                sp.valueChanged.connect(lambda v, n=name: self._spin(n, v))
                rb.clicked.connect(lambda _=False, n=name: self._reset_one(n))
                g.addWidget(QLabel(label), i, 0)
                g.addWidget(sl, i, 1)
                g.addWidget(sp, i, 2)
                g.addWidget(rb, i, 3)
                self.rows[name] = (sl, sp)
            lay.addWidget(gb)

        cmp = QGroupBox("Compare original and adjusted")
        cv = QVBoxLayout(cmp)
        self.cmp_group = QButtonGroup(self)
        rowc = QHBoxLayout()
        for key, text, tip in (("off", "Adjusted", "Show the adjusted image"),
                               ("split", "Split view", "Original left, adjusted right; drag the divider (F8)"),
                               ("original", "Original", "Show the original pixels (F9)")):
            rb = QRadioButton(text)
            rb.setToolTip(tip)
            rb.setProperty("mode", key)
            self.cmp_group.addButton(rb)
            rowc.addWidget(rb)
            if key == "off":
                rb.setChecked(True)
        self.cmp_group.buttonToggled.connect(self._compare_toggled)
        cv.addLayout(rowc)
        lay.addWidget(cmp)

        br = QHBoxLayout()
        b1 = QPushButton("Reset all")
        b1.clicked.connect(self.reset_all)
        b2 = QPushButton("Apply to all open slides")
        b2.clicked.connect(self._apply_all)
        br.addWidget(b1)
        br.addWidget(b2)
        lay.addLayout(br)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        lay.addWidget(self.summary)
        note = QLabel("<small>Adjustments change only the display. The slide file, the tile data, coordinates "
                      "and calibration are never modified. Exports use the original colours unless you choose "
                      "<i>adjusted colours</i>, and the settings are then recorded in the export metadata. "
                      "Adjusted images are for visual inspection, not for quantification.</small>")
        note.setWordWrap(True)
        lay.addWidget(note)
        lay.addStretch(1)
        self.setEnabled(False)

    # ------------------------------------------------------------------ binding
    @property
    def adj(self) -> Adjustments | None:
        return self.viewer.doc.adjustments if self.viewer else None

    def set_viewer(self, viewer) -> None:
        if self.viewer is not None:
            try:
                self.viewer.compare_changed.disconnect(self.load)
            except (RuntimeError, TypeError):
                pass
        self.viewer = viewer
        self.setEnabled(viewer is not None)
        if viewer is not None:
            viewer.compare_changed.connect(self.load)
        self.load()

    def load(self) -> None:
        a = self.adj
        if a is None:
            return
        self._loading = True
        try:
            for name, (sl, sp) in self.rows.items():
                v = getattr(a, name)
                sp.setValue(v)
                sl.setValue(int(round(v / RANGES[name][3])))
            self.enable.setChecked(a.enabled)
            for b in self.cmp_group.buttons():
                if b.property("mode") == self.viewer.compare_mode:
                    b.setChecked(True)
        finally:
            self._loading = False
        self._update_summary()

    # ------------------------------------------------------------------ edits
    def _slider(self, name, v):
        if self._loading:
            return
        val = v * RANGES[name][3]
        self._loading = True
        self.rows[name][1].setValue(val)
        self._loading = False
        self._set(name, val)

    def _spin(self, name, v):
        if self._loading:
            return
        self._loading = True
        self.rows[name][0].setValue(int(round(v / RANGES[name][3])))
        self._loading = False
        self._set(name, v)

    def _set(self, name, v):
        if self.adj is None:
            return
        setattr(self.adj, name, float(v))
        self._edited()

    def _edited(self, *_):
        if self._loading or self.adj is None:
            return
        self.adj.enabled = self.enable.isChecked()
        self.viewer.doc.dirty = True
        self.viewer.viewport().update()
        self._update_summary()
        self.changed.emit()

    def _reset_one(self, name):
        if self.adj is not None:
            setattr(self.adj, name, RANGES[name][2])
            self.load()
            self._edited()

    def reset_all(self):
        if self.adj is not None:
            self.adj.reset()
            self.load()
            self._edited()

    def apply_preset(self, name: str):
        if self.viewer is None:
            return
        self.viewer.doc.adjustments = preset(name)
        self.load()
        self._edited()

    def _apply_preset(self, i):
        name = self.preset.itemData(i)
        self.preset.setCurrentIndex(0)
        if name:
            self.apply_preset(name)

    def _apply_all(self):
        if self.adj is None:
            return
        for v in self.main.viewers():
            v.doc.adjustments = self.adj.copy()
            v.doc.dirty = True
            v.viewport().update()
        self.changed.emit()

    def _compare_toggled(self, button, checked):
        if self._loading or not checked or self.viewer is None:
            return
        self.viewer.set_compare_mode(button.property("mode"))

    def _update_summary(self):
        a = self.adj
        if a is None:
            return
        self.summary.setText(f"<b>Current:</b> {a.describe()}" + ("" if a.enabled or a.is_neutral()
                                                                     else " <i>(bypassed)</i>"))
