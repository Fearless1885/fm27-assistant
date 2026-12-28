"""How the overlay looks: colours, the building blocks each page is made from, and the planner's pitch."""
import html
import math
import re
from pathlib import Path

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QIcon, QPainter, QPainterPath, QPen, QPixmap, QTextCharFormat, QTextCursor, QTextFormat, QTextTable
from PySide6.QtWidgets import QSizePolicy, QStyledItemDelegate, QTableWidgetItem, QToolTip, QTextBrowser, QWidget

THEMES = {  # blue only for things you can click or that are yours; good, watch and problem colours; anything ordinary stays grey
    "dark": dict(BACK="#0d1014", BAR="#151a20", PANEL="#191f27", RAISED="#232b35", LINE="#2b3440", TEXT="#eff2f6", MUTED="#9aa6b5", ACCENT="#7db5f2",
                 SOFT="#1c2f45", ON_ACCENT="#0b1a2b", GOOD="#5cc795", ON_GOOD="#07170f", FAIR="#e3bb58", POOR="#e8806f", OFF="#667080", MARKED="#35506a", ROW_ON="#22364d",
                 GRASS="#14211c", STRIPE="#182720", CHALK="#2c4037"),
    "midnight": dict(BACK="#100d18", BAR="#181424", PANEL="#1d182b", RAISED="#282239", LINE="#352d4a", TEXT="#f2eff9", MUTED="#a79fbd", ACCENT="#b79cf7",
                     SOFT="#33275a", ON_ACCENT="#1a1030", GOOD="#5fcb9b", ON_GOOD="#07170f", FAIR="#e6bd5d", POOR="#f0857a", OFF="#6f6785", MARKED="#4c3c7d",
                     ROW_ON="#33275a", GRASS="#17201f", STRIPE="#1b2725", CHALK="#324540"),
    "light": dict(BACK="#eaeef2", BAR="#ffffff", PANEL="#ffffff", RAISED="#f3f6f9", LINE="#d5dce4", TEXT="#17202b", MUTED="#556173", ACCENT="#175ca8",
                  SOFT="#d2e3f6", ON_ACCENT="#ffffff", GOOD="#14704a", ON_GOOD="#ffffff", FAIR="#805800", POOR="#b03a2a", OFF="#98a2b0", MARKED="#bcd5ef", ROW_ON="#d8e7f7",
                  GRASS="#d5e8dc", STRIPE="#cbe2d4", CHALK="#f4faf6"),
    "lavender": dict(BACK="#ebe6f7", BAR="#fbfaff", PANEL="#fbfaff", RAISED="#f2eefb", LINE="#d8cfec", TEXT="#231a38", MUTED="#5f5577", ACCENT="#6238b0",
                     SOFT="#e0d5f7", ON_ACCENT="#ffffff", GOOD="#14704a", ON_GOOD="#ffffff", FAIR="#7a5400", POOR="#ab3528", OFF="#a096b5", MARKED="#cdbcf0",
                     ROW_ON="#e4dbf8", GRASS="#d8e8df", STRIPE="#cfe2d7", CHALK="#f4faf6")}
PALE = {"light", "lavender"}


def app_icon():
    """A small pitch, drawn here so that it comes with every update."""
    icon = QIcon()
    for n in (16, 24, 32, 48, 256):
        img = QPixmap(n, n)
        img.fill(Qt.transparent)
        q = QPainter(img)
        q.setRenderHint(QPainter.Antialiasing)
        q.scale(n / 32, n / 32)
        q.setPen(Qt.NoPen)
        q.setBrush(QColor("#2a9463"))
        q.drawRoundedRect(QRectF(.5, .5, 31, 31), 6, 6)
        q.setPen(QPen(QColor("#ffffff"), 2))
        q.setBrush(Qt.NoBrush)
        q.drawRoundedRect(QRectF(5, 5, 22, 22), 1.5, 1.5)
        q.drawLine(5, 16, 27, 16)
        q.drawEllipse(QRectF(12, 12, 8, 8))
        q.end()
        icon.addPixmap(img)
    return icon


def set_theme(name):
    globals().update(THEMES[name])
    if QGuiApplication.instance():  # tick boxes, menus and sliders are drawn by Qt itself
        QGuiApplication.styleHints().setColorScheme(Qt.ColorScheme.Light if name in PALE else Qt.ColorScheme.Dark)


set_theme("dark")
BODY, HEAD = "'Segoe UI Variable Text', 'Segoe UI'", "'Bahnschrift SemiCondensed', 'Bahnschrift', 'Segoe UI Semibold'"  # both come with Windows


