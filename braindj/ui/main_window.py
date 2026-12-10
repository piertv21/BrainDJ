"""Main window: top bar, two decks, two transition editors, setlist, search and log."""
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QApplication, QHBoxLayout, QLabel, QMainWindow, QPushButton, QSplitter, QVBoxLayout,
                               QWidget)

from braindj.engine import State, transition_start
from braindj.ui import theme
from braindj.ui.deck_card import DeckCard
from braindj.ui.log_panel import LogPanel
from braindj.ui.search import SearchPanel
from braindj.ui.setlist import SetlistView
from braindj.ui.transition_editor import TransitionEditor

STATE_TEXT = {State.IDLE: "in attesa", State.PLAYING: "in riproduzione", State.PRELOADING: "carico il prossimo",
              State.READY: "prossimo pronto", State.TRANSITION: "transizione"}


class MainWindow(QMainWindow):
    def __init__(self, ctl):
        super().__init__()
        self.ctl = ctl
        self.setWindowTitle("BrainDJ")
        self.resize(1500, 1000)
        self.decks = {1: DeckCard("A"), 2: DeckCard("B")}
        self.editors = {1: TransitionEditor(), 2: TransitionEditor()}
        self.setlist, self.search, self.log = SetlistView(), SearchPanel(), LogPanel()
        self.log.install()
        self._editor_keys: dict[int, tuple] = {}
        self._setlist_key = None

        title = QLabel("BrainDJ")
        title.setStyleSheet("font-size: 16pt; font-weight: 800;")
        self.vdj, self.mode, self.state = QLabel(), QLabel(), QLabel()
        self.state.setProperty("muted", True)
        self.auto = QPushButton("Modalità automatica", checkable=True)
        self.auto.setObjectName("auto")
        self.theme_btn = QPushButton()
        top = QHBoxLayout()
        for w in (title, self.vdj, self.state):
            top.addWidget(w)
        top.addStretch()
        for w in (self.mode, self.auto, self.theme_btn):
            top.addWidget(w)
        self.alarm = QLabel()
        self.alarm.setObjectName("alarm")
        dismiss = QPushButton("Ignora")
        self.alarm_bar = QWidget()
        bar = QHBoxLayout(self.alarm_bar)
        bar.setContentsMargins(0, 0, 0, 0)
        bar.addWidget(self.alarm, 1)
        bar.addWidget(dismiss)
        self.alarm_bar.hide()

        decks, editors = QHBoxLayout(), QHBoxLayout()
        for n in (1, 2):
            decks.addWidget(self.decks[n])
            editors.addWidget(self.editors[n])
        top_part = QWidget()
        tl = QVBoxLayout(top_part)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.addLayout(decks)
        tl.addLayout(editors, 1)
        bottom = QSplitter(Qt.Horizontal)
        for w in (self.setlist, self.search, self.log):
            bottom.addWidget(w)
        bottom.setSizes([600, 450, 450])
        split = QSplitter(Qt.Vertical)
        split.addWidget(top_part)
        split.addWidget(bottom)
        split.setSizes([650, 300])
        root = QWidget()
        root.setObjectName("root")
        lay = QVBoxLayout(root)
        lay.addLayout(top)
        lay.addWidget(self.alarm_bar)
        lay.addWidget(split, 1)
        self.setCentralWidget(root)

        self.auto.toggled.connect(ctl.set_auto)
        self.theme_btn.clicked.connect(self._toggle_theme)
        dismiss.clicked.connect(ctl.engine.clear_alarm)
        self.search.add.connect(lambda path: ctl.add_track(path, self.setlist.selected_row()))
        self.setlist.reordered.connect(ctl.set_setlist)
        self.setlist.remove_requested.connect(ctl.remove_rows)
        for ed in self.editors.values():
            ed.changed.connect(ctl.transition_edited)
            ed.profile_saved.connect(ctl.save_profile)
        ctl.library_loaded.connect(self._library_loaded)
        ctl.changed.connect(self._force_refresh)
        self._apply_theme(ctl.session.theme)
        self.timer = QTimer(self, interval=100, timeout=self.refresh)
        self.timer.start()
        self._library_loaded()
        self.refresh()

    def closeEvent(self, ev):
        self.ctl.close()
        super().closeEvent(ev)

    # ---- theme ----
    def _toggle_theme(self) -> None:
        self.ctl.session.theme = "light" if self.ctl.session.theme == "dark" else "dark"
        self._apply_theme(self.ctl.session.theme)
        self.ctl.save_soon()

    def _apply_theme(self, name: str) -> None:
        QApplication.instance().setStyleSheet(theme.stylesheet(name))
        self.theme_btn.setText("Modalità chiara" if name == "dark" else "Modalità scura")
        for w in self.findChildren(QWidget):
            w.update()

    # ---- refresh ----
    def _library_loaded(self) -> None:
        self.search.set_library(self.ctl.engine.library)
        self._force_refresh()

    def _force_refresh(self) -> None:
        self._setlist_key, self._editor_keys = None, {}
        self.refresh()

    def refresh(self) -> None:
        ctl, e, now = self.ctl, self.ctl.engine, time.monotonic()
        entries, lib = ctl.session.setlist, e.library
        self.auto.blockSignals(True)
        self.auto.setChecked(e.auto)
        self.auto.blockSignals(False)
        theme.set_badge(self.mode, "Attiva" if e.auto else "Manuale", "ok" if e.auto else "warn")
        theme.set_badge(self.vdj, "VirtualDJ connesso" if ctl.vdj_alive(now) else "VirtualDJ non connesso",
                        "ok" if ctl.vdj_alive(now) else "bad")
        self.state.setText(STATE_TEXT[e.state] if e.auto else "")
        self.alarm_bar.setVisible(bool(e.alarm))
        self.alarm.setText(e.alarm or "")

        for n, card in self.decks.items():
            d, idx = e.decks[n], e.deck_index(n)
            track = lib.get(entries[idx].path) if idx is not None else None
            playing = d.playing
            on_air = playing and (e.xf is None or (e.xf <= 50 if n == 1 else e.xf >= 50))
            mark = countdown = None
            if track and idx + 1 < len(entries):
                mark = transition_start(track, e.transition(idx))
                if n == e.cur_deck and e.state is not State.IDLE:
                    countdown = e.countdown(now)
            card.show_view(track, e.position(n, now), d.length, d.bpm, playing, countdown, mark, on_air)

        self._refresh_editors(entries, lib)
        key = (tuple(id(x) for x in entries), e.index, id(lib), len(ctl.all_profiles()))
        if key != self._setlist_key:
            self._setlist_key = key
            labels = {p.id: p.label for p in ctl.all_profiles().values()}
            self.setlist.refresh(entries, lib, e.index, labels)
            self.search.set_used({x.path for x in entries})

    def _refresh_editors(self, entries, lib) -> None:
        e = self.ctl.engine
        base, cur = e.index, e.cur_deck
        if e.state is State.IDLE and not any(d.playing for d in e.decks.values()):
            base, cur = self.setlist.selected_row() or 0, 1  # nothing plays: follow the selected row
        for n, ed in self.editors.items():
            row = base if n == cur else base + 1
            key = (row, len(entries), id(entries[row]) if row < len(entries) else None, id(lib))
            if self._editor_keys.get(n) == key:
                continue
            self._editor_keys[n] = key
            entry = entries[row] if row < len(entries) else None
            track = lib.get(entry.path) if entry else None
            nxt = lib.get(entries[row + 1].path) if entry and row + 1 < len(entries) else None
            ed.show_entry(entry, track, nxt, n, self.ctl.all_profiles(), self.ctl.session.default_profile)
