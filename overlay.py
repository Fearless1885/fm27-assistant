"""FM27 assistant overlay.  Ctrl+Shift+S scans the game, Ctrl+Shift+H hides or shows the overlay."""
import argparse
import ctypes
import gc
import html
import os
import sys
from ctypes import wintypes
from datetime import datetime, timedelta
from difflib import SequenceMatcher
from time import monotonic

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")  # otherwise numpy reserves about 600 MB it never uses
import cv2
import numpy as np
from PySide6.QtCore import QAbstractNativeEventFilter, QEvent, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QApplication, QBoxLayout, QButtonGroup, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPushButton, QSizeGrip, QSizePolicy,
                               QTableWidget, QTableWidgetItem, QTabWidget, QTextBrowser, QVBoxLayout, QWidget)

import analysis
import capture
import coach
import contracts
import formation
import live
import market
import opposition
import picker
import reader
import report
import rest as resting
import rotation
import saves
import scorecard
import setpieces
import settings
import single
import slim
import subs
import swap
import tactic
import today
import trends
import ui
import update
import versus
import youth
from match import same_player
from store import DATA, Store
from ui import grid, head, items, lead, link, muted, note, para

SCAN, HIDE = 1, 2
FRAME = Qt.Window | Qt.FramelessWindowHint | Qt.WindowSystemMenuHint | Qt.WindowMinimizeButtonHint  # our own title bar, and a taskbar button that works like any other
TEXT = reader.Helper()
cv2.setNumThreads(1)  # only small jobs here, not worth waking every core for
CALM, ALERT = 8000, 3000  # how often to look at FM27, in ms: normally, and while a match report is due
WIDTHS = {7: (0, 42, 62, 58, 82, 56, 62), 5: (0, 125, 62, 72, 62)}  # squad columns, from a save and from a scan. 0: whatever room is left
GROUPS = {"All": None, "GK": {"GK"}, "Def": {"DR", "DC", "DL", "WBR", "WBL"}, "Mid": {"DM", "MR", "MC", "ML"}, "Att": {"AMR", "AMC", "AML", "STC"}}
LIVE, GONE = 12, 75  # seconds between full looks at a match being played, and without a clock on screen before it counts as over
REST = 20  # seconds to leave the game alone after a big score that wasn't the finished match


class Job(QThread):
    """Runs slow work off the UI thread."""
    done, failed = Signal(object), Signal(str)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def run(self):
        try:
            self.done.emit(self.fn())
        except (capture.CaptureError, reader.ReadError, saves.SaveError, update.UpdateError, ValueError) as e:
            self.failed.emit(str(e))
        except Exception as e:  # show it in the overlay rather than dying silently behind the game
            self.failed.emit(f"Unexpected problem: {type(e).__name__}: {e}")


class Hotkeys(QAbstractNativeEventFilter):
    def __init__(self, actions):
        super().__init__()
        self.actions = actions

    def nativeEventFilter(self, _type, message):
        msg = wintypes.MSG.from_address(int(message))
        if msg.message == 0x0312 and msg.wParam in self.actions:
            self.actions[msg.wParam]()
            return True, 0
        return False, 0


def when(date):
    return datetime.strptime(date, "%d %b %Y")


def dated(day):
    return f"{day.day} {day:%b %Y}"


def scan(image=None):
    img, build = (image, None) if image is not None else capture.grab()
    try:
        return img, build, "squad", TEXT.ask("read_squad", img)
    except reader.ReadError:
        other = TEXT.ask("read_other", img)
        return img, build, other["kind"], other