def arrows():
    """Small arrows for the drop-downs and number boxes, drawn once per look: a stylesheet can only take them from a file."""
    folder = Path.home() / ".fm-assistant" / "look"
    folder.mkdir(parents=True, exist_ok=True)
    out = []
    for name, y in (("up", (13, 7)), ("down", (7, 13))):
        f = folder / f"{name}-{MUTED[1:]}.png"
        if not f.exists():
            p = QPixmap(20, 20)
            p.fill(Qt.transparent)
            q = QPainter(p)
            q.setRenderHint(QPainter.Antialiasing)
            q.setPen(QPen(QColor(MUTED), 2.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            q.drawPolyline([QPointF(4, y[0]), QPointF(10, y[1]), QPointF(16, y[0])])
            q.end()
            p.save(str(f))
        out.append(f.as_posix())
    return out


def style():
    up, down = arrows()
    return f"""
#root {{ background: {BACK}; border: 1px solid {LINE}; border-radius: 10px; }}
#strip {{ background: {BAR}; border: 1px solid {LINE}; border-radius: 10px; }} #next {{ font: 13pt {HEAD}; }} #told {{ color: {MUTED}; }}
#todo {{ background: transparent; border: 0; border-radius: 0; padding: 4px 8px; text-align: left; }} #todo:hover {{ background: {RAISED}; }}
#bar {{ background: {BAR}; border-bottom: 1px solid {LINE}; border-top-left-radius: 9px; border-top-right-radius: 9px; }}
* {{ color: {TEXT}; font: 10pt {BODY}; }}
#title {{ font: 15pt {HEAD}; }} #sub, #status {{ color: {MUTED}; font-size: 9pt; }}
QPushButton {{ background: {RAISED}; border: 1px solid {LINE}; border-radius: 6px; padding: 5px 12px; }}
QPushButton:hover {{ background: {LINE}; }} QPushButton:pressed {{ background: {BACK}; }} QPushButton:disabled {{ color: {OFF}; }}
QPushButton:checked {{ background: {SOFT}; border-color: {SOFT}; color: {ACCENT}; }}
#filter {{ padding: 5px 9px; }}
#main {{ background: {ACCENT}; border-color: {ACCENT}; color: {ON_ACCENT}; }} #main:hover {{ background: {TEXT}; border-color: {TEXT}; color: {BACK}; }}
#icon {{ font: 9pt 'Segoe Fluent Icons', 'Segoe MDL2 Assets'; background: transparent; border: 0; padding: 8px 9px; color: {MUTED}; }}
#icon:hover {{ background: {RAISED}; color: {TEXT}; }}
QTabWidget::pane {{ border: 0; }}
QTabBar {{ qproperty-drawBase: 0; }}
QTabBar::tab {{ background: transparent; font: 12pt {HEAD}; padding: 5px 8px; margin: 0 2px 4px 0; color: {MUTED}; border-radius: 6px; }}
QTabBar::tab:hover {{ color: {TEXT}; background: {RAISED}; }} QTabBar::tab:selected {{ color: {ACCENT}; background: {SOFT}; }}
QTextBrowser {{ background: transparent; border: 0; padding: 0; selection-background-color: {MARKED}; }}
QTableWidget {{ background: {PANEL}; alternate-background-color: {RAISED}; border: 1px solid {LINE}; border-radius: 8px; outline: 0;
  selection-background-color: {ROW_ON}; selection-color: {TEXT}; }}
QTableWidget::item {{ padding: 0 6px; border: 0; }}
QHeaderView {{ background: transparent; }}
QHeaderView::section {{ background: transparent; color: {MUTED}; font: 10pt {HEAD}; border: 0; border-bottom: 1px solid {LINE}; border-right: 1px solid {LINE}; padding: 7px 6px; }}
QHeaderView::section:last {{ border-right: 0; }} QHeaderView::section:hover {{ color: {TEXT}; }}
QHeaderView::up-arrow {{ image: url({up}); width: 9px; height: 9px; subcontrol-position: center right; right: 4px; }}
QHeaderView::down-arrow {{ image: url({down}); width: 9px; height: 9px; subcontrol-position: center right; right: 4px; }}
#settings {{ background: {BACK}; }}
#card {{ background: {PANEL}; border: 1px solid {LINE}; border-radius: 10px; padding: 8px; }}
#update {{ background: {PANEL}; border: 1px solid {ACCENT}; border-radius: 8px; }}
#live {{ background: {PANEL}; border: 1px solid {ACCENT}; border-radius: 8px; padding: 8px 10px; }}
#against {{ font: 13pt {HEAD}; padding: 6px 2px 4px 2px; }}
QComboBox, QSpinBox, QLineEdit {{ background: {PANEL}; border: 1px solid {LINE}; border-radius: 6px; padding: 5px 8px; min-width: 60px; }}
QLineEdit:focus {{ border-color: {ACCENT}; }}
QComboBox:hover, QSpinBox:hover {{ border-color: {MUTED}; }}
QComboBox::drop-down {{ border: 0; width: 22px; }} QComboBox::down-arrow {{ image: url({down}); width: 11px; height: 11px; }}
QSpinBox::up-button, QSpinBox::down-button {{ border: 0; background: transparent; width: 20px; }}
QSpinBox::up-arrow {{ image: url({up}); width: 9px; height: 9px; }} QSpinBox::down-arrow {{ image: url({down}); width: 9px; height: 9px; }}
QComboBox QAbstractItemView {{ background: {PANEL}; border: 1px solid {LINE}; selection-background-color: {SOFT}; selection-color: {ACCENT}; outline: 0; }}
QScrollBar:vertical {{ background: transparent; width: 8px; }} QScrollBar::handle:vertical {{ background: {LINE}; border-radius: 4px; min-height: 30px; }}
QScrollBar:horizontal {{ background: transparent; height: 8px; }} QScrollBar::handle:horizontal {{ background: {LINE}; border-radius: 4px; min-width: 30px; }}
QScrollBar::handle:hover {{ background: {MUTED}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }} QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QToolTip {{ background: {PANEL}; color: {TEXT}; border: 1px solid {LINE}; padding: 4px; }}
"""


SCALE = 1.0  # text size, from the settings


def scaled(text):
    return re.sub(r"(\d+(?:\.\d+)?)pt", lambda m: f"{float(m[1]) * SCALE:.1f}pt", text)


def set_scale(v):
    global SCALE
    SCALE = v


ROOM = 13  # space inside a panel, which is also how Page tells panels from other tables
CARD = "<!--card-->"  # head() leaves this mark, and build() turns each stretch between marks into a panel
esc = html.escape


class Page(QTextBrowser):
    """Draws the rounded shapes rich text can't: a panel behind each section and a badge behind each rating."""

    def setHtml(self, text):
        """Remember where the coloured backgrounds are, then clear them: Qt would draw them square."""
        super().setHtml(text)
        self.pills, doc = [], self.document()
        b = doc.begin()
        while b.isValid():
            it = b.begin()
            while not it.atEnd():
                f = it.fragment()
                if f.charFormat().hasProperty(QTextFormat.BackgroundBrush):
                    self.pills.append((f.position(), f.length(), f.charFormat().background().color()))
                it += 1
            b = b.next()
        clear = QTextCharFormat()
        clear.setBackground(Qt.NoBrush)
        for at, n, _ in self.pills:
            c = QTextCursor(doc)
            c.setPosition(at)
            c.setPosition(at + n, QTextCursor.KeepAnchor)
            c.mergeCharFormat(clear)

    def _pill(self, at, n):
        """Where a badge's text is on the page."""
        doc = self.document()
        b = doc.findBlock(at)
        line = b.layout().lineForTextPosition(at - b.position())
        if not line.isValid():
            return QRectF()
        x = [v[0] if isinstance(v, tuple) else v for v in (line.cursorToX(at - b.position()), line.cursorToX(at - b.position() + n))]
        o = doc.documentLayout().blockBoundingRect(b).topLeft()
        return QRectF(o.x() + x[0], o.y() + line.y(), x[1] - x[0], line.ascent() + line.descent())

    def paintEvent(self, e):
        q, doc = QPainter(self.viewport()), self.document()
        q.setRenderHint(QPainter.Antialiasing)
        q.setPen(QPen(QColor(LINE), 1))
        q.setBrush(QColor(PANEL))
        dy = -self.verticalScrollBar().value()
        for f in doc.rootFrame().childFrames():
            if isinstance(f, QTextTable) and f.format().cellPadding() == ROOM:
                box = doc.documentLayout().frameBoundingRect(f).translated(-ROOM, dy - ROOM)  # Qt measures from inside the padding
                if box.bottom() >= e.rect().top() and box.top() <= e.rect().bottom():
                    q.drawRoundedRect(box.adjusted(.5, 5.5, -.5, -5.5), 9, 9)
        q.setPen(Qt.NoPen)
        for at, n, colour in getattr(self, "pills", ()):
            r = self._pill(at, n).translated(0, dy)
            if r.bottom() >= e.rect().top() and r.top() <= e.rect().bottom():
                q.setBrush(colour)
                q.drawRoundedRect(r.adjusted(0, -1, 0, 1), 5, 5)
        q.end()
        super().paintEvent(e)


def page():
    """A read-only page with tidy list indents."""
    b = Page()
    b.document().setIndentWidth(20)
    b.setOpenLinks(False)
    b.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)  # text wraps, but a rounding pixel can bring the bar up
    return b


def muted(text):
    return f"<span style='color:{MUTED}'>{esc(str(text))}</span>"


def build(parts):
    """Join a page, putting every headed section in its own panel."""
    first, *cards = "".join(parts).split(CARD)
    return scaled(first + "".join(f"<table width='100%' cellspacing='0' cellpadding='{ROOM}' style='margin:5px 0 5px 0'><tr><td>{c}</td></tr></table>"
                           for c in cards))


def lead(text):
    return f"<p style=\"font: 15pt {HEAD}; margin:10px 2px 6px 2px\">{esc(text)}</p>"


def head(text, note=""):
    return (f"{CARD}<p style='margin:0 0 7px 0'><span style=\"font: 13pt {HEAD}\">{esc(text)}</span>"
            + (f"&nbsp;&nbsp;{muted(note)}" if note else "") + "</p>")


def blend(a, b, k):
    """k parts of colour a over b."""
    return "#" + "".join(f"{round(int(a[i:i + 2], 16) * k + int(b[i:i + 2], 16) * (1 - k)):02x}" for i in (1, 3, 5))


def paint(kind):
    """(ink, background) of a badge. One scale for every rating: great is solid green, good is tinted, ordinary stays grey."""
    return {"great": (ON_GOOD, GOOD), "good": (GOOD, blend(GOOD, PANEL, .15)), "plain": (TEXT, blend(MUTED, PANEL, .18)),
            "watch": (FAIR, blend(FAIR, PANEL, .13)), "poor": (POOR, blend(POOR, PANEL, .13))}[kind]


def grade(v, great, good, watch, poor):
    return "great" if v >= great else "good" if v >= good else "poor" if v <= poor else "watch" if v <= watch else "plain"


def match_grade(v):
    return grade(v, 8.0, 7.3, 6.4, 6.0)


def level_grade(v, level):
    """A player's rating against the league's average for the position."""
    return "plain" if level is None else grade(v - level, 1, .3, -.3, -1)


def attribute_grade(v, level):
    return grade(v - level, 3, 1, -1, -3)


def pill(text, kind, target=None):
    ink, back = paint(kind)
    inner = f"<span style='color:{ink}; background-color:{back}'><b>&nbsp;{esc(str(text))}&nbsp;</b></span>"
    return f"<a href='{target}' style='text-decoration:none'>{inner}</a>" if target else inner


def rated(v):
    """A match rating."""
    return pill(f"{v:.1f}", match_grade(v))


def outcome(score):
    return ("W", "good") if score[0] > score[1] else ("L", "poor") if score[0] < score[1] else ("D", "plain")


def form(matches):
    """Results as badges that open their reports, latest first. matches: the latest ones, in the store's order"""
    return [pill(*outcome(m["score"]), f"match:{i}") for i, m in enumerate(matches)]


def scoreline(us, them, score, detail, recent):
    """The result at the top of the report. recent: badges for the last few results, newest first."""
    return (f"<table width='100%' cellspacing='0' cellpadding='{ROOM}' style='margin:5px 0 5px 0'><tr>"
            f"<td><span style=\"font: 13pt {HEAD}\">{esc(us)}<br>{esc(them)}</span></td>"
            f"<td align='center' width='50'><span style=\"font: 13pt {HEAD}; color:{GOOD if score[0] > score[1] else POOR if score[0] < score[1] else TEXT}\">{score[0]}<br>{score[1]}</span></td>"
            f"<td align='right'><p style='margin:0 0 5px 0'>{muted(detail)}</p>" + "&nbsp;".join(recent[::-1]) + "</td></tr></table>")


def para(*parts):
    """Paragraph from (bold, plain) pairs or plain strings."""
    return "<p style='margin:0 0 8px 0; line-height:125%'>" + " ".join(
        esc(p) if isinstance(p, str) else f"<b>{esc(p[0])}</b> {esc(p[1])}" for p in parts) + "</p>"


def items(rows, numbered=False):
    """rows: (bold, plain) pairs."""
    tag = "ol" if numbered else "ul"
    return f"<{tag} style='margin:0 0 6px 0; -qt-list-indent:1'>" + "".join(
        f"<li style='margin-bottom:7px; line-height:125%'><b>{esc(a)}</b>{' ' + esc(b) if b else ''}</li>" for a, b in rows) + f"</{tag}>"


def grid(rows, header=None, right=(), widths=None):
    """A ruled table. Cells are plain text unless they are already HTML (start with '<')."""
    cell = lambda c, i, extra="": (f"<td {'align=right' if i in right else ''} {f'width={round(widths[i] * SCALE)}' if widths and widths[i] else ''} "
                                   f"style='border-bottom:1px solid {LINE}; padding:6px 4px; vertical-align:middle; {extra}'>"
                                   + (c if str(c).startswith("<") else esc(str(c))) + "</td>")
    out = "<table width='100%' cellspacing='0' style='border-collapse:collapse; margin-bottom:4px'>"
    if header:
        out += "<tr>" + "".join(cell(muted(h) if h else "", i) for i, h in enumerate(header)) + "</tr>"
    return out + "".join("<tr>" + "".join(cell(c, i) for i, c in enumerate(r)) + "</tr>" for r in rows) + "</table>"


def bars(rows):
    """Us against them, one bar per stat. rows: (label, ours, theirs) as text."""
    number = lambda v: float(v.strip("%")) if v.strip("%").replace(".", "").isdigit() else 0
    out = "<table width='100%' cellspacing='0' cellpadding='0'>"
    for label, a, b in rows:
        total = number(a) + number(b)
        share = min(max(round(100 * number(a) / total), 1), 99) if total else 50
        out += (f"<tr><td style='padding-top:7px'><b>{esc(a)}</b></td><td align='center' style='padding-top:7px'>{muted(label)}</td>"
                f"<td align='right' style='padding-top:7px'>{esc(b)}</td></tr><tr><td colspan='3'><table width='100%' cellspacing='0' cellpadding='0'><tr>"
                f"<td width='{share}%' bgcolor='{ACCENT if total else LINE}' style='font-size:3pt'>&nbsp;</td><td width='{100 - share}%' bgcolor='{LINE}' style='font-size:3pt'>&nbsp;</td>"
                "</tr></table></td></tr>")
    return out + "</table>"


def note(text):
    return f"<p style='color:{MUTED}; font-size:9pt; margin:8px 2px 8px 2px; line-height:120%'>{esc(text)}</p>"


def link(text, target, colour=None):
    return f"<a href='{target}' style='color:{colour or ACCENT}; text-decoration:none'>{esc(text)}</a>"


def nth(k):
    return f"{k}{'th' if 10 <= k % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(k % 10, 'th')}"


def standing(rank, of):
    return GOOD if rank <= of / 3 else MUTED if rank <= of * 2 / 3 else POOR


SPOT = {c: .86 if c.endswith("R") else .14 if c.endswith("L") else .5
        for c in ("GK", "DR", "DL", "DC", "WBR", "WBL", "DM", "MR", "ML", "MC", "AMR", "AML", "AMC", "STC")}
ROW = {c: i for i, row in enumerate((("GK",), ("DR", "DC", "DL"), ("WBR", "WBL"), ("DM",), ("MR", "MC", "ML"), ("AMR", "AMC", "AML"), ("STC",))) for c in row}


def cover(n):
    """The depth marker for a position. -> (text, colour)"""
    return {"none": ("No cover", POOR), "weak": ("Weak cover", FAIR)}.get(n["state"], (f"{n['spare']} cover", MUTED))


class Cell(QTableWidgetItem):
    """A table cell that shows numbers to one decimal place but sorts them as numbers. Blanks sort last."""

    def __init__(self, value, decimals=False):
        super().__init__(f"{value:.1f}" if decimals and value != "" else str(value))
        self.key = value

    def __lt__(self, other):
        a, b = self.key, getattr(other, "key", "")
        if isinstance(a, str) != isinstance(b, str):
            return isinstance(a, str)
        return a < b


GRADE = Qt.UserRole + 1


class Badges(QStyledItemDelegate):
    """Draws a table's ratings as the same badges the pages use."""

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        if index.data(GRADE):
            option.text = ""

    def paint(self, q, option, index):
        super().paint(q, option, index)
        kind, text = index.data(GRADE), str(index.data())
        if not kind or not text:
            return
        ink, back = paint(kind)
        q.save()
        q.setRenderHint(QPainter.Antialiasing)
        f = QFont(option.font)
        f.setBold(True)
        q.setFont(f)
        w, h = q.fontMetrics().horizontalAdvance(text) + 14, q.fontMetrics().height() + 3
        box = QRectF(option.rect.x() + 6, option.rect.center().y() - h / 2 + .5, w, h)
        q.setPen(Qt.NoPen)
        q.setBrush(QColor(back))
        q.drawRoundedRect(box, 5, 5)
        q.setPen(QColor(ink))
        q.drawText(box, Qt.AlignCenter, text)
        q.restore()


def ticks(low, high, n=4):
    """Round numbers that cover a range."""
    raw = max(high - low, 1e-9) / n
    size = 10 ** math.floor(math.log10(raw))
    step = next(k * size for k in (1, 2, 5, 10) if k * size >= raw)
    first = math.floor(low / step + 1e-9)
    return [round((first + i) * step, 6) for i in range(math.ceil(high / step - 1e-9) - first + 1)]


class Trend(QWidget):
    """One measure over the season. Hover for the match, click to open its report."""
    chosen = Signal(int)
    LEFT, RIGHT, TOP, FOOT = 46, 46, 40, 26

    def __init__(self):
        super().__init__()
        self.data, self.over = None, None
        self.setMouseTracking(True)
        self.setFixedHeight(210)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def show_data(self, data):
        """data: from trends.chart"""
        self.data, self.over = data, None
        if data:
            every = [v for p in data["points"] for v in p["values"] if v is not None]
            low, high = data["low"] if data["low"] is not None else min(every), data["high"] or max(every)
            if data["flip"]:  # a league table: first, last and round places between
                self.marks = [1] + [k for k in range(6, high - 2, 6)] + [high]
            else:
                self.marks = ticks(low, high if high > low else low + 1)
            five = lambda v: [None if x is None else sum(w) / len(w) for i, x in enumerate(v) for w in [[y for y in v[max(0, i - 4):i + 1] if y is not None]]]
            raw = [[p["values"][s] for p in data["points"]] for s in range(len(data["names"]))]
            self.raw, self.lines = raw, [five(v) for v in raw] if data["smooth"] else raw
        self.setVisible(bool(data))
        self.update()

    def _x(self, i):
        n, room = len(self.data["points"]), self.width() - self.LEFT - self.RIGHT
        return self.LEFT + room * (i / (n - 1) if n > 1 else .5)

    def _y(self, v):
        a, b = self.marks[0], self.marks[-1]
        share = (v - a) / (b - a)
        return self.TOP + (self.height() - self.TOP - self.FOOT) * (share if self.data["flip"] else 1 - share)

    def _write(self, v):
        return nth(int(v)) if self.data["flip"] else self.data["fmt"].format(v)

    def paintEvent(self, _):
        if not self.data:
            return
        q, points = QPainter(self), self.data["points"]
        q.setRenderHint(QPainter.Antialiasing)
        q.setPen(QPen(QColor(LINE), 1))
        q.setBrush(QColor(PANEL))
        q.drawRoundedRect(QRectF(.5, .5, self.width() - 1, self.height() - 1), 9, 9)
        q.setPen(QColor(TEXT))
        q.setFont(QFont("Bahnschrift SemiCondensed", round(12 * min(SCALE, 1.1))))
        q.drawText(QRectF(13, 8, self.width() * .6, 20), Qt.AlignVCenter, self.data["title"])
        small = QFont("Segoe UI Variable Text", round(8 * min(SCALE, 1.1)))
        q.setFont(small)
        wide = q.fontMetrics().horizontalAdvance
        colours, right = (ACCENT, MUTED), self.width() - 13
        if self.data["smooth"]:
            q.setPen(QColor(MUTED))
            q.drawText(QRectF(13 + self.width() * .28, 8, self.width() * .4, 20), Qt.AlignVCenter, "line: five-match average")
        if len(self.data["names"]) > 1:
            for name, colour in list(zip(self.data["names"], colours))[::-1]:
                right -= wide(name)
                q.setPen(QColor(TEXT))
                q.drawText(QPointF(right, 22), name)
                q.setPen(QPen(QColor(colour), 2))
                q.drawLine(QPointF(right - 18, 18), QPointF(right - 5, 18))
                right -= 32
        for v in self.marks:
            q.setPen(QPen(QColor(LINE), 1))
            q.drawLine(QPointF(self.LEFT, self._y(v)), QPointF(self.width() - self.RIGHT, self._y(v)))
            q.setPen(QColor(MUTED))
            q.drawText(QRectF(0, self._y(v) - 8, self.LEFT - 8, 16), Qt.AlignRight | Qt.AlignVCenter, self.data["fmt"].replace(".0f", "g").replace(".2f", "g").format(v))
        n, every = len(points), max(1, math.ceil(len(points) * 58 / max(self.width() - self.LEFT - self.RIGHT, 1)))
        for i in range(n - 1, -1, -every):
            q.drawText(QRectF(self._x(i) - 30, self.height() - self.FOOT + 5, 60, 16), Qt.AlignCenter, points[i]["date"][:-5])
        if self.over is not None:
            q.setPen(QPen(QColor(MUTED), 1))
            q.drawLine(QPointF(self._x(self.over), self.TOP), QPointF(self._x(self.over), self.height() - self.FOOT))
        for s in range(len(self.lines) - 1, -1, -1):  # yours last, on top
            path, down = QPainterPath(), False
            for i, v in enumerate(self.lines[s]):
                if v is not None:
                    at = QPointF(self._x(i), self._y(v))
                    path.lineTo(at) if down else path.moveTo(at)
                down = v is not None
            q.setBrush(Qt.NoBrush)
            q.setPen(QPen(QColor(colours[s]), 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            q.drawPath(path)
            for i, v in enumerate(self.raw[s]):
                if v is not None and (n <= 25 or i == self.over):
                    size = 5 if i == self.over else 2.5 if self.data["smooth"] else 4
                    q.setPen(QPen(QColor(PANEL), 2 if size >= 4 else 0))
                    q.setBrush(QColor(colours[s]))
                    q.drawEllipse(QPointF(self._x(i), self._y(v)), size + 1, size + 1)
        ends = sorted((self._y(v[-1]), s) for s, v in enumerate(self.lines) if v[-1] is not None)
        if len(ends) == 2 and ends[1][0] - ends[0][0] < 14:  # keep the two labels apart
            mid = (ends[0][0] + ends[1][0]) / 2
            ends = [(mid - 7, ends[0][1]), (mid + 7, ends[1][1])]
        for y, s in ends:
            q.setPen(QColor(TEXT if s == 0 else MUTED))
            v = self.lines[s][-1]
            q.drawText(QRectF(self._x(n - 1) + 9, y - 8, 60, 16), Qt.AlignVCenter, f"{v:.1f}" if self.data["smooth"] and self.data["fmt"] == "{:.0f}" else self._write(v))

    def tip(self, i):
        p = self.data["points"][i]
        values = [f"{name}: {self._write(v)}" if len(self.data["names"]) > 1 else f"{self.data['title']}: {self._write(v)}"
                  for name, v in zip(self.data["names"], p["values"]) if v is not None]
        return "\n".join([f"{p['name']}, {p['date'][:-5]}", *values, "Click for the report"])

    def _near(self, x):
        n = len(self.data["points"]) if self.data else 0
        return min(range(n), key=lambda i: abs(self._x(i) - x)) if n else None

    def mouseMoveEvent(self, e):
        i = self._near(e.position().x())
        if i != self.over:
            self.over = i
            self.setCursor(Qt.PointingHandCursor)
            self.update()
        if i is not None:
            QToolTip.showText(e.globalPosition().toPoint(), self.tip(i), self)
        e.accept()

    def leaveEvent(self, _):
        self.over = None
        self.update()

    def mousePressEvent(self, e):
        i = self._near(e.position().x())
        if i is not None:
            self.chosen.emit(self.data["points"][i]["at"])
        e.accept()  # don't start dragging the window


class Pitch(QWidget):
    """The formation, one box per position. Click a box to see more about it."""
    chosen = Signal(str)
    moved = Signal(str, str)  # a position dragged somewhere else: its key, and the new position's code

    def __init__(self):
        super().__init__()
        self.spots, self.selected, self.over = [], None, None
        self.targets, self.held, self.at = None, None, None  # when building: where each may go {key: codes}, what is held, and the pointer
        self.setMouseTracking(True)
        self.setFixedHeight(330)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def show_plan(self, plan, selected):
        """Each position's rank in the league and its cover. plan: [{slot, code, count, rank, of}]"""
        self._place([(n["code"], [n | {"key": n["slot"], "title": n["slot"], "tip": f"{n['slot']}: {n.get('starter_name') or 'nobody'}. Click for depth and signings", "edge": standing(n["rank"], n["of"]),
                                       "lines": [(f"{nth(n['rank'])} of {n['of']}", MUTED), cover(n)]}] * n["count"]) for n in plan], selected)

    def show_team(self, team, selected, targets=None):
        """The suggested team. team: [{key, code, title, edge, lines}]. targets: {key: codes it can be dragged to}, for building a formation"""
        groups = {}
        for x in team:
            groups.setdefault(x["code"], []).append(x)
        self._place(list(groups.items()), selected, targets)

    def _place(self, groups, selected, targets=None):
        self.spots, self.selected, self.over, self.targets, self.held, self.at = [], selected, None, targets, None, None
        rows = list(range(7)) if targets is not None else sorted({ROW[c] for c, _ in groups})
        full = {ROW[c] for c, boxes in groups if len(boxes) >= 3} & {ROW[c] for c, _ in groups if SPOT[c] != .5}  # five across: close up
        self.setFixedHeight(max(330, round(55 * (len(rows) - 1) / .83)))  # room for formations with many lines
        for code, boxes in groups:
            x, y = SPOT[code], .915 - .83 * rows.index(ROW[code]) / max(len(rows) - 1, 1)
            gap = .235
            if ROW[code] in full:
                x, gap = .5 + (x - .5) * 1.05, .19
            for i, n in enumerate(boxes):
                self.spots.append((x + (i - (len(boxes) - 1) / 2) * gap, y, n))
        self.update()

    def _box(self, x, y):
        return QRectF(x * self.width() - 46, y * self.height() - 26, 92, 52)

    def paintEvent(self, _):
        q = QPainter(self)
        q.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        edge = QPainterPath()
        edge.addRoundedRect(QRectF(0, 0, w, h), 10, 10)
        q.setClipPath(edge)
        for i in range(8):  # mown stripes
            q.fillRect(QRectF(0, i * h / 8, w, h / 8 + 1), QColor(STRIPE if i % 2 else GRASS))
        q.setPen(QPen(QColor(CHALK), 1.4))
        q.setBrush(Qt.NoBrush)
        q.drawRoundedRect(QRectF(7, 7, w - 14, h - 14), 4, 4)
        q.drawLine(QPointF(7, h / 2), QPointF(w - 7, h / 2))
        q.drawEllipse(QRectF(w / 2 - 36, h / 2 - 36, 72, 72))
        for y, small in ((7, 7), (h - 53, h - 25)):
            q.drawRect(QRectF(w * .27, y, w * .46, 46))
            q.drawRect(QRectF(w * .39, small, w * .22, 18))
        if self.at:
            q.setFont(QFont("Segoe UI Variable Text", round(8 * min(SCALE, 1.1))))
            aim = self._aim()
            for code in self.targets[self.held["key"]]:
                r = self._box(SPOT[code], .915 - .83 * ROW[code] / 6)
                q.setPen(QPen(QColor(ACCENT if code == aim else MUTED), 2 if code == aim else 1, Qt.DashLine))
                q.setBrush(Qt.NoBrush)
                q.drawRoundedRect(r, 7, 7)
        for x, y, n in sorted(self.spots, key=lambda s: s[2] is self.held):
            r = self._box(x, y)
            if n is self.held and self.at:
                r.moveCenter(self.at)
            on, over = n["key"] == self.selected, n is self.over
            q.setPen(QPen(QColor(ACCENT if on or over else LINE), 1.6 if on else 1))
            q.setBrush(QColor(SOFT if on else RAISED if over else PANEL))
            q.drawRoundedRect(r, 7, 7)
            q.setPen(Qt.NoPen)
            q.setBrush(QColor(n["edge"]))
            q.drawRoundedRect(QRectF(r.x() + 4, r.y() + 9, 3, r.height() - 18), 1.5, 1.5)
            q.setPen(QColor(TEXT))
            q.setFont(QFont("Bahnschrift SemiCondensed", round(11 * min(SCALE, 1.1))))
            q.drawText(r.adjusted(6, 3, -2, -32), Qt.AlignCenter, q.fontMetrics().elidedText(n["title"], Qt.ElideRight, int(r.width()) - 8))
            q.setFont(QFont("Segoe UI Variable Text", round(8 * min(SCALE, 1.1))))
            for (text, colour), (top, bottom) in zip(n["lines"], ((19, -17), (34, -3))):
                box = r.adjusted(4, top, 0, bottom)
                if not colour.startswith("#"):  # a grade: draw it as a badge
                    colour, back = paint(colour)
                    w_ = q.fontMetrics().horizontalAdvance(text) + 10
                    q.setPen(Qt.NoPen)
                    q.setBrush(QColor(back))
                    q.drawRoundedRect(QRectF(box.center().x() - w_ / 2, box.y() + 1, w_, box.height() - 1), 4, 4)
                q.setPen(QColor(colour))
                q.drawText(box, Qt.AlignCenter, text)

    def _at(self, point):
        return next((n for x, y, n in self.spots[::-1] if self._box(x, y).contains(QPointF(point))), None)

    def _aim(self):
        """The position nearest to where a box is being dragged, or None if it is nowhere near one."""
        def far(c):
            x, y = SPOT[c] * self.width(), (.915 - .83 * ROW[c] / 6) * self.height()
            return max(0, abs(self.at.x() - x) - (.2 * self.width() if SPOT[c] == .5 else 0)) + abs(self.at.y() - y)
        best = min(SPOT, key=far)  # dropped on a position that is taken, it goes back where it came from
        return best if far(best) < 60 and best in self.targets[self.held["key"]] else None

    def mouseReleaseEvent(self, e):
        held, code = self.held, self._aim() if self.at else None
        dragged, self.held, self.at = self.at, None, None
        self.update()
        if held and code:
            self.moved.emit(held["key"], code)
        elif held and not dragged:
            self.chosen.emit(held["key"])
        e.accept()

    def mouseMoveEvent(self, e):
        if self.held:
            if self.at or (e.position() - self.start).manhattanLength() > 8:
                self.at = e.position() if self.targets[self.held["key"]] else None
                self.update()
            e.accept()
            return
        n = self._at(e.position())
        if n is not self.over:
            self.over = n
            self.setCursor(Qt.PointingHandCursor if n else Qt.ArrowCursor)
            self.update()
        e.accept() if n else e.ignore()

    def leaveEvent(self, _):
        self.over = None
        self.update()

    def event(self, e):
        if e.type() == QEvent.ToolTip:
            n = self._at(e.pos())
            QToolTip.showText(e.globalPos(), n.get("tip", "") if n else "", self)
            return True
        return super().event(e)

    def mousePressEvent(self, e):
        n = self._at(e.position())
        if n and self.targets is not None:
            self.held, self.start = n, e.position()  # wait and see whether this is a click or a drag
        elif n:
            self.chosen.emit(n["key"])
        e.accept()  # don't start dragging the window
