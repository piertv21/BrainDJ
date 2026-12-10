"""Editor of the transition that leaves one track: start cue, incoming cue, profile and draggable blocks."""
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDoubleSpinBox, QFrame, QHBoxLayout, QInputDialog,
                               QLabel, QListWidget, QListWidgetItem, QMenu, QPushButton, QSpinBox, QToolButton,
                               QVBoxLayout, QWidget)

from braindj.blocks import BLOCKS, Block, describe, duration
from braindj.engine import transition_start
from braindj.library import Track
from braindj.model import CueRef, Entry, Transition
from braindj.profiles import CUSTOM, Profile
from braindj.ui import theme
from braindj.ui.setlist import fmt_time

DEFAULTS = {
    "crossfader": {"to": "center"}, "play_incoming": {"sync": True}, "pause_outgoing": {}, "sync": {"deck": "incoming"},
    "eq": {"deck": "outgoing", "band": "low", "pct": 0}, "bass_swap": {}, "filter": {"deck": "incoming", "pct": 50},
    "stems": {"deck": "incoming", "mode": "vocal_only"}, "effect": {"deck": "outgoing", "effect": "echo_out", "on": True},
    "loop": {"deck": "outgoing", "size": 4}, "key": {"deck": "incoming", "action": "up"},
    "pitch": {"deck": "incoming", "pct": 0.0},
}
CATEGORY_TITLE = {"mix": "Mix", "eq": "EQ e filtro", "fx": "Stem, effetti, loop, key, pitch"}


def _deck(o, i):
    return [("outgoing", f"Deck {o} (uscente)"), ("incoming", f"Deck {i} (entrante)")]


# type -> [(param, kind, options)]; options is a function (out letter, in letter) -> [(value, label)] or a spin range
FIELDS = {
    "crossfader": [("to", "choice", lambda o, i: [("outgoing", f"verso {o}"), ("center", "al centro"),
                                                   ("incoming", f"verso {i}")])],
    "play_incoming": [("sync", "choice", lambda o, i: [(True, "con sync"), (False, "senza sync")])],
    "sync": [("deck", "choice", _deck)],
    "eq": [("deck", "choice", _deck), ("band", "choice", lambda o, i: [("low", "bassi"), ("mid", "medi"), ("high", "alti")]),
           ("pct", "spin", (0, 100, 5, "%"))],
    "filter": [("deck", "choice", _deck), ("pct", "spin", (0, 100, 5, "%"))],
    "stems": [("deck", "choice", _deck), ("mode", "choice", lambda o, i: [
        ("vocal_only", "solo voce"), ("instrumental", "strumentale"), ("no_bass", "senza bassi"), ("reset", "ripristina")])],
    "effect": [("deck", "choice", _deck), ("effect", "choice", lambda o, i: [
        ("echo_out", "Echo Out"), ("echo", "Echo"), ("reverb", "Reverb"), ("brakestart", "BrakeStart"),
        ("backspin", "Backspin"), ("flanger", "Flanger"), ("cut", "Cut")]),
        ("on", "choice", lambda o, i: [(True, "on"), (False, "off")])],
    "loop": [("deck", "choice", _deck), ("size", "choice", lambda o, i: [(4, "4"), (8, "8"), (16, "16"), ("exit", "esci")])],
    "key": [("deck", "choice", _deck), ("action", "choice", lambda o, i: [("up", "+1"), ("down", "-1"), ("reset", "originale")])],
    "pitch": [("deck", "choice", _deck), ("pct", "spin", (-10, 10, 0.2, "%"))],
}