class Overlay(QWidget):
    arrived = Signal(object)  # (save, club and results), sent from the import while it is still running

    def __init__(self, store):
        super().__init__(None, FRAME | Qt.WindowStaysOnTopHint)
        self.setWindowTitle("FM27 Assistant")
        self.setWindowIcon(ui.app_icon())
        self.only = None  # what keeps a second copy from opening
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.store, self.jobs, self.drag = store, set(), None
        self.options_set = settings.load(store.folder)
        self.scan_id = self.game_date = self.advice = self.review = None
        self.model_path = store.folder / "models" / "rating.json"
        self.notes, self.players, self.plan, self.best, self.position = [], [], [], [], None
        self.opponent = self.market_facts = None
        self.focus, self.sessions, self.levels, self.marks, self.moves, self.league = [], [], None, {}, {}, {}
        self.waits, self.retry, self.bids = {}, {}, {}  # refusals still to wait out, refusals to try again, live bids
        self.guard, self.side, self.saved_pairs = None, 0, None  # where the draft's players stand without the ball, whether that is on show, and FM27's own pairs
        self.rotation, self.draft, self.shapes = [], None, None  # draft: the shape in the builder, when that is open
        self.style_check, self.checking, self.style_at = None, False, None  # the tactic check, whether it is open, and the style being explained
        self.changes, self.todo, self.waiting, self.opened, self.card_uid, self.spot = [], [], [], set(), None, None
        self.clock_date = self.strip = self.strip_read = self.new_version = self.later = None  # the date FM27 shows, and the pixels it came from
        self.looking, self.wide = False, None
        self.due, self.banner, self.banner_read, self.tries = None, None, None, {}  # a match we have no report for yet
        self.rest_until, self.build_before = 0, None
        self.live, self.live_at, self.live_seen_at, self.bar_seen, self.searches, self.tips, self.on_match = None, 0, 0, None, 0, [], False  # the match being played, as last read
        self.season, self.measure, self.friendlies = False, "position", False  # the season page, in place of the report
        self.young, self.youth, self.youth_since, self.theirs = {}, [], None, {}  # {uid: facts}, and the advice on them
        self.deals, self.pay = [], {}  # contract advice, and what similar players earn (kept until the next import)
        self.match_at = 0  # which match the report shows
        self.rival, self.choosing, self.versus_at = None, False, None  # who the player on the card is compared with, whether that is being chosen, and the position
        self.trials_for, self.plans = None, {}
        self.trials, self.ahead, self.on_day = {}, 0, {}  # {match date: {position: name}} tried by the user, which coming match is on show, and the squad as it should be then
        self.arrived.connect(self.results_in)
        self.unload = QTimer(self, interval=120_000, singleShot=True, timeout=self.free_reader)

        root = QWidget(objectName="root")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(root)
        self.root, self.slim, self.compact, self.full = root, slim.Strip(), False, None  # full: where the whole window was before it shrank
        self.slim.hide()
        self.slim.opened.connect(self.open_from_strip)
        self.slim.done.connect(self.done_from_strip)
        self.slim.grow.connect(lambda: self.shrink(False))
        self.slim.away.connect(self.showMinimized)
        outer.addWidget(self.slim)
        shell = QVBoxLayout(root)
        shell.setContentsMargins(1, 1, 1, 1)
        shell.setSpacing(0)
        bar, box = QWidget(objectName="bar"), QVBoxLayout()
        box.setContentsMargins(12, 8, 12, 8)
        top = QHBoxLayout(bar)
        top.setContentsMargins(14, 10, 10, 10)
        shell.addWidget(bar)
        shell.addLayout(box, 1)
        names = QVBoxLayout()
        names.setSpacing(0)
        self.title, self.sub = QLabel("FM27 Assistant", objectName="title"), QLabel(objectName="sub")
        names.addWidget(self.title)
        names.addWidget(self.sub)
        top.addLayout(names, 1)
        self.scan_btn = QPushButton("Scan", clicked=lambda: self.scan())
        self.scan_btn.setToolTip("Read the screen FM27 is showing (Ctrl+Shift+S)")
        self.import_btn = QPushButton("Import save", clicked=lambda: self.import_save(manual=True))
        self.import_btn.setToolTip("Happens by itself whenever you save in FM27")
        small = QPushButton("\ue73f", objectName="icon", clicked=lambda: self.shrink(True))
        small.setToolTip("Shrink to a slim strip")
        hide = QPushButton("\ue921", objectName="icon", clicked=self.showMinimized)
        hide.setToolTip("Minimise to the taskbar (Ctrl+Shift+H also brings it back)")
        leave = QPushButton("\ue8bb", objectName="icon", clicked=QApplication.quit)
        leave.setToolTip("Quit")
        self.update_btn = QPushButton("Update", objectName="main", clicked=self.install_update, visible=False)
        self.update_btn.setToolTip("A newer version of the assistant is ready to install")
        self.move_btn = QPushButton("\ue7f4", objectName="icon", clicked=self.other_screen, visible=len(QApplication.screens()) > 1)
        self.move_btn.setToolTip("Move to your other screen")
        gear = QPushButton("\ue713", objectName="icon", clicked=self.open_settings)
        gear.setToolTip("Settings")
        for b in (self.update_btn, self.scan_btn, self.import_btn, self.move_btn, gear, small, hide, leave):
            top.addWidget(b, 0, Qt.AlignVCenter)

        self.tabs, self.today, self.card = QTabWidget(), ui.page(), ui.page()
        self.card.setObjectName("card")
        self.card.hide()
        self.results, self.xi, self.training = ui.page(), ui.page(), ui.page()
        self.contracts = ui.page()
        self.pitch, self.options, self.team, self.against = ui.Pitch(), ui.page(), ui.Pitch(), QLabel(objectName="against")
        self.pitch.chosen.connect(self.show_position)
        self.team.chosen.connect(self.show_team)
        self.team.moved.connect(lambda key, code: self.reshape("move:" + picker.SLOT[code], int(key)))
        for page in (self.today, self.card, self.results, self.xi, self.training, self.contracts, self.options):
            page.anchorClicked.connect(self.follow)

        def stack(*parts):
            page = QWidget()
            col = QVBoxLayout(page)
            col.setContentsMargins(0, 8, 0, 0)
            for x in parts[:-1]:
                col.addWidget(x)
            col.addWidget(parts[-1], 1)
            return page

        self.table = QTableWidget(0, 5)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.setFocusPolicy(Qt.ClickFocus)
        self.table.horizontalHeader().setHighlightSections(False)
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.table.itemSelectionChanged.connect(self.show_player)
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.itemChanged.connect(self.corrected)
        tools, line = QWidget(), QHBoxLayout()
        line.setContentsMargins(2, 0, 0, 0)
        self.columns_note = QLabel(objectName="sub")
        self.lock_btn = QPushButton(clicked=self.lock_columns, checkable=True)
        self.reset_btn = QPushButton("Reset widths", clicked=self.reset_columns)
        line.addWidget(self.columns_note, 1)
        line.addWidget(self.reset_btn)
        line.addWidget(self.lock_btn)
        tools.setLayout(line)
        self.search = QLineEdit(placeholderText="Find a player", clearButtonEnabled=True)
        self.search.textChanged.connect(self.filter_squad)
        filters, line = QWidget(), QHBoxLayout()
        line.setContentsMargins(2, 0, 0, 0)
        line.addWidget(self.search, 1)
        self.groups = QButtonGroup(self)
        for label in GROUPS:
            b = QPushButton(label, objectName="filter", checkable=True, checked=label == "All")
            self.groups.addButton(b)
            line.addWidget(b)
        self.groups.buttonClicked.connect(self.filter_squad)
        filters.setLayout(line)
        self.table.setItemDelegate(ui.Badges(self.table))
        self.table.horizontalHeader().sortIndicatorChanged.connect(self.filter_squad)
        self.filling = False
        self.table.horizontalHeader().setMinimumSectionSize(34)
        self.table.horizontalHeader().sectionResized.connect(self.column_dragged)
        self.table.viewport().installEventFilter(self)
        fresh, line = QWidget(), QHBoxLayout()
        line.setContentsMargins(2, 0, 0, 0)
        self.plan_from = QLabel(objectName="sub")
        self.plan_btn = QPushButton("Update suggestions", objectName="main", clicked=self.update_suggestions)
        self.plan_btn.setToolTip("Look through the player database in your latest save again")
        line.addWidget(self.plan_from, 1)
        line.addWidget(self.plan_btn)
        fresh.setLayout(line)
        top_, line = QWidget(), QHBoxLayout()
        line.setContentsMargins(0, 0, 2, 0)
        self.build_btn = QPushButton("Formations", objectName="filter", checkable=True, clicked=self.open_builder)
        self.build_btn.setToolTip("Try other formations with your players")
        self.against.setWordWrap(True)  # so a long name never decides how narrow the window can be
        line.addWidget(self.against, 1)
        self.check_btn = QPushButton("Tactic check", objectName="filter", checkable=True, clicked=self.open_check)
        self.check_btn.setToolTip("Which style and instructions suit your players")
        line.addWidget(self.check_btn)
        line.addWidget(self.build_btn)
        top_.setLayout(line)
        self.coming_row, line = QWidget(), QHBoxLayout()
        line.setContentsMargins(2, 0, 2, 0)
        self.coming_btns = QButtonGroup(self)
        for i in range(rotation.AHEAD):
            b = QPushButton(objectName="filter", checkable=True, checked=not i)
            b.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            self.coming_btns.addButton(b, i)
            line.addWidget(b, 1)
        self.coming_btns.idClicked.connect(self.show_coming)
        self.coming_row.setLayout(line)
        self.side_row, line = QWidget(visible=False), QHBoxLayout()
        line.setContentsMargins(2, 0, 2, 0)
        self.side_btns = QButtonGroup(self)
        for i, (text, tip) in enumerate((("In possession", "Where everyone plays with the ball"), ("Out of possession", "Where the same players stand without the ball"))):
            b = QPushButton(text, objectName="filter", checkable=True, checked=not i, toolTip=tip)
            self.side_btns.addButton(b, i)
            line.addWidget(b, 1)
        self.side_btns.idClicked.connect(lambda i: self.reshape("side:" + ("out" if i else "in")))
        self.side_row.setLayout(line)
        above, line = QWidget(), QHBoxLayout()
        line.setContentsMargins(0, 0, 2, 0)
        self.report_of, self.trend = QLabel(objectName="against"), ui.Trend()
        self.trend.hide()
        self.trend.chosen.connect(lambda i: self.show_match(i))
        self.season_btn = QPushButton("Season trends", objectName="filter", checkable=True, clicked=self.open_season)
        self.season_btn.setToolTip("How the season is going, match by match")
        line.addWidget(self.report_of, 1)
        line.addWidget(self.season_btn)
        above.setLayout(line)
        shown, line = QWidget(), QHBoxLayout()
        line.setContentsMargins(0, 0, 2, 0)
        self.squad_of, self.youth_btn = QLabel("Squad", objectName="against"), QPushButton("Youth watch", objectName="filter", checkable=True, clicked=self.open_youth)
        self.youth_btn.setToolTip("Your players of 21 and under, in every squad")
        line.addWidget(self.squad_of, 1)
        line.addWidget(self.youth_btn)
        shown.setLayout(line)
        self.squad_parts = (filters, tools, self.table)
        self.young_page = ui.page()
        self.young_page.anchorClicked.connect(self.follow)
        self.young_page.hide()
        self.pages = {"next": stack(top_, self.coming_row, self.side_row, self.team, self.xi), "report": stack(above, self.trend, self.results), "training": self.training,
                      "planner": stack(fresh, self.pitch, self.options), "contracts": self.contracts, "squad": stack(shown, filters, tools, self.young_page, self.table)}
        for key, name in (("next", "Next match"), ("report", "Report"), ("training", "Training"), ("planner", "Planner"), ("contracts", "Contracts"), ("squad", "Squad")):
            self.tabs.addTab(self.pages[key], name)
        self.news, line = QFrame(objectName="update", visible=False), QHBoxLayout()  # a newer version, in words nobody can miss
        line.setContentsMargins(12, 8, 8, 8)
        self.news_text = QLabel(wordWrap=True, textFormat=Qt.RichText)
        self.news_btn = QPushButton("Install and restart", objectName="main", clicked=self.install_update)
        self.later_btn = QPushButton("Later", clicked=self.put_off)
        self.later_btn.setToolTip("Hides this until you next start the assistant. The Update button at the top stays")
        line.addWidget(self.news_text, 1)
        line.addWidget(self.later_btn)
        line.addWidget(self.news_btn)
        self.news.setLayout(line)
        box.addWidget(self.news)
        self.live_box = QLabel(objectName="live", wordWrap=True, visible=False, textFormat=Qt.RichText)
        box.addWidget(self.live_box)
        self.body = QBoxLayout(QBoxLayout.TopToBottom)
        self.body.setSpacing(10)
        self.body.addWidget(self.tabs, 3)
        self.body.addWidget(self.card, 2)
        box.addLayout(self.body, 1)
        self.arrange(False)

        foot = QHBoxLayout()
        self.status = QLabel(objectName="status")
        self.status.setWordWrap(True)
        foot.addWidget(self.status, 1)
        foot.addWidget(QSizeGrip(self), 0, Qt.AlignBottom)
        box.addLayout(foot)
        ui.set_scale(1.0)
        self.resize(540, 800)
        self.apply_look()
        self.saving = QTimer(self, interval=800, singleShot=True, timeout=self.remember_place)
        self.restore_place()
        self.last_save = self.seen_save = None
        self.reload()
        if self.options_set["strip"]:
            self.shrink(True)

    # window
    def mousePressEvent(self, e):
        self.drag = e.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, e):
        if self.drag and e.buttons() & Qt.LeftButton:
            self.move(e.globalPosition().toPoint() - self.drag)

    def arrange(self, wide):
        """Narrow: Today is the first tab and the player card opens underneath. Wide: Today, the pages and the card sit side by side."""
        if wide == self.wide:
            return
        self.wide = wide
        if wide:
            self.tabs.removeTab(self.tabs.indexOf(self.today))
            self.body.insertWidget(0, self.today, 2)
            self.today.show()
        else:
            self.body.removeWidget(self.today)
            self.tabs.insertTab(0, self.today, "Today")
            self.tabs.setCurrentIndex(0)
        self.pages["today"] = self.today
        self.body.setDirection(QBoxLayout.LeftToRight if wide else QBoxLayout.TopToBottom)

    def mouseDoubleClickEvent(self, e):
        if self.compact:
            self.shrink(False)

    def shrink(self, on):
        """Between the whole window and the slim strip. Each remembers its own place."""
        if on == self.compact:
            return
        self.drag = None
        self.saving.stop()
        if on:
            self.full = self.geometry()
            self.options_set["place"] = [self.x(), self.y(), self.width(), self.height()]
        else:
            self.options_set["strip_place"] = [self.x(), self.y(), self.width()]
        self.compact = self.options_set["strip"] = on
        settings.save(self.store.folder, self.options_set)
        self.root.setVisible(not on)
        self.slim.setVisible(on)
        if on:
            self.fill_strip()
            self.fit_strip()
        else:
            self.setMinimumHeight(0)
            self.setMaximumHeight(16777215)
            self.layout().activate()
            self.setGeometry(self.full)
            self.arrange(self.width() >= 1050 * ui.SCALE)

    def fit_strip(self):
        """Put the strip where it was last, or across the top of the screen the window is on."""
        at, h = self.options_set["strip_place"], self.slim.sizeHint().height()
        self.layout().activate()
        self.setFixedHeight(h)
        if at and any(s.availableGeometry().contains(at[0] + at[2] // 2, at[1] + h // 2) for s in QApplication.screens()):
            self.setGeometry(at[0], at[1], at[2], h)
        else:
            room = (QApplication.screenAt(self.full.center()) or QApplication.primaryScreen()).availableGeometry()
            w = min(round(slim.WIDTH * ui.SCALE), room.width() - 40)
            self.setGeometry(room.x() + (room.width() - w) // 2, room.y() + 8, w, h)

    def fill_strip(self):
        if self.live:
            self.slim.fill(*live.title(self.live), [t | {"key": "", "go": "go:next"} for t in self.tips] or [{"key": "", "title": "No change needed yet", "why": "", "go": "go:next", "colour": ui.MUTED}])
            return
        coming, now = self.coming() if self.store.save_detail() else [], self.clock_date or self.game_date
        names = [p["name"] for p in (*self.players, *self.young.values())] + [t["name"] for n in self.plan for t in n["signings"] + n["loans"]]
        items = []
        for t in self.todo[:slim.SHOWN]:  # surnames are enough here, and leave room for the rest
            title = t["title"]
            for name in names:
                title = title.replace(name, name.split()[-1])
            items.append(t | {"title": title})
        if self.waiting:
            missing = report.names(f["opponent"] for f in self.waiting)
            items.insert(0, {"key": "", "title": f"Save in FM27 to bring in {missing}", "why": "The rest is from before that match.", "go": "go:today", "colour": ui.FAIR})
        if self.new_version and self.new_version != self.later:
            items.insert(0, {"key": "", "title": f"Install update {self.new_version.lstrip('v')}", "why": "A new version of the assistant is ready. Click to see how to install it.", "go": "go:today", "colour": ui.ACCENT})
        if coming:
            days = (when(coming[0]["date"]) - when(now)).days
            self.slim.fill(f"{coming[0]['opponent']} ({'H' if coming[0]['home'] else 'A'})", "today" if days == 0 else "tomorrow" if days == 1 else f"in {days} days", items)
        else:
            self.slim.fill("No match scheduled", "", items)

    def open_from_strip(self, go):
        self.shrink(False)
        self.follow(QUrl(go))

    def done_from_strip(self, key):
        i = next((i for i, t in enumerate(self.todo) if t["key"] == key), None)
        if i is not None:
            self.follow(QUrl(f"done:{i}"))

    def resizeEvent(self, e):
        if not self.compact:
            self.arrange(self.width() >= 1050 * ui.SCALE)
        self.saving.start() if hasattr(self, "saving") else None

    def moveEvent(self, e):
        self.saving.start() if hasattr(self, "saving") else None

    def remember_place(self):
        if self.isVisible() and not self.isMinimized():
            if self.compact:
                self.options_set["strip_place"] = [self.x(), self.y(), self.width()]
            else:
                self.options_set["place"] = [self.x(), self.y(), self.width(), self.height()]
            settings.save(self.store.folder, self.options_set)

    def restore_place(self):
        """Open where it was last time, unless that screen has gone."""
        at = self.options_set["place"]
        if at and any(s.availableGeometry().contains(at[0] + at[2] // 2, at[1] + 20) for s in QApplication.screens()):
            self.setGeometry(*at)

    def other_screen(self):
        """To the next screen, opened out to show everything at once. Back on the main screen it is small again."""
        screens = QApplication.screens()
        to = screens[(screens.index(self.screen()) + 1) % len(screens)]
        room = to.availableGeometry()
        w, h = (540, 800) if to == QApplication.primaryScreen() else (min(1500, room.width() - 60), min(1000, room.height() - 60))
        w = min(round(w * ui.SCALE), room.width())
        self.setGeometry(room.x() + (room.width() - w) // 2, room.y() + (room.height() - h) // 2, w, h)

    def toggle(self):
        if self.isVisible() and not self.isMinimized():
            self.showMinimized()
        else:
            self.bring_back()

    def bring_back(self):
        self.setWindowState(self.windowState() & ~Qt.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, e):
        """Closed from the taskbar."""
        super().closeEvent(e)
        QApplication.quit()

    def say(self, text):
        self.status.setText(text)
        if self.compact:
            self.slim.tell(text)

    # settings
    def apply_look(self):
        self.resize(round(self.width() * self.options_set["text"] / ui.SCALE), self.height())  # bigger text needs a wider window
        ui.set_scale(self.options_set["text"])
        ui.set_theme(self.options_set["theme"])
        self.setStyleSheet(ui.scaled(ui.style()))
        self.table.verticalHeader().setDefaultSectionSize(round(31 * ui.SCALE))
        self.setWindowOpacity(self.options_set["opacity"])
        flags = FRAME | Qt.WindowStaysOnTopHint if self.options_set["on_top"] else FRAME
        if self.windowFlags() != flags:
            showing = self.isVisible()
            self.setWindowFlags(flags)
            self.setVisible(showing)

    def open_settings(self):
        self.settings = settings.Window(self, self.options_set, update.VERSION, saves.reader_version())
        self.settings.setStyleSheet(ui.scaled(ui.style()))
        self.settings.saved.connect(self.settings_saved)
        self.settings.preview.connect(self.preview_theme)
        self.settings.rejected.connect(lambda: self.preview_theme(self.options_set["theme"]))
        self.settings.update_reader.connect(self.update_reader)
        self.settings.update_app.connect(self.update_app)
        self.settings.open()

    def preview_theme(self, name):
        """Show a skin straight away. Only saving the settings keeps it."""
        if ui.THEMES[name]["BACK"] == ui.BACK:
            return
        ui.set_theme(name)
        for w in (self, self.settings):
            w.setStyleSheet(ui.scaled(ui.style()))
        self.reload()

    def settings_saved(self, new):
        old, new = self.options_set, self.options_set | new
        self.options_set = new
        settings.save(self.store.folder, new)
        self.apply_look()
        self.reload()
        self.say("Settings saved.")
        if any(old[k] != new[k] for k in ("budget", "wage_room")):  # who is affordable is worked out while reading the save
            if self.import_btn.isEnabled():
                self.import_save()
            else:  # one is already running with the old limits: have the watcher import again after it
                self.last_save = None

    def update_reader(self):
        if not self.import_btn.isEnabled():
            self.settings.reader.setText("Wait for the save import to finish, then try again.")
            return
        self.import_btn.setEnabled(False)  # nothing may read a save while the reader is being replaced
        self.settings.check.setEnabled(False)
        self.settings.reader.setText("Checking…")
        found = saves.newest(getattr(self, "save_folder", None))
        self.start(lambda: saves.update_reader(found and found[0]), self.reader_checked, self.reader_checked)

    def reader_checked(self, message):
        self.import_btn.setEnabled(True)
        self.say(message)
        self.settings.reader.setText(message)
        self.settings.reader.setWordWrap(True)
        self.settings.check.setEnabled(True)
        if message.startswith("Updated"):
            self.import_save()

    def update_app(self):
        if self.new_version:
            self.install_update()
            return
        self.settings.app_btn.setEnabled(False)
        self.settings.app.setText("Checking…")
        self.start(update.latest, self.app_checked, self.app_problem)

    def app_checked(self, version):
        """version: the newer one, or None. Also runs once by itself at startup, before Settings has ever been opened."""
        self.new_version = version
        self.fill_strip()
        self.news.setVisible(bool(version) and version != self.later)
        if version:
            self.tell_news(f"Version {version.lstrip('v')} of the assistant is ready to install",
                           f"You have {update.VERSION}. Click <b>Install and restart</b>. It takes about a minute, and your squad, history and settings stay as they are.")
        self.update_btn.setVisible(bool(version))
        if hasattr(self, "settings"):
            self.settings.app_btn.setEnabled(True)
            self.settings.app.setText(f"Version {version} is available" if version else f"You have the newest version ({update.VERSION}).")
            self.settings.app_btn.setText("Install it" if version else "Check for an update")

    def tell_news(self, title, text):
        self.news_text.setText(f"<b style='color:{ui.ACCENT}'>{title}</b><br>{text}")

    def put_off(self):
        self.later = self.new_version
        self.news.hide()
        self.fill_strip()

    def app_problem(self, msg):
        self.say(msg)
        for b in (self.update_btn, self.news_btn, self.later_btn):
            b.setEnabled(True)
        if self.new_version:
            self.tell_news("The update wasn't installed", html.escape(msg) + " Your current version still works.")
        if hasattr(self, "settings"):
            self.settings.app.setText(msg)
            self.settings.app_btn.setEnabled(True)

    def install_update(self):
        if not self.import_btn.isEnabled():
            self.say("Wait for the save import to finish, then try again.")
            self.tell_news("Your save is still being imported", "Wait a few seconds for it to finish, then click <b>Install and restart</b> again.")
            self.news.show()
            return
        for b in (self.update_btn, self.news_btn, self.later_btn):
            b.setEnabled(False)
        self.say("Installing the update…")
        self.tell_news(f"Installing version {self.new_version.lstrip('v')}…", "Downloading and checking it. The assistant closes and opens again by itself.")
        self.news.show()
        self.start(lambda: update.install(self.new_version), self.updated, self.app_problem)

    def updated(self, version):
        self.say(f"Updated to {version}. Restarting…")
        self.remember_place()
        if self.only:
            self.only.release()
        update.restart()
        QApplication.quit()

    def watch_versions(self):
        """Look for a newer version now, and every few hours for anyone who leaves the assistant open."""
        look = lambda: self.new_version or self.start(update.latest, lambda v: v and self.app_checked(v), lambda _msg: None)
        self.version_timer = QTimer(self, interval=4 * 3600 * 1000, timeout=look)
        self.version_timer.start()
        look()

    # FM27's own date, read from its top bar between saves
    def watch_clock(self):
        self.clock_timer = QTimer(self, interval=CALM, timeout=self.look)
        self.clock_timer.start()

    def look(self):
        if self.looking or not self.options_set["clock"] or not self.players:
            return
        self.looking, due, playing = True, bool(self.due), bool(self.options_set["live"] and self.today_match())

        def grab():
            try:
                part = .22 if due else .045
                img = capture.grab(part)[0]
            except capture.CaptureError:  # FM27 is closed or minimised
                return None, None, None
            return reader.clock(img, part), reader.banner(img, part) if due else None, live.bar(img, part) if playing else None
        self.start(grab, self.looked, self.look_failed)

    def look_failed(self, _msg):
        self.looking = False

    def looked(self, seen):
        """Read something only once it has changed and then stayed still: the date, or the score if a match report is due."""
        strip, banner, score = seen
        self.looking = False
        if self.watch_match(score):
            return
        same = lambda a, b: a is not None and b is not None and a.shape == b.shape and np.count_nonzero(cv2.absdiff(a, b) > 60) < 15
        still, self.strip = same(strip, self.strip), strip
        paused, self.banner = same(banner, self.banner), banner
        if strip is None:
            return
        if still and not same(strip, self.strip_read):
            self.strip_read, self.looking = strip, True
            self.unload.start()
            self.start(lambda: TEXT.ask("read_clock", strip), self.clock_read, self.look_failed)
        elif (self.due and paused and not same(banner, self.banner_read) and self.tries.get(self.due["date"], 0) < 12
                and monotonic() >= self.rest_until):
            self.banner_read, self.looking = banner, True
            self.unload.start()

            def read():
                if not TEXT.ask("has_score", banner):
                    return None
                img, build = capture.grab()
                return img, build, TEXT.ask("read_other", img)
            self.start(read, self.match_seen, self.look_failed)

    # the match being played
    def today_match(self):
        """The match to be played on the day FM27 shows, if there is one."""
        f = self.due or next(iter(self.coming()), None)
        return f if f and when(f["date"]) <= when(self.clock_date or self.game_date) else None

    def watch_match(self, score):
        """Follow the clock and score while a match is on. -> True if that is what this look was for"""
        now = monotonic()
        if self.live and now - self.live_seen_at > GONE:
            self.end_live()
        if score is None or not self.today_match():
            return False
        if self.bar_seen is not None and self.bar_seen.shape == score.shape and np.count_nonzero(cv2.absdiff(self.bar_seen, score) > 60) < 15:
            if self.on_match:  # paused
                self.live_seen_at = now
            return self.on_match
        if self.live and now < self.live_at:
            return True
        self.bar_seen = score
        self.looking = True
        self.unload.start()
        search = self.searches < 6

        def read():
            if not TEXT.ask("read_bar", score):
                return None
            return TEXT.ask("read_live", capture.grab()[0], search)
        self.start(read, self.live_read, self.look_failed)
        return True

    def live_read(self, now):
        self.looking, self.on_match = False, bool(now)
        f = self.today_match()
        if not now or not f:
            return
        self.live_at, self.live_seen_at, before = monotonic() + LIVE, monotonic(), self.live
        self.searches = 6 if now["stats"] else self.searches + bool(now["squad"])
        now = live.keep(now, before)
        self.live, was = now, [t["title"] for t in self.tips]
        if hasattr(self, "clock_timer"):
            self.clock_timer.setInterval(ALERT)
        self.tips = live.advise(now, f["home"], [*self.players, *self.young.values()])
        self.live_box.setText(live.section(now, self.tips))
        self.live_box.show()
        if self.compact:
            self.fill_strip()
        if self.tips and self.tips[0]["title"] not in was:
            self.say(f"{now['minute']}': {self.tips[0]['title']}. {self.tips[0]['why']}")

    def end_live(self):
        self.live, self.bar_seen, self.searches, self.tips, self.on_match = None, None, 0, [], False
        self.live_box.hide()
        if self.compact:
            self.fill_strip()

    def match_seen(self, result):
        """A page with a big score was open while a report was due. Use it only if it is that match, and finished."""
        self.looking = False
        f = self.due
        if not result or not f:
            return
        self.tries[f["date"]] = self.tries.get(f["date"], 0) + 1
        self.rest_until = monotonic() + REST
        img, build, page = result
        m = page["detail"] if page["kind"] == "match" else None
        if not m or m["date"] not in (None, f["date"]) or len(m["stats"]) < 5:
            return
        them = m["away" if f["home"] else "home"]
        if SequenceMatcher(None, them.lower(), f["opponent"].lower()).ratio() < .6:
            return
        run = [v or 0 for v in m["stats"].get("distance", (0, 0))]
        if when(self.clock_date) <= when(f["date"]) and min(run) < 95:  # still match day, and too little running for a full match
            return
        m["date"] = f["date"]
        self.match_scanned(self.store.add_scan(img, "match", page["game_date"], build, words=page["words"], detail=m), m, "home" if f["home"] else "away")
        if self.store.matches()[0]["date"] == f["date"]:
            self.say(f"Read your match against {f['opponent']} from FM27. Save when you can, to bring in the rest.")

    def clock_read(self, date):
        self.looking = False
        saved = self.store.latest_save()[1]
        if not date or not saved or not 0 <= (when(date) - when(saved)).days <= 45:  # misread, or a different career is open
            return
        old, self.clock_date = self.clock_date, date
        if date != old:
            waiting = len(self.waiting)
            self.reload()
            if len(self.waiting) > waiting:
                self.say(f"You've played {self.waiting[-1]['opponent']}. Save in FM27 to bring in the result.")

    def start(self, fn, done, failed):
        job = Job(fn)
        self.jobs.add(job)
        job.done.connect(done)
        job.failed.connect(failed)
        job.finished.connect(self.forget_job)
        job.start()

    def finish(self, wait=1500):
        """Give running work a moment to end as the app closes. -> whether all of it did"""
        until = monotonic() + wait / 1000
        return all([job.wait(max(1, int((until - monotonic()) * 1000))) for job in list(self.jobs)])

    def forget_job(self):
        """Let go of a finished job and everything it held. Qt would otherwise keep each one, with its picture of the screen, until the app closes."""
        job = self.sender()
        self.jobs.discard(job)
        job.fn = None
        job.deleteLater()

    # save import
    def watch(self, folder=None):
        """Import whenever a save finishes writing (unchanged between two looks)."""
        self.save_folder = folder
        self.timer = QTimer(self, interval=1000, timeout=self.check_save)
        self.timer.start()

    def check_save(self):
        found = saves.newest(self.save_folder)
        if found and found == self.seen_save and found != self.last_save and not saves.writing(found[0]):
            self.import_save(found)
        self.seen_save = found

    def import_save(self, found=None, manual=False):
        if not self.import_btn.isEnabled():
            return
        found = found or saves.newest(getattr(self, "save_folder", None))
        if not found:
            self.say("No FM27 saves found in your Documents folder.")
            return
        self.last_save = found
        self.import_btn.setEnabled(False)
        self.say(f"Importing {found[0].stem}…")
        limits = {k: self.options_set[k] for k in ("budget", "wage_room")}
        self.start(lambda: (found[0], saves.read(found[0], getattr(self, "snapshots", None), limits,
                                                         early=lambda data: self.arrived.emit((found[0], data)))), self.imported, self.import_failed)

    def update_suggestions(self):
        """Import a newer save if there is one. Otherwise work the suggestions out again, and say why nothing newer can appear."""
        found = saves.newest(getattr(self, "save_folder", None))
        if not self.import_btn.isEnabled():
            self.say("Already reading your save. The suggestions will update in a few seconds.")
        elif found and found != self.last_save:
            self.import_save(found)
        else:
            self.reload()
            self.say(f"Suggestions match your {self.game_date} save. Save in FM27 to bring in anything newer." if self.game_date else
                     "Import a save first.")

    def results_in(self, result):
        """The club and its results are read: show them now. The player database follows a few seconds later."""
        path, data = result
        self.build_before = self.store.last_build()
        if self.show_results(path, data):
            self.say(f"New result against {self.store.matches()[0]['opponent']}. Still reading the player database…")

    def show_results(self, path, data):
        """-> True if a match has been played since the last import, in which case its report is now open"""
        last, self.pay = self.store.matches()[:1], {}
        self.store.import_save(data, saves.career(path))
        if data.get("market"):
            self.store.save_market(saves.career(path), data["market"])
        self.reload()
        now = self.store.matches()[:1]
        played = bool(now) and (not last or now[0]["date"] != last[0]["date"])
        if played:
            self.match_at, self.season = 0, False
            self.refresh_matches()
            self.go("report")
        return played

    def import_failed(self, msg):
        self.import_btn.setEnabled(True)
        self.say(msg)

    def imported(self, result):
        path, data = result
        self.import_btn.setEnabled(True)
        before, self.build_before = self.build_before or self.store.last_build(), None
        played = self.show_results(path, data)
        size, problems, build = len(data["players"]), data.get("problems"), data["build"]
        del data, result
        if played:
            self.say(f"New result against {self.store.matches()[0]['opponent']}. The report, next match and training pages are up to date.")
        else:
            self.say(f"Up to date with your {self.game_date} save ({size} players).")
        if problems:
            self.say(f"Imported, but couldn't read: {', '.join(problems)}. FM27 may have updated. Open Settings to check for a save reader update.")
        elif before and before != build:
            self.say(f"FM27 has updated to {build.split('+')[0]}. Your save still reads normally.")
        if self.model_path.is_relative_to(DATA):
            self.start(saves.retrain_if_due, self.retrained, self.say)

    def retrained(self, trained):
        if trained:
            self.pay = {}
            self.reload()
            self.say("Retrained the rating model on your latest save.")

    def reload(self):
        """Rebuild every page from the latest save. The player database is read, used and dropped again."""
        picker.use_model(self.model_path)
        career, date, players, detail = self.store.latest_save()
        db = self.store.market() if players else None
        mine, self.shapes = self.options_set["formation"], None
        self.saved_pairs = (detail.get("tactic") or {}).get("shapes")
        picker.CHOSEN = None
        if mine and mine["career"] == career and players and mine["shape"] != formation.tidy(picker.shape_from(players)[0]):
            picker.CHOSEN = mine["shape"]
        self.plan, self.best, self.opponent, self.focus, self.sessions, self.market_facts, self.deals = [], [], None, [], [], None, []
        self.young, self.youth, self.youth_since, self.theirs = {}, [], None, {}  # theirs: {opponent: what to do about their players}
        self.style_check = tactic.check(players, db["rivals"], self.store.tactic()) if db else None
        self.levels, self.league = (picker.league_levels(db["rivals"]), today.league_attributes(db["rivals"])) if db else (None, {})
        if self.clock_date and (not date or when(self.clock_date) < when(date)):
            self.clock_date = None
        done = {m["date"] for m in self.store.matches()}
        gone = lambda d: d in done or bool(self.clock_date) and when(d) < when(self.clock_date)
        due = [f for f in detail.get("fixtures", []) if f["date"] not in done and self.clock_date and when(f["date"]) <= when(self.clock_date)]
        self.due = due[-1] if due else None
        if hasattr(self, "clock_timer"):
            self.clock_timer.setInterval(ALERT if self.due else CALM)
        self.waiting = [f for f in detail.get("fixtures", []) if f["date"] not in done and gone(f["date"])]
        if db:
            shape, ms = picker.shape_from(players)[0], self.store.matches()
            try:
                self.marks, own = self.store.marks(), {p["uid"] for p in players if p.get("uid")}
                on, s = {t["uid"]: t for t in db["targets"]}, self.options_set
                for uid, m in self.marks.items():
                    m["deal"] = {k: on[uid][k] for k in ("fee", "wage")} if uid in on and uid not in own else None
                    m["now"] = "signed" if uid in own else "available" if uid in on else "gone"
                now = when(self.clock_date or date)
                self.waits = {u: m for u, m in self.marks.items() if m["status"] in today.REFUSED and when(m["until"]) > now and u not in own}
                self.retry = {u: m for u, m in self.marks.items() if m["status"] in today.REFUSED and u not in self.waits and u in on}
                self.bids = {int(u): s for u, s in db.get("bids", {}).items()}
                self.plan = market.suggest(players, db, shape, loans=2 if s["loans"] else 0, ages=(s["min_age"], s["max_age"]),
                                           skip={u for u, m in self.marks.items() if m["status"] == "out"} | self.waits.keys())
            except ValueError as e:
                self.say(str(e))
            self.best = [p["name"] for n in self.plan for p in n["depth"] if p["first"]]
            known = {t["uid"]: t for t in db["targets"]}
            for t in (t for n in self.plan for t in n["signings"] + n["loans"]):  # for comparing them with your players
                t |= {k: known[t["uid"]][k] for k in ("attrs", "familiarity")}
            new = self.store.new_targets(career, date, [t["uid"] for n in self.plan for t in n["signings"] + n["loans"]])
            for t in (t for n in self.plan for t in n["signings"] + n["loans"]):
                t["new"] = t["uid"] in new
            lineup = []
            try:
                lineup = picker.advise([dict(p) for p in players], date, None, ms)["lineup"]
            except ValueError:
                pass
            self.focus, self.sessions = coach.focus(players, db, lineup), coach.sessions(ms, detail, self.clock_date or date)
            self.deals = contracts.advice(players, db["rivals"], shape, self.levels, when(self.clock_date or date).date(), self.decisions(self.clock_date or date), self.pay)
            found = db.get("youth")
            if found:
                self.youth = youth.advice(found, players, db["rivals"], shape, self.levels, when(self.clock_date or date).date())
                self.youth_since = found["since"]
                self.young = {p["uid"]: p | {"mor": (p["morale"] or 0) / 20, "deal": (p["deal"] or {}) | {"loan_from": None}} for p in found["players"]}
            them = db.get("opponent")
            if them:
                self.opponent = {k: them[k] for k in ("name", "date", "home", "results")} | {"read": coach.read_opponent(players, db)}
            known = {}
            for p in db["rivals"]:
                known.setdefault(p["club"], []).append(p)
            if them:
                known[them["name"]] = them["players"]
            for f in detail.get("fixtures", []):
                squad = known.get(f["opponent"])
                if squad:
                    self.theirs[f["opponent"]] = {"do": opposition.read(squad, db["rivals"]), "air": setpieces.air(opposition.regulars(squad))}
            self.market_facts = {"n": len(db["targets"]), "budget": db["budget"], "wage_room": db["wage_room"], "date": date}
            if them and gone(them["date"]):  # played since this save
                nxt = next((f for f in detail["fixtures"] if not gone(f["date"])), None)
                self.opponent = {**nxt, "name": nxt["opponent"], "results": [], "read": None} if nxt else None
            del db
        scorecard.record(self.store, self.model_path)
        self.load_latest()
        self.show_position(self.position if any(n["slot"] == self.position for n in self.plan) else self.plan[0]["slot"] if self.plan else None)
        self.plan_from.setText(f"From your {date} save" if date else "")
        self.sub.setText(f"{detail['club']}, {self.clock_date or date}" if detail else "")
        self.contracts.setHtml(ui.build(contracts.page(self.deals, (self.market_facts or {}).get("wage_room", 0), self.more)))
        self.young_page.setHtml(ui.build(youth.page(self.youth, self.youth_since, self.more)))
        self.refresh_today()
        self.draw_card()
        gc.collect()

    def free_reader(self):
        if not TEXT.close():  # busy reading
            self.unload.start()

    # links
    def go(self, page):
        self.tabs.setCurrentWidget(self.pages[page])  # when wide, Today is always in view and this does nothing for it

    def who(self, name):
        """A player's name that opens his card, if we have his details."""
        uid = self.uids.get(name)
        return f"<b>{link(name, f'player:{uid}', ui.TEXT)}</b>" if uid else f"<b>{ui.esc(name)}</b>"

    def more(self, key, title, parts):
        """Detail that stays folded away until asked for. key: page.name"""
        on = key in self.opened
        return ["<p style='margin:8px 2px 6px 2px'>" + link(("Hide " if on else "Show ") + title, f"more:{key}") + "</p>", *(parts if on else [])]

    def follow(self, url):
        kind, _, rest = url.toString().partition(":")
        page = self.sender()
        bar = page.verticalScrollBar() if isinstance(page, QTextBrowser) else None
        at = bar.value() if bar else 0
        if kind == "go":
            if rest == "next" and self.draft:
                self.open_builder(False)  # the advice is about the team, not the formation being tried
            if rest == "next" and self.checking:
                self.open_check(False)
            if rest in ("report", "season") and self.season != (rest == "season"):
                self.open_season(rest == "season")
            if rest == "youth":
                self.open_youth(True)
            if rest == "next" and self.ahead:
                self.show_coming(0)
            rest = {"season": "report", "youth": "squad"}.get(rest, rest)
            self.go(rest)
        elif kind == "pos":
            self.go("planner")
            self.show_position(rest)
        elif kind == "player":
            self.show_card(int(rest))
        elif kind in ("rest", "rested"):
            p = next(p for p in self.players if p.get("uid") == int(rest))
            self.set_rest([p["name"]] if kind == "rest" else [], [p["name"]] if kind == "rested" else [])
            p = self.person(int(rest))
            self.say(f"{p['name']} is marked as needing rest until {p['rest_until']}." if kind == "rest" else f"{p['name']} can start again.")
        elif kind == "tactic":
            self.style_at = rest
            self.show_team(self.spot)
        elif kind == "match":
            self.show_match(int(rest))
            return
        elif kind == "trend":
            if rest == "friendlies":
                self.friendlies = not self.friendlies
            else:
                self.measure = rest
            self.refresh_matches()
        elif kind == "try":
            self.try_player(rest)
        elif kind == "undo":
            self.try_player(None, rest)
        elif kind == "shape":
            self.reshape(rest)
        elif kind == "close":
            self.show_card(None)
        elif kind == "versus":
            self.versus(rest)
        elif kind == "more":
            self.opened ^= {rest}
            {"card": self.draw_card, "next": lambda: self.show_team(self.spot), "report": self.refresh_matches, "training": self.refresh_training, "contracts": self.reload,
             "youth": lambda: self.young_page.setHtml(ui.build(youth.page(self.youth, self.youth_since, self.more))),
             "planner": lambda: self.show_position(self.position)}[rest.split(".")[0]]()
        elif kind in ("done", "ignore"):
            t = self.todo[int(rest)]
            self.store.settle(t["key"], kind, self.clock_date or self.game_date)
            if t["key"].startswith("deal|"):
                self.reload()  # it is on the Contracts page too
            self.refresh_today()
            self.say("Marked as done." if kind == "done" else "You won't see that again unless you bring it back.")
        elif kind == "deal":
            what, uid = rest.split(":")
            self.store.unsettle(f"deal|{uid}") if what == "undo" else self.store.settle(f"deal|{uid}", what, self.clock_date or self.game_date)
            self.reload()
            self.say({"done": "Noted. It comes back in about four weeks.", "ignore": "Noted. You'll find him under Not keeping.", "undo": "Back in the list."}[what])
        elif kind == "unhide":
            self.store.settle(None, None, None)
            self.refresh_today()
        else:
            self.planner_link(kind, rest)
        if bar and kind in ("more", "done", "ignore", "short", "out", "forget", "restore", "contract", "club", "wait", "again", "deal", "trend", "tactic") or bar and url.toString().startswith("shape:move"):
            bar.setValue(at)

    # today
    def misfits(self, xi=None):
        """Players far from what the tactic asks for, in the team picked in FM27 or the one given. xi: [(slot, name)]"""
        by, off = {p["name"]: p for p in self.players}, self.barred()
        if xi is None:
            xi = [(by[n]["picked"], n) for n in picker.started(self.players)]
        return tactic.clashes(self.style_check, [(s, by[n]) for s, n in xi if n in by], [p for n, p in by.items() if n not in off])

    def refresh_today(self):
        date, detail = self.store.latest_save()[1], self.store.save_detail()
        if not detail:
            self.today.setHtml(para("") + para("Save your game in FM27 and your to-do list appears here."))
            self.fill_strip()
            return
        o, now = self.opponent, self.clock_date or date
        out = [lead(f"{o['name']} {'at home' if o['home'] else 'away'}, {o['date']}" if o else "No match scheduled")]
        if self.waiting:
            out += [head("Save your game"), para(f"You've played {report.names(f['opponent'] for f in self.waiting)} since your last save. "
                                                 "Save in FM27 and the result comes in by itself. For just the report, leave the match page open in FM27 for about 30 seconds.")]
        everything = today.advice(self.changes, o, self.sessions, self.notes, self.plan, self.marks, self.retry.items(), self.deals, self.rotation, self.youth, self.misfits())
        off = today.hidden(self.store.settled(), lambda d: (when(now) - when(d)).days)
        self.todo = [t for t in everything if t["key"] not in off]
        out += [head("What to do now"), today.rows(self.todo[:6]) if self.todo else para("Nothing needs changing. Save after your next match for new advice.")]
        if len(self.todo) < len(everything):
            out.append("<p>" + muted(f"{len(everything) - len(self.todo)} done or ignored.") + " " + link("Bring them back", "unhide:") + "</p>")
        out += [head("At a glance"), grid([(muted(a), b) for a, b in self.glance(detail, now)], None, (), (140, None)),
                note(f"From your save on {date}." + (f" FM27 is now at {now}, so the rest updates when you save." if now != date else ""))]
        self.today.setHtml(ui.build(out))
        self.fill_strip()

    def glance(self, detail, now):
        """At a glance. Whatever the clock has overtaken says so, rather than showing the old answer."""
        ms, coming, facts = self.store.matches(), self.coming(), []
        also = lambda text: "&nbsp;&nbsp;" + muted(text) if text else ""
        span = lambda text: f"<span>{text}</span>"
        missing = [f["opponent"] for f in self.waiting]
        if coming:
            days = (when(coming[0]["date"]) - when(now)).days
            facts.append(("Next match", span(link(coming[0]["opponent"], "go:next", ui.TEXT) + "&nbsp;&nbsp;" + ("today" if days == 0 else "tomorrow" if days == 1 else f"in {days} days")
                                             + also(rotation.load(coming, now)))))
        if missing:
            facts.append(("Last result", span(link(missing[-1], "go:report", ui.TEXT) + also("waiting for your save"))))
        elif ms:
            facts.append(("Last result", span(link(f"{ms[0]['opponent']} {ms[0]['score'][0]}–{ms[0]['score'][1]}", "go:report", ui.TEXT) + also(ms[0]["date"][:-5] if ms[0]["date"] else ""))))
        if ms:
            facts.append(("Form", span("&nbsp;".join(ui.form(ms[:6])) + also("newest first" + (f", without {missing[-1]}" if missing else "")))))
        table = detail.get("standing")
        if table and table["played"]:
            facts.append(("League", span(link(f"{ui.nth(table['position'])} of {table['of']}", "go:season", ui.TEXT) + also(
                f"{table['points']} point{'s' if table['points'] != 1 else ''} from {table['played']} match{'es' if table['played'] != 1 else ''}"))))
        squad = [p for p in self.players if p.get("senior") and p.get("attrs")]
        if squad:
            out = [self.who(p["name"]) for p in squad if not picker.available(p)]
            facts.append(("Available", span(f"{len(squad) - len(out)} of {len(squad)}" + (also("without") + " " + ", ".join(out[:3]) + also(f"and {len(out) - 3} more" if len(out) > 3 else "") if out else ""))))
        if self.plan:
            for label, n in (("Weakest position", self.plan[0]), ("Strongest position", self.plan[-1])):
                facts.append((label, span(link(n["slot"], f"pos:{n['slot']}", ui.TEXT) + also(f"{ui.nth(n['rank'])} of {n['of']}"))))
        if self.market_facts:
            facts.append(("To spend", f"£{self.market_facts['budget']:,}, plus £{self.market_facts['wage_room']:,} a week"))
        return facts

    # player card
    def person(self, uid):
        """Anyone we have attributes for: your squad, your youth players and the suggested signings."""
        return next((p for p in self.players if uid and p.get("uid") == uid and p.get("attrs")), None) or self.young.get(uid) \
            or next((t for n in self.plan for t in n["signings"] + n["loans"] if uid and t["uid"] == uid and t.get("attrs")), None)

    def show_card(self, uid):
        """Open a player's card, or put him next to the player already on it if that is what the user is choosing."""
        if self.choosing and uid and uid != self.card_uid and self.person(uid):
            self.rival, self.versus_at = uid, None
        else:
            self.card_uid, self.rival = uid, None
        self.choosing = False
        self.draw_card()
        self.card.verticalScrollBar().setValue(0)

    def set_rest(self, tired, fresh=()):
        """Mark players as needing a rest, or as rested. Names. -> whether anything changed"""
        now, marks, did = self.clock_date or self.game_date, self.store.marks(), False
        for p in self.store.latest_save()[2]:
            marked = marks.get(p["uid"], {}).get("status") == "rest"
            if p["name"] in tired:
                self.store.mark(p["uid"], "rest", {"name": p["name"], "since": now, "until": dated(when(now) + timedelta(days=resting.FOR))})
            elif p["name"] in fresh and marked:
                self.store.mark(p["uid"], None)
            else:
                continue
            did = True
        if did:
            self.load_latest()
            self.refresh_today()
            self.draw_card()
        return did

    def read_tags(self, words):
        """Take FM27's own Rst tags from a scan of its squad list. -> what to tell the user, or ''"""
        tired, fresh = resting.tagged(words, [p["name"] for p in self.players if p.get("attrs")])
        if not tired and not fresh:
            return ""
        self.set_rest(tired, fresh)
        return f"FM27 says {report.names(sorted(tired))} need{'s' if len(tired) == 1 else ''} rest, so the team and substitutes now allow for it." if tired else "Nobody on this list is tagged as needing rest."

    def versus(self, what):
        """A step in a comparison. what: pick (choose who with), at.CODE (the position), or a player"""
        if what == "pick":
            self.choosing, self.rival = True, None
        elif what.startswith("at."):
            self.versus_at = what[3:]
        else:
            self.choosing = True
            self.show_card(int(what))
            return
        self.draw_card()

    def draw_card(self):
        a, b, shape = self.person(self.card_uid), self.person(self.rival), picker.shape_from(self.players)[0] if self.players else ()
        if a and b:
            codes = versus.positions(a, b, shape)
            self.versus_at = self.versus_at if self.versus_at in codes else codes[0]
            self.card.setHtml(versus.page(a, b, self.versus_at, codes, self.levels, self.league, self.store.matches(), self.more))
            self.card.show()
            return
        self.rival = None
        if a and self.choosing:
            code, targets = picker.best_role(a, shape)[0], {t["uid"]: t for n in self.plan for t in n["signings"] + n["loans"] if t.get("attrs")}
            squad = [p for p in self.players if p.get("senior")]
            self.card.setHtml(versus.choose(a, code, versus.suggestions(a, code, squad, self.young.values(), targets.values())))
            self.card.show()
            return
        uid, self.choosing = self.card_uid, False
        p = a if a and "how" not in a else None  # a target has no card of his own
        r = next((r for r in self.youth if r["uid"] == uid), None)
        self.card_uid = uid if p else None
        self.card.setVisible(bool(p))
        if p:
            self.card.setHtml(today.card(p, picker.shape_from(self.players)[0], self.levels, self.league, self.store.matches(), self.moves.get(p["name"]) or r and r["moved"],
                                        next((d for d in self.deals if d["uid"] == uid and d["group"] != "settled"), None)))

    # planner
    def planner_link(self, kind, rest):
        if kind == "compare":  # a suggested signing, with the player being compared if there is one, or with your starter
            n = next(n for n in self.plan if n["slot"] == self.position)
            if not self.choosing:
                self.card_uid, self.choosing = self.uids.get(n["starter_name"]), True
            self.show_card(int(rest))
            a, b = self.person(self.card_uid), self.person(self.rival)
            if a and b and n["code"] in versus.positions(a, b):
                self.versus_at = n["code"]
                self.draw_card()
        elif kind == "restore":
            for uid in [u for u, m in self.marks.items() if m["status"] == "out"]:
                self.store.mark(uid, None)
            self.reload()
        elif kind == "copy":
            uid = int(rest)
            name = next((t["name"] for n in self.plan for t in n["signings"] + n["loans"] if t["uid"] == uid), None) or \
                self.marks.get(uid, {}).get("name") or next((k for k, v in self.uids.items() if v == uid), None)
            if name:
                QApplication.clipboard().setText(name)
                self.say(f"Copied {name}. Paste it into FM27's search.")
        elif kind in today.REFUSED:
            uid, now = int(rest), when(self.clock_date or self.game_date)
            t = next(t for n in self.plan for t in n["signings"] + n["loans"] if t["uid"] == uid)
            until = dated(now + timedelta(days=today.WAIT))
            self.store.mark(uid, kind, {k: t.get(k) for k in ("name", "age", "club", "position")}
                            | {"since": dated(now), "until": until, "short": self.marks.get(uid, {}).get("status") == "short"})
            self.reload()
            self.say(f"{t['name']} set aside until about {until}. The next best option takes his place.")
        elif kind == "wait":
            uid, days = map(int, rest.split(","))
            m = self.marks[uid]
            self.store.mark(uid, m["status"], {k: v for k, v in m.items() if k not in ("status", "now", "deal")} | {"until": dated(when(m["until"]) + timedelta(days=days))})
            self.reload()
        elif kind == "again":
            m = self.marks[int(rest)]
            self.store.mark(int(rest), "short" if m.get("short") else None, {k: m.get(k) for k in ("name", "age", "club", "position")})
            self.reload()
            self.say(f"{m['name']} can be suggested again.")
        elif kind in ("short", "out", "forget"):
            uid = int(rest)
            t = next((t for n in self.plan for t in n["signings"] + n["loans"] if t["uid"] == uid), None) or self.marks.get(uid, {})
            self.store.mark(uid, None if kind == "forget" else kind, {k: t.get(k) for k in ("name", "age", "club", "position")})
            self.reload()
            self.say(f"{t.get('name', 'Player')} " + {"short": "added to your shortlist.", "out": "ruled out. The next best option takes his place.",
                                                      "forget": "removed from your shortlist."}[kind])

    def show_position(self, slot):
        self.position = slot
        self.pitch.setVisible(bool(self.plan))
        self.pitch.show_plan(self.plan, slot)
        n = next((n for n in self.plan if n["slot"] == slot), None)
        if not n:
            self.options.setHtml(para("Save your game in FM27 and your squad plan appears here."))
            return
        f = self.market_facts
        out = [head(n["slot"], f"first choice {ui.nth(n['rank'])} of {n['of']} in your league"),
               para({"none": "No cover: nobody else who knows this position is free to step in.",
                     "weak": "Weak cover: the best alternative is more than a point below your first choice.",
                     "good": f"{n['spare']} player{'s' if n['spare'] != 1 else ''} can step in, the best of them within a point of your first choice or better."}[n["state"]]),
               grid([(self.who(p["name"]) if p["first"] else "<span>" + link(p["name"], f"player:{self.uids.get(p['name'], 0)}", ui.TEXT) + "</span> " + (muted(f"first choice at {p['elsewhere']}") if p["elsewhere"] else ""), p["age"], ui.pill(f"{p['rating']:.1f}", ui.level_grade(p["rating"], (self.levels or {}).get(n["code"]))), "On loan" if p["on_loan"] else p["expires"][3:],
                      link("Copy name", f"copy:{self.uids[p['name']]}") if p["name"] in self.uids else "")
                     for p in n["depth"]] or [("No recognised player", "", "", "", "")], ("Your depth", "Age", "Rating", "Contract", ""), (1, 2, 3, 4), (None, 40, 50, 65, 75))]
        if n["signings"] or n["loans"]:
            out.append(para(("You can spend:", f"£{f['budget']:,} on fees and £{f['wage_room']:,} a week on wages. Players within both come first.")))
        for title, ts in (("Sign", n["signings"]), ("Loan", n["loans"])):
            if ts:
                out.append(head(title))
                out.append(grid([(f"<b>{ui.esc(t['name'])}</b>, {t['age']}" + (f" <span style='color:{ui.ACCENT}'>new</span>" if t["new"] else "")
                                  + (f" <span style='color:{ui.ACCENT}'>{'bid accepted, agree a contract' if self.bids[t['uid']] == 'CONTRACT' else 'bid submitted'}</span>" if t["uid"] in self.bids else "")
                                  + (f"<br><span style='color:{ui.FAIR}'>Time to try again: {today.REFUSED[self.retry[t['uid']]['status']].lower()} on {self.retry[t['uid']]['since']}</span>" if t["uid"] in self.retry else "")
                                  + f"<br>{ui.esc(t['why'][0].upper() + t['why'][1:])}<br>{muted(t['position'] + '. ' + (lambda s: s[0].upper() + s[1:])(', '.join(market.terms(t))))}"
                                  + ("" if t["affordable"] else f"<br><span style='color:{ui.FAIR}'>Over your budget</span>")
                                  + (f"<br><span style='color:{ui.FAIR}'>{ui.esc(market.warning(t))}</span>" if market.warning(t) else "")
                                  + "<br>" + "&nbsp;&nbsp;&nbsp;".join((ui.link("Compare", f"compare:{t['uid']}"), ui.link("Copy name", f"copy:{t['uid']}"),
                                      muted("On your shortlist") if self.marks.get(t["uid"], {}).get("status") == "short" else ui.link("Shortlist", f"short:{t['uid']}"),
                                      ui.link("Rule out", f"out:{t['uid']}", ui.MUTED)))
                                  + "<br>" + muted("Turned down?") + "&nbsp;&nbsp;" + "&nbsp;&nbsp;&nbsp;".join(
                                      [ui.link("Rejected contract", f"contract:{t['uid']}")] + ([] if t["how"] == "free" else
                                       [ui.link("Club won't loan" if t["how"] == "loan" else "Club won't sell", f"club:{t['uid']}")])),
                                  ui.pill(f"{t['rating']:.1f}", ui.level_grade(t["rating"], (self.levels or {}).get(n["code"]))))
                                 for t in ts], None, (1,), (None, 45)))
        if not n["signings"] and not n["loans"]:
            out.append(para("No realistic player in the database would improve this position."))
        short = [(u, m) for u, m in self.marks.items() if m["status"] == "short"]
        if short:
            out += [head("Your shortlist"), grid([(f"<b>{ui.esc(m['name'])}</b>, {m['age']}<br>{muted((m['position'] or '') + '. ' + (m['club'] or 'Free agent'))}",
                                                   f"<span style='color:{ui.GOOD}'>Signed</span>" if m["now"] == "signed" else "Available" if m["now"] == "available" else muted("No longer realistic"),
                                                   ui.link("Copy name", f"copy:{u}"), ui.link("Remove", f"forget:{u}", ui.MUTED)) for u, m in short], None, (1, 2, 3), (None, 120, 80, 60))]
        deals = [m["deal"] for _, m in short if m["deal"]]
        if deals:
            b = market.bill(deals, f)
            over = [text for left, text in ((b["fee_left"], f"£{-b['fee_left']:,} over on fees"), (b["wage_left"], f"£{-b['wage_left']:,} a week over on wages")) if left < 0]
            out.append(para((f"Signing {'all ' + str(len(deals)) if len(deals) > 1 else 'him'}:", f"£{b['fees']:,} in fees and £{b['wages']:,} a week.")).replace("</p>",
                f" <span style='color:{ui.FAIR if over else ui.GOOD}'>{'That is ' + ' and '.join(over) if over else 'Within your budget'}.</span></p>")
                + (note(f"Wages aren't known for {b['unknown']} of them.") if b["unknown"] else ""))
        if self.waits:
            out += [head("Waiting to try again"), grid([(f"<b>{ui.esc(m['name'])}</b>, {m['age']}<br>{muted(today.REFUSED[m['status']] + ' on ' + m['since'])}",
                                                         f"<span>About {m['until']}<br>" + "&nbsp;&nbsp;&nbsp;".join((link("Week earlier", f"wait:{u},-7"), link("Week later", f"wait:{u},7"),
                                                                                                               link("Try now", f"again:{u}"))) + "</span>")
                                                        for u, m in sorted(self.waits.items(), key=lambda t: when(t[1]["until"]))], None, (1,), (None, 230)),
                    note(f"Dates are a {today.WAIT}-day guess, as the save doesn't say when you can ask again. If FM27 gives you a date, move it to match.")]
        gone = sum(m["status"] == "out" for m in self.marks.values())
        if gone:
            out.append("<p>" + muted(f"{gone} player{'s' if gone > 1 else ''} ruled out.") + " " + ui.link("Bring them back", "restore:") + "</p>")
        out += self.more("planner.how", "how this works", [note(
            f"{f['n']:,} realistic players checked. The budgets come from your save unless you set your own in Settings. Ratings use exact "
            "attributes, even for players you haven't scouted. Potential isn't used. Scout before you bid: asking prices, wage demands and "
            "interest aren't in the save.")])
        self.options.setHtml(ui.build(out))

    # training
    def progress_html(self):
        found, self.moves = self.store.earlier_attributes(), {}
        if not found:
            return [head("Progress"), para("Player progress appears once you have saves at least three weeks apart in the game.")]
        since, before = found
        ps = coach.progress([p for p in self.store.latest_save()[2] if p["senior"]], before)
        self.moves = {p["name"]: p for p in ps}
        up, down = [p for p in ps if p["net"] > 0][:6], [p for p in ps[::-1] if p["net"] < 0][:4]
        weeks = (datetime.strptime(self.store.latest_save()[1], "%d %b %Y") - datetime.strptime(since, "%d %b %Y")).days // 7
        stalled = [f"{p['name']} ({p['age']})" for p in ps if p["stalled"]] if weeks >= 8 else []  # attributes move slowly
        out = [head("Progress", f"since {since}")]
        row = lambda p: (f"{self.who(p['name'])}, {p['age']}<br>{muted(', '.join(p['up'] + p['down']))}",
                         f"<span style='color:{ui.GOOD if p['net'] > 0 else ui.POOR}'><b>{p['net']:+d}</b></span>")
        if up or down:
            out.append(grid([row(p) for p in up + down[::-1]], None, (1,), (None, 45)))
        else:
            out.append(para("No visible attribute has changed yet."))
        if stalled:
            out.append(para(("Young players not improving:", ", ".join(stalled) + ". Check their playing time and training focus.")))
        return out

    def refresh_training(self):
        d = self.store.save_detail()
        if not d:
            self.notes = []
            self.training.setHtml(para("Save your game in FM27 and this fills in by itself."))
            return
        self.notes = picker.training_review(self.players, d)
        todo = self.sessions or self.notes
        out = [head("Changes to make") if todo else lead("No changes needed to your training this week.")]
        out.append(items([(s["change"] + ".", s["why"]) for s in self.sessions] + [("", n) for n in self.notes]))
        if self.focus:
            out += [head("Individual focus"), grid([(f"{self.who(f['name'])}, {f['age']}<br>{muted(f['why'][0].upper() + f['why'][1:])}", f["focus"])
                                                    for f in self.focus], None, (1,), (None, 150))]
        elif self.levels:
            out += [head("Individual focus"), para("None of your players is clearly below the league's level where it matters most.")]
        out += self.progress_html()
        weeks = []
        for w in d["training"][:2]:
            weeks += [head(f"Week of {w['start']}", w["name"]), grid([(x["date"][:-5], ", ".join(x["sessions"])) for x in w["days"]], None, (), (60, None))]
        out += self.more("training.weeks", "planned sessions", weeks + [note("“Other” is a session the save reader can't name yet.")])
        self.training.setHtml(ui.build(out))

    # scanning
    def scan(self, image=None):
        if not self.scan_btn.isEnabled():
            return
        self.scan_btn.setEnabled(False)
        self.unload.start()  # frees the text reader two minutes after the last scan
        self.say("Reading the screen…")
        self.start(lambda: scan(image), self.scanned, self.scan_failed)

    def scan_failed(self, msg):
        self.scan_btn.setEnabled(True)
        self.say(msg)

    def scanned(self, result):
        img, build, kind, data = result
        self.scan_btn.setEnabled(True)
        if kind != "squad":
            sid = self.store.add_scan(img, kind, data["game_date"], build, words=data["words"], detail=data["detail"])
            if kind == "match" and data["detail"]:
                self.match_scanned(sid, data["detail"])
                return
            if kind == "tactics":
                self.reload()
                self.say("Saved your tactic. The report and the tactic check now take it into account.")
                return
            told = self.read_tags(data["words"])
            if told:
                self.say(told)
                return
            what = f"{kind} screen" if kind != "other" else "screen"
            self.say(f"Saved this {what} to your data. For team advice, scan the Squad list.")
            return
        self.store.add_scan(img, "squad", data["game_date"], build, data["players"])
        if any(p["badge"] for p in data["players"]):
            tags = {p["name"]: next((q["badge"] == "Rst" for q in data["players"] if same_player(q["name"], p["name"]) or q["name"] == p["name"]), None) for p in self.store.latest_save()[2]}
            self.set_rest([n for n, t in tags.items() if t], [n for n, t in tags.items() if t is False])
        self.load_latest()
        msg = f"Read {len(data['players'])} players."
        if data["warnings"]:
            msg += f" Check {len(data['warnings'])}: " + "; ".join(data["warnings"][:3])
        self.say(msg)

    def match_scanned(self, sid, m, ours=None):
        side, self.season = self.store.add_match(sid, m, ours), False
        self.reload()
        title = f"{m['home']} {m['score'][0]}-{m['score'][1]} {m['away']}"
        if side is None:
            self.say(f"Saved {title}, but I can't tell which team is yours. Scan your Squad list, then this page again.")
            return
        n = len(m[side + "_players"])
        self.say(f"Read {n} player ratings. To add substitutes, scroll the list and scan again.")
        self.go("report")

    # report
    def open_youth(self, on):
        self.youth_btn.setChecked(on)
        self.squad_of.setText("Youth watch" if on else "Squad")
        for part in self.squad_parts:
            part.setVisible(not on)
        self.young_page.setVisible(on)

    def show_match(self, i):
        self.match_at, self.season = i, False
        self.refresh_matches()
        self.go("report")
        self.results.verticalScrollBar().setValue(0)

    def open_season(self, on):
        self.season = on
        self.refresh_matches()
        self.results.verticalScrollBar().setValue(0)

    def show_season(self):
        self.report_of.setText("Season trends")
        standing, every = self.store.save_detail().get("standing") or {}, self.store.matches()
        ms = trends.season(every, self.clock_date or self.game_date or every[0]["date"], self.friendlies)
        if self.measure == "position" and not standing.get("history"):
            self.measure = "points"
        self.trend.show_data(trends.chart(ms, self.measure, standing) if ms else None)
        late = [note(f"{self.waiting[-1]['opponent']} isn't in yet. Save in FM27 to add it.")] if self.waiting else []
        self.results.setHtml(ui.build(late + trends.page(ms, standing, self.measure, self.friendlies, self.who, self.more)))

    def refresh_matches(self):
        self.season_btn.setChecked(self.season and bool(self.store.matches()))
        self.trend.hide()
        self.report_of.setText("Match report")
        every, set_up = self.store.matches(), self.store.tactic()
        self.review, self.match_at = analysis.review(every, set_up), self.match_at if self.match_at < len(every) else 0
        ms = every[self.match_at:]  # an earlier match is reported as it looked at the time
        if not ms:
            self.results.setHtml(para("After a match, save your game in FM27 and the report appears here. You can also scan the match page."))
            return
        if self.season:
            self.show_season()
            return
        m, two = ms[0], ms[:2]
        saved = self.store.latest_save()[2]
        name = lambda x: f"{x['opponent']} {x['score'][0]}–{x['score'][1]}"
        club = self.store.save_detail().get("club") or "Your team"
        late = []
        if self.match_at:
            late = ["<p style='margin:6px 2px 8px 2px'>" + link("Back to the latest match", "match:0") + "</p>"]
        elif self.waiting:
            f = self.waiting[-1]
            late = [head(f"Waiting for {f['opponent']}, {f['date']}"), para("This match isn't in yet, so the report below is for the one before. Save in FM27, "
                                                                          "or leave the match page open there for about 30 seconds.")]
        out = late + [ui.scoreline(club, m["opponent"], m["score"], f"{m['competition']}, {m['date'] or 'date not read'}, {m['venue']}", ui.form(every[:self.match_at + 6])[self.match_at:]),
               lead(report.headline(*two)), head("Match stats", "you first"), ui.bars([(label, *cells[0]) for label, cells in report.table(two[:1])])]
        if len(two) > 1:
            out += self.more("report.before", f"the match before, {name(two[1])}", [ui.bars([(label, *cells[1]) for label, cells in report.table(two)])])
        out += [head("What stood out"), items(report.points(ms, saved, self.best))]
        out += [head("Player ratings"), grid([(self.who(x["name"]), x.get("position") or "", " ".join(
            [f"{x[k]}{s}" for k, s in (("goals", "G"), ("assists", "A")) if x[k]] + ([f"{x['minutes']}'"] if x.get("minutes") else [])), ui.rated(x["rating"]))
            for x in m["ratings"]], None, (2, 3), (None, 60, 75, 40))]
        r = self.review
        out += [] if self.match_at else [head("Recent trend", r["basis"] + "." + (" Too few competitive games to rely on yet." if r["tentative"] else "")),
                items([(t["change"] + ".", t["why"]) for t in tactic.cautions(r["tactics"], self.style_check)] + [("", s) for s in r["squad"]])]
        if len(every) > 1:
            out += [head("Results", "click one for its report"), grid([(x["date"] or "", "<span>" + link(x["opponent"], f"match:{i}", ui.ACCENT if i == self.match_at else ui.TEXT) + "</span>",
                                             f"{x['score'][0]}–{x['score'][1]}", badge) for i, (x, badge) in enumerate(zip(every[:12], ui.form(every[:12])))],
                                            None, (2, 3), (90, None, 50, 30))]
        out += [] if self.match_at else self.scorecard_html(ms)
        if not set_up["instructions"]:
            out.append(note("Your team instructions aren't in the save. Open them in FM27 and press Scan so suggestions can take them into account."))
        self.results.setHtml(ui.build(out))

    def scorecard_html(self, ms):
        logged = self.store.predictions()
        if not logged:
            return []
        s = scorecard.summary(ms, logged)
        out = [head("Prediction scorecard"), para(s["verdict"])]
        if s["n"]:
            out += [grid([(label, f"{s['order'][k]:.0%}", f"{s['miss'][k]:.2f}") for k, label in scorecard.METHODS.items()],
                         ("", "Right order", "Average miss"), (1, 2)),
                    note("Right order: how often the player expected to do better did. 50% is a coin toss. Average miss: rating points, allowing for "
                         "how the whole team played.")]
        if s["picks"]:
            d, n = s["picks"]
            out.append(para(f"Starters it would have picked rated {abs(d):.2f} {'higher' if d >= 0 else 'lower'} than your other starters, "
                            f"allowing for position ({n} match{'es' if n > 1 else ''})."))
        if s["matches"]:
            out.append(grid([(x["date"], x["opponent"], f"{x['order']['assistant']:.0%}", "" if x["counts"] else "worked out afterwards" if x["late"] else "friendly, not counted")
                             for x in s["matches"][:8]], ("Match by match", "", "Right order", ""), (2,)))
        return out

    # next match
    def load_latest(self):
        self.changes, self.rotation = [], []
        self.scan_id, self.game_date, self.players = self.store.squad()
        if self.game_date:
            resting.apply(self.players, self.store.marks(), self.clock_date or self.game_date)
        self.uids = {p["name"]: p["uid"] for p in self.players if p.get("uid")}
        if not self.players:
            self.team.hide()
            self.xi.setHtml(para("Save your game in FM27, or open your Squad list and press Ctrl+Shift+S."))
            self.refresh_training()
            self.refresh_matches()
            return
        self.fill_squad()
        self.refresh()
        self.refresh_training()
        self.refresh_matches()

    # squad
    def fill_squad(self):
        saved = bool(self.players[0].get("attrs"))
        self.table.blockSignals(True)
        self.table.setSortingEnabled(False)
        self.table.clearContents()
        names = ("Player", "Age", "Plays", "Rating", "Retrain to", "There", "Picked") if saved else ("Player", "Position", "Ability", "Potential", "Picked")
        self.table.setColumnCount(len(names))
        self.table.setHorizontalHeaderLabels(names)
        self.fit_columns()
        self.table.setRowCount(len(self.players))
        self.table.setEditTriggers(QTableWidget.NoEditTriggers if saved else QTableWidget.DoubleClicked | QTableWidget.EditKeyPressed)
        if saved:
            self.table.setToolTip("Click a player for his card, or a heading to sort. Badges compare him with your league's average for the position")
        shape = picker.shape_from(self.players)[0]
        for r, p in enumerate(self.players):
            if saved:
                code, r_ = picker.best_role(p, shape)
                new = p["retrain"] = picker.retrain(p, shape, self.levels)
                worth = new and new["gain"] >= market.SOME
                for c, t in enumerate((p["name"], p["age"], picker.SLOT.get(code, ""), r_ or "", picker.SLOT[new["code"]] if new else "–",
                                       new["rating"] if new else "", p["picked"])):
                    cell = ui.Cell(t, decimals=c in (3, 5))
                    if c == 0:
                        cell.setData(Qt.UserRole, r)
                    if c == 4:
                        cell.setForeground(QColor(ui.GOOD if worth else ui.MUTED))
                    if c in (3, 5) and t != "":
                        cell.setData(ui.GRADE, ui.level_grade(t, (self.levels or {}).get(code if c == 3 else new["code"])))
                    self.table.setItem(r, c, cell)
                continue
            for c, f in enumerate(("name", "position", "ability", "potential", "picked")):
                self.table.setItem(r, c, QTableWidgetItem("" if p[f] is None else f"{p[f]:g}" if f in ("ability", "potential") else p[f]))
        self.table.setSortingEnabled(saved)
        if saved:
            self.table.sortItems(3, Qt.DescendingOrder)
        self.table.blockSignals(False)
        self.filter_squad()

    def filter_squad(self, *_):
        """Show only players whose name matches the search and who can play in the chosen area."""
        want, words = GROUPS[self.groups.checkedButton().text()], self.search.text().lower().split()
        for r in range(self.table.rowCount()):
            item = self.table.item(r, 0)
            if not item:
                continue
            i = item.data(Qt.UserRole)
            p = self.players[r if i is None else i]
            self.table.setRowHidden(r, not (all(w in p["name"].lower() for w in words) and (not want or want & reader.parse_positions(p["position"]))))

    def fit_columns(self):
        """The user's widths, or ours. Until its own edge is dragged, the player column takes whatever room is left."""
        n, head_, locked = self.table.columnCount(), self.table.horizontalHeader(), self.options_set["columns_locked"]
        if n not in WIDTHS:
            return
        widths = self.options_set["columns"].get(str(n)) or WIDTHS[n]
        self.filling = True
        for c, w in enumerate(widths):
            head_.setSectionResizeMode(c, QHeaderView.Fixed if locked else QHeaderView.Interactive)
            if w:
                self.table.setColumnWidth(c, round(w * ui.SCALE))
        if not widths[0]:
            self.table.setColumnWidth(0, max(round(120 * ui.SCALE), self.table.viewport().width() - sum(self.table.columnWidth(c) for c in range(1, n))))
        self.filling = False
        self.lock_btn.setChecked(locked)
        self.lock_btn.setText("Unlock columns" if locked else "Lock columns")
        self.columns_note.setText("" if locked else "Drag the edge of a heading to resize it")
        self.reset_btn.setVisible(not locked and str(n) in self.options_set["columns"])

    def column_dragged(self, c, _old, new):
        n = self.table.columnCount()
        if self.filling or n not in WIDTHS or self.options_set["columns_locked"]:
            return
        widths = list(self.options_set["columns"].get(str(n)) or WIDTHS[n])
        widths[c] = max(1, round(new / ui.SCALE))
        self.options_set["columns"] = self.options_set["columns"] | {str(n): widths}
        self.reset_btn.show()
        self.saving.start()

    def lock_columns(self):
        self.options_set["columns_locked"] = not self.options_set["columns_locked"]
        settings.save(self.store.folder, self.options_set)
        self.fit_columns()

    def reset_columns(self):
        self.options_set["columns"] = {k: v for k, v in self.options_set["columns"].items() if k != str(self.table.columnCount())}
        settings.save(self.store.folder, self.options_set)
        self.fit_columns()

    def eventFilter(self, thing, e):
        if e.type() == QEvent.Resize and hasattr(self, "table") and thing is self.table.viewport():
            self.fit_columns()
        return super().eventFilter(thing, e)

    def show_player(self):
        row = self.table.currentRow()
        if row < 0 or not self.table.item(row, 0) or self.table.item(row, 0).data(Qt.UserRole) is None:
            return
        self.show_card(self.players[self.table.item(row, 0).data(Qt.UserRole)].get("uid"))

    def refresh(self):
        _, _, before = self.store.squad(before=self.scan_id)
        try:
            self.advice = picker.advise(self.players, self.game_date, before, self.store.matches(), self.barred())
        except ValueError as e:
            self.advice = None
            self.team.hide()
            self.xi.setHtml(para(str(e)))
            return
        self.store.add_advice(self.scan_id, self.advice)
        self.on_day, self.ahead = {p["name"]: p for p in self.players}, 0
        self.rotation = self.plan_ahead([] if self.waiting else self.advice["lineup"])
        if self.waiting and self.rotation:  # matches played since the save: pick from the fitness expected by now
            self.on_day |= self.rotation[0]["team"]
            self.advice = picker.advise(list(self.on_day.values()), self.game_date, None, self.store.matches(), self.barred()) | {"changes": self.advice["changes"]}
            self.rotation = self.plan_ahead(self.advice["lineup"])
        self.changes, lineup = coach.swaps(list(self.on_day.values()), self.advice), self.advice["lineup"]
        if self.live and not self.today_match():
            self.end_live()
        same, self.trials_for, self.plans = self.trials_for, (self.scan_id, [x["slot"] for x in lineup]), {}
        self.keep_trials(self.trials if same == self.trials_for else {})
        if self.draft and not all(p.get("attrs") for p in self.players):
            self.open_builder(False)
        self.show_team(self.spot if self.draft else next((str(i) for i, x in enumerate(lineup) if x["new"]), "0"))

    def barred(self):
        """Names who may not play in the next match, such as players on trial when it is a league match."""
        f = next(iter(self.coming()), None)
        return {p["name"] for p in self.players if not rotation.eligible(p, f)} if f else set()

    def keep_trials(self, kept):
        """Hold on to the user's own picks for each match, as long as they still make a team."""
        self.trials = {}
        for i, m in enumerate(self.rotation):
            tried = kept.get(m["fixture"]["date"])
            if tried:
                seen = self.view(i)
                first = [n for _, n in seen["xi"]]
                names = [tried.get(str(k), n) for k, n in enumerate(first)]
                if len(set(names)) == len(names) and all(n in seen["by"] and picker.available(seen["by"][n]) for n in names):
                    self.trials[m["fixture"]["date"]] = {str(k): n for k, n in enumerate(names) if n != first[k]}

    def day(self, i=None):
        """The date of a coming match, the one on show unless told otherwise. Empty when there is no plan."""
        i = self.ahead if i is None else i
        return self.rotation[i]["fixture"]["date"] if i < len(self.rotation) else ""

    @property
    def tried(self):
        return self.trials.get(self.day(), {})

    def view(self, i=None):
        """A coming match: the suggested team and everyone's expected fitness, given the teams the user has chosen for the matches before it."""
        i = self.ahead if i is None else i
        if i == 0:
            return {"xi": [(x["slot"], x["name"]) for x in self.advice["lineup"]], "by": self.on_day, "minutes": self.rotation[0]["minutes"] if self.rotation else ()}
        chosen = {}
        for k in range(i):
            tried = self.trials.get(self.day(k))
            if tried:
                chosen[self.day(k)] = [(s, tried.get(str(j), n)) for j, (s, n) in enumerate(self.view(k)["xi"])]
        key = str(chosen)
        if key not in self.plans:
            self.plans[key] = self.plan_ahead(self.advice["lineup"], chosen) if chosen else self.rotation
        m = self.plans[key][i]
        return {"xi": m["xi"], "by": m["team"], "minutes": m["minutes"]}

    def show_coming(self, i):
        self.ahead = i
        self.show_team(self.spot)
        self.xi.verticalScrollBar().setValue(0)

    def plan_ahead(self, lineup, chosen=None):
        """Who to rest over the next few matches."""
        _, date, saved, detail = self.store.latest_save()
        if not saved or self.game_date != date:  # the squad on show was read from the screen, without the fitness this needs
            return []
        shape = picker.shape_from(self.players)[0]
        picked = picker.started(self.players) or {x["name"] for x in lineup}
        return rotation.plan(self.players, shape, self.coming(), self.clock_date or date, date, self.store.matches(), self.waiting, picked,
                             [(x["slot"], x["name"]) for x in lineup], {d["name"] for d in self.deals if d["group"] in ("sell", "leaving")}, chosen)

    def coming(self):
        """Matches still to be played, as far as we know."""
        done, now = {m["date"] for m in self.store.matches()}, self.clock_date or self.game_date
        return [f for f in self.store.save_detail().get("fixtures", []) if f["date"] not in done and when(f["date"]) >= when(now)]

    def open_check(self, on):
        self.checking, self.style_at, self.draft = bool(on), None, None
        self.build_btn.setChecked(False)
        self.check_btn.setChecked(self.checking)
        self.xi.verticalScrollBar().setValue(0)
        if self.advice:
            self.show_team("0")

    def open_builder(self, on):
        self.checking = False
        self.check_btn.setChecked(False)
        able = bool(self.players) and self.advice and all(p.get("attrs") for p in self.players)
        self.side = 0
        self.draft, self.guard = self.set_up() if on and able else (None, None)
        self.build_btn.setChecked(bool(self.draft))
        self.xi.verticalScrollBar().setValue(0)
        if self.advice:
            self.show_team("0")
        if on and not able:
            self.say("Save your game in FM27 first. The formation builder needs your players' attributes.")

    def set_up(self, own=False):
        """(shape, where each of them stands without the ball) as the assistant uses them, or as set in FM27."""
        shape, kept = formation.tidy((picker.shape_saved if own else picker.shape_from)(self.players)[0]), self.options_set["formation"]
        kept = kept if kept and not own and "guard" in kept and kept["career"] == self.store.career() else None
        return shape, formation.guard_for(shape, kept and list(zip(kept["shape"], kept["guard"])), self.saved_pairs)

    def reshape(self, what, spot=None):
        """A step in the formation builder. what: move:slot, load:name, side:in or out, use, reset or clear"""
        what, _, rest = what.partition(":")
        spot = int(self.spot) if spot is None else spot
        if what in ("use", "clear"):
            chosen = {"career": self.store.career(), "shape": self.draft, "guard": self.guard} if what == "use" else None
            self.options_set = self.options_set | {"formation": chosen}
            settings.save(self.store.folder, self.options_set)
            self.draft = self.guard = None
            self.build_btn.setChecked(False)
            self.reload()
            shape = formation.name(picker.shape_from(self.players)[0])
            self.say(f"Every page now works from {shape}. FM27 itself hasn't changed, so set it there too." if what == "use" else f"Back to {shape}, the formation in FM27.")
            return
        if not self.draft:
            return
        if what == "side":
            self.side = int(rest == "out")
        elif what == "move" and rest in formation.targets(self.guard if self.side else self.draft, spot):
            if self.side:
                self.guard = self.guard[:spot] + [rest] + self.guard[spot + 1:]
            else:
                self.draft, self.guard, spot = formation.shift(self.draft, self.guard, spot, rest)
        elif what == "load" and self.side:
            self.guard = formation.drop_into(self.draft, formation.PRESETS[rest])
        elif what == "load":
            self.draft, spot = list(formation.PRESETS[rest]), 0
            self.guard = formation.guard_for(self.draft, list(zip(*self.set_up())), self.saved_pairs)
        elif what == "reset":
            (self.draft, self.guard), spot = self.set_up(), 0
        self.show_team(str(spot))

    def show_builder(self, spot):
        self.spot = spot
        if self.shapes is None:  # worked out once per save
            self.shapes = {k: formation.assess(v, self.players, self.levels) for k, v in formation.PRESETS.items()}
        now, team, shape = formation.assess(self.draft, self.players, self.levels), [], self.guard if self.side else self.draft
        if self.side:
            now = formation.without(now, self.guard, self.players, self.levels)
        for i, slot in enumerate(shape):
            _, name, edge, fit = now["xi"][i] if now else (slot, "Nobody", 0, 0)
            team.append({"key": str(i), "code": formation.code_of(slot), "title": name.split()[-1], "edge": ui.ACCENT if str(i) == spot else ui.LINE,
                         "tip": f"{name}, {slot}, {formation.signed(edge)} against your league's average. Drag to move this position",
                         "lines": [(slot, ui.MUTED), (formation.signed(edge) if fit >= .9 else "Not his position", ui.grade(edge, 1, .2, -.2, -1) if fit >= .9 else ui.FAIR)]})
        self.team.show_team(team, spot, {str(i): [formation.code_of(s) for s in formation.targets(shape, i)] for i in range(11)})
        self.team.show()
        self.coming_row.hide()
        self.side_row.show()
        self.side_btns.button(self.side).setChecked(True)
        self.against.setText("Formation builder")
        self.xi.setHtml(ui.build(formation.page(self.draft, self.guard, self.side, int(spot), self.set_up(own=True), self.set_up(), self.shapes, self.players, self.levels, self.who,
                                                known=bool(self.saved_pairs))))

    def substitutes(self, lineup, by, minutes):
        """The bench and the changes to make, for the team on show."""
        barred = set() if self.ahead else self.barred()
        found = subs.plan([(x["slot"], by[x["name"]]) for x in lineup], [p for n, p in by.items() if n not in barred], minutes, self.levels)
        return found | {"add": []} if found and self.ahead else found  # the bench picked in FM27 is for the next match

    def show_team(self, spot):
        """The suggested team, with one position explained."""
        self.side_row.setVisible(bool(self.draft) and not self.checking)
        if self.checking:
            self.spot = spot
            self.team.hide()
            self.coming_row.hide()
            self.against.setText("Tactic check")
            self.xi.setHtml(ui.build(tactic.page(self.style_check, self.style_at, self.more)))
            return
        if self.draft:
            self.show_builder(spot)
            return
        self.ahead = self.ahead if self.ahead < len(self.rotation) else 0
        a, o, self.spot, seen, later = self.advice, self.opponent, spot, self.view(), self.ahead > 0
        team, ms, by, tried, first = [], self.store.matches(), seen["by"], self.tried, [n for _, n in seen["xi"]]
        before = {self.trials.get(self.day(self.ahead - 1), {}).get(str(i), n) for i, (_, n) in enumerate(self.view(self.ahead - 1)["xi"])} if later else set()
        suggested = [{"slot": s, "name": n, "notes": [], "new": n not in before} for s, n in seen["xi"]] if later else a["lineup"]
        lineup = [x | {"name": tried[str(i)], "notes": [], "new": False, "tried": True} if str(i) in tried else x for i, x in enumerate(suggested)]
        names, slots = [x["name"] for x in lineup], [x["slot"] for x in lineup]
        self.coming_row.setVisible(len(self.rotation) > 1)
        for i, b in enumerate(self.coming_btns.buttons()):
            f = self.rotation[i]["fixture"] if i < len(self.rotation) else None
            b.setVisible(bool(f))
            if f:
                b.setText(b.fontMetrics().elidedText(f["opponent"], Qt.ElideRight, 130) + (" *" if self.trials.get(f["date"]) else ""))
                b.setToolTip(f"{f['opponent']} {'at home' if f['home'] else 'away'}, {f['date']}" + (". You've changed this team" if self.trials.get(f["date"]) else ""))
                b.setChecked(i == self.ahead)
        for i, x in enumerate(lineup):
            low = [n for n in x["notes"] if not n.startswith(("averaging", "ability", "listed"))]
            p = by[x["name"]]
            if x.get("tried") and p.get("attrs"):
                low = p["condition"] < 8000 or p["sharpness"] < 7000
            recent = [r["rating"] for m in ms[:5] for r in m["ratings"] if r["name"] == x["name"]]
            form = (f"Form {sum(recent) / len(recent):.1f}", ui.match_grade(sum(recent) / len(recent))) if recent else ("No form yet", ui.MUTED)
            if (later or self.waiting) and p.get("attrs"):  # a forecast: everyone is a little tired, so point out only those too tired to last
                says = (f"{p['condition'] // 100}% fit", ui.FAIR if p["condition"] < rotation.WORN * 1e4 else ui.ACCENT if x.get("tried") or x["new"] else ui.MUTED)
            else:
                says = ("Not match fit", ui.FAIR) if low else ("Your pick", ui.ACCENT) if x.get("tried") else ("Comes in", ui.ACCENT) if x["new"] else form
            team.append({"key": str(i), "code": next(iter(reader.parse_positions(x["slot"]))), "title": x["name"].split()[-1], "edge": ui.ACCENT if x["new"] or x.get("tried") else ui.LINE,
                         "tip": f"{x['name']}, {x['slot']}. {form[0]}. Click to see why, and who else could play", "lines": [(x["slot"], ui.MUTED), says]})
        self.team.show_team(team, spot)
        self.team.show()
        if later:
            o = self.rotation[self.ahead]["fixture"] | {"name": self.rotation[self.ahead]["fixture"]["opponent"], "read": None, "results": []}
        self.against.setText(f"{o['name']} {'at home' if o['home'] else 'away'}, {o['date']}" if o else "Suggested team")
        out, x = [], lineup[int(spot)]
        read = o and o["read"]
        yours = swap.yours(names, first, slots, by, ms, self.who)
        choose = swap.position(names, slots, int(spot), by, [p for n, p in by.items() if later or n not in self.barred()], self.levels, ms, self.who, self.more, x.get("tried", False))
        clash = [(f"{c['name']}, {c['slot']}.", tactic.clash_why(c)) for c in self.misfits(list(zip(slots, names)))]
        clash = [head("Doesn't suit your tactic"), items(clash)] if clash else []
        theirs = self.theirs.get(o["name"], {}) if o else {}
        pieces = setpieces.section(setpieces.plan([(s, by[n]) for s, n in zip(slots, names)]), self.who, theirs.get("air"), o["name"] if o else "")
        against = opposition.section(theirs.get("do"), o["name"] if o else "")
        if later:
            chose = [self.rotation[i]["fixture"]["opponent"] for i in range(self.ahead) if self.trials.get(self.day(i))]
            out.append(note("Fitness is what we expect on the day, " + (f"with your team against {report.names(chose)}." if chose else "if the suggested teams play before then.")))
            bench = self.substitutes(lineup, by, seen["minutes"])
            self.xi.setHtml(ui.build(out + clash + yours + choose + subs.section(bench, self.who) + against + pieces + [note(rotation.ABOUT)]))
            return
        if read:
            out.append(para(f"On paper you're {read['level']}." if read["level"] != "evenly matched" else "On paper you're evenly matched."))
        elif o:
            out.append(note("No detail on this opponent yet. Save your game in FM27 to bring in their squad."))
        if picker.CHOSEN:
            out.append("<p>" + muted(f"Using your {formation.name(picker.CHOSEN)}. FM27 has {formation.name(picker.shape_saved(self.players)[0])}.") + " " + link("Use FM27's", "shape:clear") + "</p>")
        if not a["shape_read"]:
            out.append(note("Could not read your formation, so this assumes 4-2-3-1."))
        out += clash + yours + choose
        p = by[x["name"]]
        if p.get("uid") and p.get("attrs") and p.get("senior"):
            out.append("<p>" + (muted(f"{x['name'].split()[-1]} {resting.tires(p)}. ") if resting.tires(p) else "")
                       + (link("Rested now", f"rested:{p['uid']}") if p.get("rest_until") else link(f"Mark {x['name'].split()[-1]} as needing rest", f"rest:{p['uid']}")) + "</p>")
        if x["notes"]:
            out.append(para((x["name"] + ":", ", ".join(x["notes"]) + ".")))
        if self.changes:
            close = [f"{s['in']} or {s['out']} ({s['slot']})" for s in self.changes if s["close"]]
            out += [head("Team changes"), items([(f"{s['in']} for {s['out']}, {s['slot']}.", s["why"][0].upper() + s["why"][1:] + ".")
                                                 for s in self.changes if not s["close"]])]
            if close:
                out.append(note("Too close to matter: " + ", ".join(close) + "."))
        bench = self.substitutes(lineup, by, seen["minutes"])
        out += subs.section(bench, self.who) + rotation.section(self.rotation, self.who, self.waiting, bool(bench))
        if read and read["tips"]:
            out += [head("Tactics for this opponent"), items([(t["change"] + ".", t["why"]) for t in read["tips"]])]
        out += against + pieces
        if o and o["results"]:
            out += [head("Their last results"), grid([(r["date"][:-5], r["opponent"], f"{r['score'][0]}–{r['score'][1]}", ui.pill(*ui.outcome(r["score"])))
                                                      for r in o["results"]], None, (2, 3), (60, None, 50, 30))]
        for title, rows in (("Out of your current XI", a["dropped"] if not self.changes else []), ("Watch out for", a["alerts"])):
            if rows:
                out += [head(title), items([("", x) for x in rows])]
        learned = f"Player ratings were learned from {picker.LEARNED['players']} players in your save. " if picker.LEARNED and self.players[0].get("attrs") else ""
        how = [note(learned + ("Opponent advice is based on the attributes of their likely best players. Their tactic isn't in the save." if o else ""))] + ([note(rotation.ABOUT)] if self.rotation else [])
        if a["changes"]:
            how = [head("Since the last update"), items([("", x) for x in a["changes"]])] + how
        self.xi.setHtml(ui.build(out + self.more("next.more", "what changed and how this works", how)))

    def decisions(self, now):
        """{uid: 'done' or 'ignore'} for contracts. A refusal wears off after a while."""
        off = today.hidden(self.store.settled(), lambda d: (when(now) - when(d)).days)
        return {int(k[5:]): s for k, (s, _) in self.store.settled().items() if k.startswith("deal|") and k in off}

    def try_player(self, name, undo=None):
        """Put someone else in the position being looked at. With no name, go back to the suggestion, in one position (undo) or everywhere."""
        seen = self.view()
        slots, first, off = [s for s, _ in seen["xi"]], [n for _, n in seen["xi"]], set() if self.ahead else self.barred()
        names = [self.tried.get(str(i), n) for i, n in enumerate(first)]
        names = swap.arrange(names, int(self.spot), name, slots, seen["by"], [p for n, p in seen["by"].items() if n not in off]) if name else swap.undo(names, first, int(undo)) if undo else first
        self.trials[self.day()] = {str(i): n for i, n in enumerate(names) if n != first[i]}
        if self.rotation:
            self.keep_trials(self.trials)  # the suggestions for later matches rest on who plays in this one
        self.show_team(self.spot)

    def corrected(self, item):
        field = ("name", "position", "ability", "potential", "picked")[item.column()]
        p, text = self.players[item.row()], item.text().strip()
        ok = True
        if field in ("ability", "potential"):
            try:
                value = float(text)
                ok = 0 <= value <= 5
            except ValueError:
                ok = False
        else:
            value = text
            ok = bool(text) if field == "name" else bool(reader.parse_positions(text)) if field == "position" else True
        if not ok:
            self.table.blockSignals(True)
            item.setText(str(p[field] or ""))
            self.table.blockSignals(False)
            self.say(f"That isn't a valid {field}, so I kept the old value.")
            return
        p[field] = value
        self.store.correct(p["id"], field, value)
        self.refresh()
        self.say(f"Corrected {p['name']}.")


def main():
    if sys.stderr is None:  # started without a console: keep any errors where they can be found
        DATA.mkdir(parents=True, exist_ok=True)
        sys.stdout = sys.stderr = open(DATA.parent / "overlay.log", "w", encoding="utf-8", buffering=1)
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", help="scan this image file instead of the game")
    ap.add_argument("--data", help="use another data folder (for testing)")
    args = ap.parse_args()
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("FM27Assistant")  # otherwise the taskbar shows Python's icon
    app = QApplication(sys.argv[:1])
    only = None if args.data or args.image else single.Single()
    if only and not only.first:
        only.ring()
        return
    app.setStyle("Fusion")
    app.setQuitOnLastWindowClosed(False)
    w = Overlay(Store(args.data) if args.data else Store())
    w.only = only
    if only:
        only.listen(w.bring_back)
    keys = Hotkeys({SCAN: w.scan, HIDE: w.toggle})
    app.installNativeEventFilter(keys)
    mods = 0x0002 | 0x0004 | 0x4000  # Ctrl + Shift, no repeat
    taken = [n for i, vk, n in ((SCAN, 0x53, "Ctrl+Shift+S"), (HIDE, 0x48, "Ctrl+Shift+H"))
             if not ctypes.windll.user32.RegisterHotKey(None, i, mods, vk)]
    if taken:
        w.say(f"Another app already uses {' and '.join(taken)}. Use the buttons instead.")
    w.show()
    if not args.image:
        w.watch()
        w.watch_clock()
        if update.REPO:
            w.watch_versions()
    if args.image:
        img = cv2.imdecode(np.fromfile(args.image, np.uint8), cv2.IMREAD_COLOR)
        QTimer.singleShot(0, lambda: w.scan(img))
    code = app.exec()
    if not w.finish():  # Qt crashes if it is taken apart with work still running
        TEXT.close()
        if sys.stdout:
            sys.stdout.flush()
        os._exit(code)
    sys.exit(code)


if __name__ == "__main__":
    main()
