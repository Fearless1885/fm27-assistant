"""How the overlay looks: colours, the building blocks each page is made from, and the planner's pitch."""
import html
import re
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPainterPath, QPen, QPixmap, QTextTable
from PySide6.QtWidgets import QSizePolicy, QTableWidgetItem, QTextBrowser, QWidget

THEMES = {  # blue only for things you can click or that are yours; good, watch and problem colours; anything ordinary stays grey
    "dark": dict(BACK="#0d1014", BAR="#151a20", PANEL="#191f27", RAISED="#232b35", LINE="#2b3440", TEXT="#eff2f6", MUTED="#9aa6b5", ACCENT="#7db5f2",
                 SOFT="#1c2f45", ON_ACCENT="#0b1a2b", GOOD="#5cc795", FAIR="#e3bb58", POOR="#e8806f", OFF="#667080", MARKED="#35506a", ROW_ON="#22364d",
                 GRASS="#14211c", STRIPE="#182720", CHALK="#2c4037"),
    "light": dict(BACK="#eaeef2", BAR="#ffffff", PANEL="#ffffff", RAISED="#f3f6f9", LINE="#d5dce4", TEXT="#17202b", MUTED="#556173", ACCENT="#175ca8",
                  SOFT="#d2e3f6", ON_ACCENT="#ffffff", GOOD="#14704a", FAIR="#805800", POOR="#b03a2a", OFF="#98a2b0", MARKED="#bcd5ef", ROW_ON="#d8e7f7",
                  GRASS="#d5e8dc", STRIPE="#cbe2d4", CHALK="#f4faf6")}


def set_theme(name):
    globals().update(THEMES[name])
    if QGuiApplication.instance():  # tick boxes, menus and sliders are drawn by Qt itself
        QGuiApplication.styleHints().setColorScheme(Qt.ColorScheme.Light if name == "light" else Qt.ColorScheme.Dark)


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
#bar {{ background: {BAR}; border-bottom: 1px solid {LINE}; border-top-left-radius: 9px; border-top-right-radius: 9px; }}
* {{ color: {TEXT}; font: 10pt {BODY}; }}
#title {{ font: 15pt {HEAD}; }} #sub, #status {{ color: {MUTED}; font-size: 9pt; }}
QPushButton {{ background: {RAISED}; border: 1px solid {LINE}; border-radius: 6px; padding: 5px 12px; }}
QPushButton:hover {{ background: {LINE}; }} QPushButton:pressed {{ background: {BACK}; }} QPushButton:disabled {{ color: {OFF}; }}
QPushButton:checked {{ background: {SOFT}; border-color: {SOFT}; color: {ACCENT}; }}
#main {{ background: {ACCENT}; border-color: {ACCENT}; color: {ON_ACCENT}; }} #main:hover {{ background: {TEXT}; border-color: {TEXT}; color: {BACK}; }}
#icon {{ font: 9pt 'Segoe Fluent Icons', 'Segoe MDL2 Assets'; background: transparent; border: 0; padding: 8px 9px; color: {MUTED}; }}
#icon:hover {{ background: {RAISED}; color: {TEXT}; }}
QTabWidget::pane {{ border: 0; }}
QTabBar {{ qproperty-drawBase: 0; }}
QTabBar::tab {{ background: transparent; font: 12pt {HEAD}; padding: 5px 11px; margin: 0 3px 4px 0; color: {MUTED}; border-radius: 6px; }}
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
#against {{ font: 13pt {HEAD}; padding: 6px 2px 4px 2px; }}
QComboBox, QSpinBox {{ background: {PANEL}; border: 1px solid {LINE}; border-radius: 6px; padding: 5px 8px; min-width: 60px; }}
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
    """Draws a rounded panel behind each section, which rich text can't do by itself."""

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
        q.end()
        super().paintEvent(e)


def page():
    """A read-only page with tidy list indents."""
    b = Page()
    b.document().setIndentWidth(20)
    b.setOpenLinks(False)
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


def chip(text, colour):
    """A bold coloured letter or number."""
    return f"<span style='color:{colour}'><b>{esc(str(text))}</b></span>"