class BlockRow(QWidget):
    edited = Signal()
    removed = Signal(object)

    def __init__(self, block: Block, out_deck: int):
        super().__init__()
        self.block = block
        self.setProperty("blockrow", True)
        o, i = "AB"[out_deck - 1], "AB"[2 - out_deck]
        color = theme.CATEGORY[BLOCKS[block.type].category]
        name = QLabel(f"≡  {BLOCKS[block.type].label}")
        name.setStyleSheet(f"color: {color}; font-weight: 700;")
        name.setToolTip(describe(block, out_deck))
        top = QHBoxLayout()
        top.addWidget(name)
        for key, kind, opts in FIELDS.get(block.type, []):
            top.addWidget(self._field(key, kind, opts, o, i))
        top.addStretch()
        rm = QToolButton(text="✕")
        rm.clicked.connect(lambda: self.removed.emit(self.block))
        self.timing = QComboBox()
        self.timing.addItem("dopo", "after")
        if BLOCKS[block.type].rampable:
            self.timing.addItem("in", "over")
        self.timing.setCurrentIndex(max(self.timing.findData(block.timing), 0))
        self.min = QSpinBox(maximum=59, suffix=" min")
        self.sec = QDoubleSpinBox(maximum=59.5, singleStep=0.5, decimals=1, suffix=" s")
        self.min.setValue(int(block.seconds // 60))
        self.sec.setValue(block.seconds % 60)
        bottom = QHBoxLayout()
        for w in (self.timing, self.min, self.sec):
            bottom.addWidget(w)
        bottom.addStretch()
        bottom.addWidget(rm)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(4)
        lay.addLayout(top)
        lay.addLayout(bottom)
        self.timing.currentIndexChanged.connect(self._timing)
        self.min.valueChanged.connect(self._timing)
        self.sec.valueChanged.connect(self._timing)
        self._rm = rm

    def _field(self, key, kind, opts, o, i) -> QWidget:
        value = self.block.params.get(key)
        if kind == "spin":
            lo, hi, step, suffix = opts
            w = QDoubleSpinBox(minimum=lo, maximum=hi, singleStep=step, decimals=1 if step < 1 else 0, suffix=suffix)
            w.setValue(float(value if value is not None else 0))
            w.valueChanged.connect(lambda v: self._set(key, v if step < 1 else int(v)))
            return w
        w = QComboBox()
        for v, label in opts(o, i):
            w.addItem(label, v)
        if w.findData(value) < 0:  # e.g. a numeric crossfader target edited by hand in the JSON
            w.addItem(f"{value}", value)
        w.setCurrentIndex(w.findData(value))
        w.currentIndexChanged.connect(lambda _: self._set(key, w.currentData()))
        return w

    def _set(self, key, value) -> None:
        self.block.params[key] = value
        self.edited.emit()

    def _timing(self) -> None:
        self.block.timing = self.timing.currentData()
        self.block.seconds = self.min.value() * 60 + self.sec.value()
        self.edited.emit()


class TransitionEditor(QFrame):
    changed = Signal(bool)  # True when the incoming track must be reloaded (its start cue changed)
    profile_saved = Signal(object)  # Profile

    def __init__(self):
        super().__init__()
        self.setObjectName("card")
        self.entry: Entry | None = None
        self._busy = False
        self.title = QLabel()
        self.title.setStyleSheet("font-weight: 700;")
        self.profile = QComboBox()
        self.start_cue, self.offset = QComboBox(), QDoubleSpinBox(minimum=-120, maximum=120, singleStep=0.5, decimals=1, suffix=" s")
        self.in_cue = QComboBox()
        self.starts_at = QLabel()
        self.starts_at.setProperty("muted", True)
        self.list = QListWidget()
        self.list.setDragDropMode(QAbstractItemView.InternalMove)
        self.list.setSpacing(3)
        self.add_btn = QToolButton(text="+ Aggiungi blocco", popupMode=QToolButton.InstantPopup)
        self.add_btn.setMenu(self._add_menu())
        save = QPushButton("Salva come profilo…")
        save.clicked.connect(self._save_profile)
        self.total = QLabel()
        self.total.setStyleSheet("font-weight: 700;")
        head = QHBoxLayout()
        for lab, w in (("Profilo", self.profile), ("Parte a", self.start_cue), ("", self.offset), ("Inizia da", self.in_cue)):
            if lab:
                head.addWidget(QLabel(lab))
            head.addWidget(w)
        foot = QHBoxLayout()
        foot.addWidget(self.add_btn)
        foot.addWidget(save)
        foot.addStretch()
        foot.addWidget(self.total)
        lay = QVBoxLayout(self)
        lay.addWidget(self.title)
        lay.addLayout(head)
        lay.addWidget(self.starts_at)
        lay.addWidget(self.list, 1)
        lay.addLayout(foot)
        self.profile.activated.connect(self._pick_profile)
        self.start_cue.activated.connect(self._start_changed)
        self.offset.valueChanged.connect(self._start_changed)
        self.in_cue.activated.connect(self._incoming_changed)
        self.list.model().rowsMoved.connect(lambda *_: QTimer.singleShot(0, self._reordered))
        self._profiles: dict[str, Profile] = {}
        self._track: Track | None = None
        self._out_deck = 1

    # ---- loading an entry ----
    def show_entry(self, entry: Entry | None, track: Track | None, nxt: Track | None, out_deck: int,
                   profiles: dict[str, Profile], default_profile: str = "classic_mix") -> None:
        self.entry, self._track, self._out_deck, self._profiles = entry, track, out_deck, profiles
        self.setEnabled(bool(entry and track and nxt))
        if not (entry and track):
            self.title.setText("Nessun brano")
            self.list.clear()
            return
        if not nxt:
            self.title.setText(f"«{track.title}» è l'ultimo brano: nessuna transizione")
            self.list.clear()
            return
        if entry.transition is None:
            p = profiles[default_profile]
            entry.transition = Transition(CueRef("end_cue"), CueRef("start_cue"), p.id, p.copy_blocks())
        tr = entry.transition
        o, i = "AB"[out_deck - 1], "AB"[2 - out_deck]
        self.title.setText(f"«{track.title}» (Deck {o}) → «{nxt.title}» (Deck {i})")
        self._busy = True
        self.profile.clear()
        self.profile.addItem("Personalizzata", CUSTOM)
        for p in profiles.values():
            self.profile.addItem(p.label, p.id)
        self.profile.setCurrentIndex(max(self.profile.findData(tr.profile), 0))
        self._fill_cues(self.start_cue, track, "Cue di fine (auto)", tr.start.cue_num)
        self._fill_cues(self.in_cue, nxt, "Cue di inizio (auto)", tr.incoming_cue.cue_num)
        self.offset.setValue(tr.start.offset_s)
        self._busy = False
        self._rebuild()

    @staticmethod
    def _fill_cues(combo: QComboBox, track: Track, auto: str, current) -> None:
        combo.clear()
        combo.addItem(auto, None)
        for c in track.cues:
            combo.addItem(f"Cue {c.num} ({fmt_time(c.pos)})", c.num)
        combo.setCurrentIndex(max(combo.findData(current), 0))

    def _rebuild(self) -> None:
        tr = self.entry.transition
        self.list.clear()
        for b in tr.blocks:
            row = BlockRow(b, self._out_deck)
            row.edited.connect(self._edited)
            row.removed.connect(self._remove)
            item = QListWidgetItem()
            item.setData(Qt.UserRole, b)
            item.setSizeHint(row.sizeHint())
            self.list.addItem(item)
            self.list.setItemWidget(item, row)
        self._update_totals()

    def _update_totals(self) -> None:
        tr = self.entry.transition
        tr.start.start_at_s = transition_start(self._track, tr)
        self.total.setText(f"Durata: {fmt_time(duration(tr.blocks))} ({duration(tr.blocks):.1f} s)")
        self.starts_at.setText(f"La transizione parte a {fmt_time(tr.start.start_at_s)} del brano uscente")

    # ---- edits ----
    def _custom(self) -> None:
        self.entry.transition.profile = CUSTOM
        self.profile.setCurrentIndex(self.profile.findData(CUSTOM))

    def _edited(self) -> None:
        self._custom()
        self._update_totals()
        self.changed.emit(False)

    def _remove(self, block) -> None:
        tr = self.entry.transition
        tr.blocks = [b for b in tr.blocks if b is not block]
        QTimer.singleShot(0, self._rebuild)
        self._edited()

    def _reordered(self) -> None:
        self.entry.transition.blocks = [self.list.item(r).data(Qt.UserRole) for r in range(self.list.count())]
        self._custom()
        self._rebuild()  # setItemWidget loses the widget on a drag: rebuild from the model
        self.changed.emit(False)

    def _pick_profile(self) -> None:
        pid = self.profile.currentData()
        if pid == CUSTOM or pid not in self._profiles:
            return
        tr = self.entry.transition
        tr.profile, tr.blocks = pid, self._profiles[pid].copy_blocks()
        self._rebuild()
        self.changed.emit(False)

    def _start_changed(self) -> None:
        if self._busy:
            return
        tr = self.entry.transition
        tr.start.cue_num, tr.start.offset_s = self.start_cue.currentData(), self.offset.value()
        self._update_totals()
        self.changed.emit(False)

    def _incoming_changed(self) -> None:
        self.entry.transition.incoming_cue.cue_num = self.in_cue.currentData()
        self.changed.emit(True)

    def _add_menu(self) -> QMenu:
        menu = QMenu(self)
        for cat, title in CATEGORY_TITLE.items():
            sub = menu.addMenu(title)
            for type_, d in BLOCKS.items():
                if d.category == cat:
                    sub.addAction(d.label, lambda t=type_: self._add(t))
        return menu

    def _add(self, type_: str) -> None:
        if self.entry and self.entry.transition:
            self.entry.transition.blocks.append(Block(type_, dict(DEFAULTS[type_])))
            self._rebuild()
            self._edited()

    def _save_profile(self) -> None:
        if not (self.entry and self.entry.transition):
            return
        name, ok = QInputDialog.getText(self, "Salva come profilo", "Nome del profilo:")
        if ok and name.strip():
            tr = self.entry.transition
            pid = "user_" + "".join(c if c.isalnum() else "_" for c in name.strip().lower())
            p = Profile(pid, name.strip(), tuple(Block(b.type, dict(b.params), b.timing, b.seconds) for b in tr.blocks))
            tr.profile = pid
            self.profile_saved.emit(p)
