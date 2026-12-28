"""The compact strip: the next match and what to do about it, in one slim bar."""
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSizeGrip, QSizePolicy, QWidget

import ui

SHOWN, ROOM = 3, 190  # things to do at most, and the width each needs to be worth showing
WIDTH = 1240
LINGER = 8000  # how long a message stays, in ms


class Line(QPushButton):
    """A button whose text is shortened to fit."""

    def __init__(self, **k):
        super().__init__(**k)
        self.full = ""
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setCursor(Qt.PointingHandCursor)

    def say(self, text, tip, colour):
        self.full = text
        self.setToolTip(tip)
        self.setStyleSheet(f"border-left: 3px solid {colour};")
        self.fit()

    def fit(self):
        self.setText(self.fontMetrics().elidedText(self.full, Qt.ElideRight, max(self.width() - 26, 20)).replace("&", "&&"))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.fit()


class Strip(QWidget):
    opened, done = Signal(str), Signal(str)  # a page to open, and the key of something finished
    grow, away = Signal(), Signal()

    def __init__(self):
        super().__init__(objectName="strip")
        self.setAttribute(Qt.WA_StyledBackground)
        self.setToolTip("Drag to move. Double-click for the full assistant")
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 6, 4, 6)
        row.setSpacing(4)
        self.match, self.when = QLabel(objectName="next"), QLabel(objectName="sub")
        row.addWidget(self.match)
        row.addSpacing(4)
        row.addWidget(self.when)
        row.addSpacing(10)
        self.items, self.message, self.lines = [], QLabel(objectName="told"), []
        self.message.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        row.addWidget(self.message, 1)
        for i in range(SHOWN):
            line, tick = Line(objectName="todo"), QPushButton("\ue73e", objectName="icon")
            line.clicked.connect(lambda _=False, i=i: self.opened.emit(self.items[i]["go"]))
            tick.clicked.connect(lambda _=False, i=i: self.done.emit(self.items[i]["key"]))
            tick.setToolTip("Done")
            row.addWidget(line, 1)
            row.addWidget(tick)
            self.lines.append((line, tick))
        for glyph, tip, signal in (("\ue740", "Full assistant", self.grow), ("\ue921", "Minimise to the taskbar (Ctrl+Shift+H also brings it back)", self.away)):
            b = QPushButton(glyph, objectName="icon")
            b.setToolTip(tip)
            b.clicked.connect(signal)
            row.addWidget(b)
        row.addWidget(QSizeGrip(self), 0, Qt.AlignBottom)
        self.quiet = QTimer(self, interval=LINGER, singleShot=True, timeout=self.arrange)

    def fill(self, match, when, items):
        """items: [{key, title, why, go, colour}], most urgent first. One with no key can't be ticked off."""
        self.match.setText(match)
        self.when.setText(when)
        self.items = items[:SHOWN]
        self.arrange()

    def tell(self, text):
        """Show a message for a moment in place of the list."""
        self.message.setText(text)
        self.message.setToolTip(text)
        self.quiet.start()
        self.arrange()

    def arrange(self):
        talking = self.quiet.isActive()
        room = self.width() - self.match.sizeHint().width() - self.when.sizeHint().width() - 130
        fits = 0 if talking else min(max(1, room // round(ROOM * ui.SCALE)), len(self.items))
        if not talking and not self.items:
            self.message.setText("Nothing needs changing.")
            self.message.setToolTip("")
        self.message.setVisible(talking or not self.items)
        for i, (line, tick) in enumerate(self.lines):
            line.setVisible(i < fits)
            tick.setVisible(i < fits and bool(self.items[i]["key"]))
            if i < fits:
                t = self.items[i]
                line.say(t["title"], f"{t['title']}. {t['why']}", t["colour"])

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.arrange()