def rated(v):
    """A match rating, coloured when it is notably good or bad."""
    return chip(f"{v:.1f}", GOOD) if v >= 7.3 else chip(f"{v:.1f}", POOR) if v <= 6.4 else f"<b>{v:.1f}</b>"


def outcome(score):
    return ("W", GOOD) if score[0] > score[1] else ("L", POOR) if score[0] < score[1] else ("D", MUTED)


def scoreline(us, them, score, detail, recent):
    """The result at the top of the report. recent: the last few scores, newest first."""
    return (f"<table width='100%' cellspacing='0' cellpadding='{ROOM}' style='margin:5px 0 5px 0'><tr>"
            f"<td><span style=\"font: 13pt {HEAD}\">{esc(us)}<br>{esc(them)}</span></td>"
            f"<td align='center' width='50'><span style=\"font: 13pt {HEAD}; color:{TEXT if score[0] == score[1] else outcome(score)[1]}\">{score[0]}<br>{score[1]}</span></td>"
            f"<td align='right'><p style='margin:0 0 5px 0'>{muted(detail)}</p>" + "&nbsp;&nbsp;".join(chip(*outcome(s)) for s in recent[::-1]) + "</td></tr></table>")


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
                                   f"style='border-bottom:1px solid {LINE}; padding:6px 4px; {extra}'>"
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


class Pitch(QWidget):
    """The formation, one box per position. Click a box to see more about it."""
    chosen = Signal(str)

    def __init__(self):
        super().__init__()
        self.spots, self.selected = [], None
        self.setFixedHeight(330)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setCursor(Qt.PointingHandCursor)

    def show_plan(self, plan, selected):
        """Each position's rank in the league and its cover. plan: [{slot, code, count, rank, of}]"""
        self._place([(n["code"], [n | {"key": n["slot"], "title": n["slot"], "edge": standing(n["rank"], n["of"]),
                                       "lines": [(f"{nth(n['rank'])} of {n['of']}", MUTED), cover(n)]}] * n["count"]) for n in plan], selected)

    def show_team(self, team, selected):
        """The suggested team. team: [{key, code, title, edge, lines}]"""
        groups = {}
        for x in team:
            groups.setdefault(x["code"], []).append(x)
        self._place(list(groups.items()), selected)

    def _place(self, groups, selected):
        self.spots, self.selected = [], selected
        rows = sorted({ROW[c] for c, _ in groups})
        self.setFixedHeight(max(330, round(55 * (len(rows) - 1) / .83)))  # room for formations with many lines
        for code, boxes in groups:
            x, y = SPOT[code], .915 - .83 * rows.index(ROW[code]) / max(len(rows) - 1, 1)
            for i, n in enumerate(boxes):
                self.spots.append((x + (i - (len(boxes) - 1) / 2) * .235, y, n))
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
        for x, y, n in self.spots:
            r = self._box(x, y)
            on = n["key"] == self.selected
            q.setPen(QPen(QColor(ACCENT if on else LINE), 1.6 if on else 1))
            q.setBrush(QColor(SOFT if on else PANEL))
            q.drawRoundedRect(r, 7, 7)
            q.setPen(Qt.NoPen)
            q.setBrush(QColor(n["edge"]))
            q.drawRoundedRect(QRectF(r.x() + 4, r.y() + 9, 3, r.height() - 18), 1.5, 1.5)
            q.setPen(QColor(TEXT))
            q.setFont(QFont("Bahnschrift SemiCondensed", round(11 * min(SCALE, 1.1))))
            q.drawText(r.adjusted(6, 3, -2, -32), Qt.AlignCenter, q.fontMetrics().elidedText(n["title"], Qt.ElideRight, int(r.width()) - 8))
            q.setFont(QFont("Segoe UI Variable Text", round(8 * min(SCALE, 1.1))))
            for (text, colour), (top, bottom) in zip(n["lines"], ((19, -17), (34, -3))):
                q.setPen(QColor(colour))
                q.drawText(r.adjusted(4, top, 0, bottom), Qt.AlignCenter, text)

    def mousePressEvent(self, e):
        hit = next((n["key"] for x, y, n in self.spots if self._box(x, y).contains(e.position())), None)
        if hit:
            self.chosen.emit(hit)
        e.accept()  # don't start dragging the window
