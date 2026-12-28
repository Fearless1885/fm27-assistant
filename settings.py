"""The user's choices, kept beside their data, and the window for changing them."""
import copy
import json

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QValidator
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QPushButton, QSlider, QSpinBox,
                               QVBoxLayout)

import formation
from ui import THEMES

DEFAULTS = {"theme": "dark", "text": 1.0, "opacity": 1.0, "budget": None, "wage_room": None, "min_age": 17, "max_age": 36, "loans": True, "on_top": True,
            "clock": True, "live": True, "place": None, "strip": False, "strip_place": None,
            "columns": {}, "columns_locked": False, "formation": None}
SIZES = {"Small": .9, "Normal": 1.0, "Large": 1.12, "Extra large": 1.25}


def _valid(k, v):
    number = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
    if k == "theme":
        return isinstance(v, str) and v in THEMES
    if k == "columns":
        return isinstance(v, dict) and all(isinstance(w, list) and len(w) == int(n) and all(type(x) is int and 0 <= x <= 2000 for x in w)
                                           for n, w in v.items() if n.isdigit()) and all(n.isdigit() for n in v)
    if k in ("loans", "on_top", "clock", "live", "columns_locked", "strip"):
        return isinstance(v, bool)
    if k == "formation":
        return v is None or (isinstance(v, dict) and set(v) - {"guard"} == {"career", "shape"} and isinstance(v["career"], str) and formation.valid(v["shape"])
                             and ("guard" not in v or formation.guards(v["shape"], v["guard"])))
    if k in ("place", "strip_place"):
        return v is None or isinstance(v, list) and len(v) == (4 if k == "place" else 3) and all(type(x) is int for x in v)
    return number(v) or v is None and k in ("budget", "wage_room")


def load(folder):
    """Saved choices over the defaults. Anything missing or the wrong kind falls back to its default."""
    try:
        got = json.loads((folder / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        got = {}
    out = copy.deepcopy(DEFAULTS)
    for k, v in got.items() if isinstance(got, dict) else ():
        if k in DEFAULTS and _valid(k, v):
            out[k] = int(v) if k in ("budget", "wage_room", "min_age", "max_age") and v is not None else v
    out["text"], out["opacity"] = min(max(out["text"], .8), 1.4), min(max(out["opacity"], .5), 1)
    return out


def save(folder, values):
    (folder / "settings.json").write_text(json.dumps(values, indent=1), encoding="utf-8")


class Money(QSpinBox):
    """An amount in pounds. Left empty, it uses the save's own figure."""

    def validate(self, text, pos):
        if not text.strip("£ "):
            return QValidator.Acceptable, text, pos
        return super().validate(text, pos)

    def valueFromText(self, text):
        return super().valueFromText(text) if text.strip("£ ") else -1


class Window(QDialog):
    saved, update_reader, update_app, preview = Signal(dict), Signal(), Signal(), Signal(str)

    def __init__(self, parent, values, version, reader_version):
        super().__init__(parent, Qt.Dialog | Qt.WindowStaysOnTopHint)
        self.setWindowTitle("FM27 Assistant settings")
        self.setObjectName("settings")
        form = QFormLayout()
        form.setHorizontalSpacing(18)
        form.setVerticalSpacing(10)
        self.theme = QComboBox()
        self.theme.addItems([t.capitalize() for t in THEMES])
        self.theme.setCurrentText(values["theme"].capitalize())
        self.theme.currentTextChanged.connect(lambda t: self.preview.emit(t.lower()))
        self.text = QComboBox()
        self.text.addItems(SIZES)
        self.text.setCurrentText(min(SIZES, key=lambda s: abs(SIZES[s] - values["text"])))
        self.opacity = QSlider(Qt.Horizontal, minimum=50, maximum=100, value=round(values["opacity"] * 100))
        self.budget = self._money(values["budget"], 100_000_000, 1000)
        self.wage_room = self._money(values["wage_room"], 1_000_000, 100)
        ages = QHBoxLayout()
        ages.setSpacing(10)
        self.min_age, self.max_age = QSpinBox(minimum=17, maximum=36, value=values["min_age"]), QSpinBox(minimum=17, maximum=36, value=values["max_age"])
        for w in (self.min_age, QLabel("to"), self.max_age):
            ages.addWidget(w)
        ages.addStretch()
        self.loans = QCheckBox("Suggest loans", checked=values["loans"])
        self.on_top = QCheckBox("Keep on top of other windows", checked=values["on_top"])
        self.clock = QCheckBox("Follow FM27's date between saves", checked=values["clock"])
        self.clock.setToolTip("Reads only the clock in FM27's top bar, so the next opponent moves on as soon as a match has passed")
        self.live = QCheckBox("Suggest changes during matches", checked=values["live"])
        self.live.setToolTip("Reads the clock, score and squad strip on FM27's match screen every few seconds while you play")
        for label, w in (("Colours", self.theme), ("Text size", self.text), ("Opacity", self.opacity), ("Window", self.on_top), ("", self.clock), ("", self.live), ("Transfer budget", self.budget),
                         ("Spare wages a week", self.wage_room), ("Ages to sign", ages), ("", self.loans)):
            form.addRow(label, w)
        self.app = QLabel(f"Assistant {version}")
        self.app_btn = QPushButton("Check for an update", clicked=self.update_app, autoDefault=False)
        self.app_btn.setToolTip("Looks for a newer version on GitHub, checks that it starts, and keeps a copy of this one")
        self.reader = QLabel(f"Save reader {reader_version or 'not installed'}")
        self.check = QPushButton("Check for an update", clicked=self.update_reader, autoDefault=False)
        self.check.setToolTip("Downloads the newest save reader (fmsave) from PyPI, tests it on your save, and goes back if it doesn't work")
        lines = []
        for label, button in ((self.app, self.app_btn), (self.reader, self.check)):
            label.setWordWrap(True)
            lines.append(QHBoxLayout())
            lines[-1].addWidget(label, 1)
            lines[-1].addWidget(button)
        done = QHBoxLayout()
        done.addStretch()
        done.addWidget(QPushButton("Cancel", clicked=self.reject, autoDefault=False))
        done.addWidget(QPushButton("Save", objectName="main", clicked=self.accept, default=True))
        box = QVBoxLayout(self)
        box.setContentsMargins(18, 16, 18, 14)
        box.setSpacing(14)
        for part in (form, *lines, done):
            box.addLayout(part)

    def _money(self, value, top, step):
        box = Money(minimum=-1, maximum=top, singleStep=step, value=-1 if value is None else int(value), prefix="£", groupSeparatorShown=True)
        box.setSpecialValueText("From your save")
        box.setToolTip("Type an amount, or clear it to use the figure in your save")
        return box

    def values(self):
        money = lambda b: None if b.value() < 0 else b.value()
        low, high = sorted((self.min_age.value(), self.max_age.value()))
        return {"theme": self.theme.currentText().lower(), "text": SIZES[self.text.currentText()], "opacity": self.opacity.value() / 100, "budget": money(self.budget),
                "wage_room": money(self.wage_room), "min_age": low, "max_age": high, "loans": self.loans.isChecked(),
                "on_top": self.on_top.isChecked(), "clock": self.clock.isChecked(), "live": self.live.isChecked()}

    def accept(self):
        self.saved.emit(self.values())
        super().accept()
