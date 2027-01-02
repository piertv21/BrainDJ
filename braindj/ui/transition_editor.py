"""Editor of the transition that leaves one track: profile chips, start/incoming cue, draggable block rows, add chips."""
from PySide6.QtCore import QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDoubleSpinBox, QFrame, QHBoxLayout, QInputDialog,
                               QLabel, QListWidget, QListWidgetItem, QMenu, QMessageBox, QPushButton, QStyle, QStyleOption, QToolButton,
                               QVBoxLayout, QWidget)

from braindj import i18n
from braindj.blocks import BLOCKS, STEMS_LABEL, Block, describe, duration
from braindj.engine import SYNC_MAX_RATIO, sync_ok, transition_start, wants_sync
from braindj.library import Track
from braindj.model import CueRef, Entry, Transition
from braindj.profiles import CUSTOM, Profile, default_profile
from braindj.ui import icons, theme
from braindj.ui.flow import ElidedLabel, FlowLayout
from braindj.ui.setlist import fmt_time
from braindj.vdj.shortcuts import LOOPS, SWEEPS

DEFAULTS = {
    "crossfader": {"to": "center"}, "play_incoming": {"sync": True}, "pause_outgoing": {}, "sync": {"deck": "incoming"},
    "melvox": {"deck": "incoming", "pct": 50}, "filter": {"deck": "incoming", "pct": 50},
    "stems": {"deck": "incoming", "mode": "vocal_only"}, "effect": {"deck": "outgoing", "effect": "echo_out", "on": True},
    "sweep": {"fx": 1, "on": True},
    "loop": {"deck": "outgoing", "size": 4}, "key": {"deck": "incoming", "action": "up"},
    "pitch": {"deck": "incoming", "reset": False, "pct": 0.0}, "wait": {},
}


def _deck(o, i):
    return [("outgoing", i18n.tr("{deck} · uscente", deck=o)), ("incoming", i18n.tr("{deck} · entrante", deck=i))]


# type -> [(param, kind, options)]; options is a function (out letter, in letter) -> [(value, label)] or a spin range
FIELDS = {
    "crossfader": [("to", "choice", lambda o, i: [("outgoing", i18n.tr("verso {deck}", deck=o)),
                                                   ("center", i18n.tr("al centro")),
                                                   ("incoming", i18n.tr("verso {deck}", deck=i))])],
    "play_incoming": [("sync", "choice", lambda o, i: [(True, i18n.tr("con sync")), (False, i18n.tr("senza sync"))])],
    "sync": [("deck", "choice", _deck)],
    # both shown as -50..+50 around VirtualDJ's 50% (neutral). Mel/Vox: − = more melody, + = more vocals
    "melvox": [("deck", "choice", _deck), ("pct", "spin", (-50, 50, 5, "", 50))],
    # Filter: − = more bass, + = more treble
    "filter": [("deck", "choice", _deck), ("pct", "spin", (-50, 50, 5, "", 50))],
    "stems": [("deck", "choice", _deck), ("mode", "choice", lambda o, i: [(k, i18n.tr(v)) for k, v in STEMS_LABEL.items()])],
    "effect": [("deck", "choice", _deck), ("effect", "choice", lambda o, i: [
        ("echo_out", "Echo Out"), ("echo", "Echo"), ("reverb", "Reverb"), ("brakestart", i18n.tr("BrakeStart (fa partire il deck)")),
        ("backspin", "Backspin"), ("flanger", "Flanger"), ("cut", "Cut"), ("hp8", "HP 8 (FX Fade)"),
        ("lp8", "LP 8 (FX Fade)"), ("loop_out", "Loop Out (FX Fade)")]),
        ("on", "choice", lambda o, i: [(True, "on"), (False, "off")])],
    "sweep": [("fx", "choice", lambda o, i: [(k, f"FX {k:02}") for k in range(1, SWEEPS + 1)]),
              ("on", "choice", lambda o, i: [(True, "on"), (False, "off")])],
    "loop": [("deck", "choice", _deck), ("size", "choice", lambda o, i: [
        *((size, str(size)) for size in LOOPS), ("exit", i18n.tr("disattiva"))])],
    "key": [("deck", "choice", _deck), ("action", "choice", lambda o, i: [("up", "+1"), ("down", "-1"), ("reset", i18n.tr("originale"))])],
    "pitch": [("deck", "choice", _deck), ("reset", "choice", lambda o, i: [(False, i18n.tr("al valore")), (True, i18n.tr("originale"))]),
              ("pct", "spin", (-15, 15, 0.2, "%"))],
}


def _compact(combo: QComboBox, chars: int = 9) -> QComboBox:
    """Closed combos stay narrow (the text is elided); the popup is as wide as its longest item."""
    combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(chars)
    combo.view().setMinimumWidth(combo.view().sizeHintForColumn(0) + 30)
    return combo


def _chip(text: str, kind: str, checkable: bool = False, color: str | None = None) -> QPushButton:
    b = QPushButton(text, checkable=checkable)
    b.setProperty("chip", kind)
    b.setCursor(Qt.PointingHandCursor)
    if color:
        b.setStyleSheet(f"QPushButton {{ color: {color}; }}")
    return b


class BlockRow(QWidget):
    """One block on a single line: handle, name, its parameters, together-with-previous, when (dopo/in), seconds,
    remove. A block that starts with the previous one is indented under it."""
    edited = Signal()
    removed = Signal(object)

    def __init__(self, block: Block, out_deck: int, first: bool = False):
        super().__init__()
        self.block = block
        self.setProperty("blockrow", True)
        self.setProperty("cat", BLOCKS[block.type].category)
        self.setToolTip(describe(block, out_deck))
        o, i = "AB"[out_deck - 1], "AB"[2 - out_deck]
        grip = QLabel()
        grip.setPixmap(icons.icon("grip", theme.tok("muted"), 16).pixmap(16, 16))
        name = QLabel(i18n.tr(BLOCKS[block.type].label))
        name.setStyleSheet(f"color: {theme.CATEGORY[BLOCKS[block.type].category]}; font-weight: 700;")
        lay = QHBoxLayout(self)
        lay.setSpacing(6)
        self._lay = lay
        lay.addWidget(grip)
        lay.addWidget(name)
        for key, kind, opts in FIELDS.get(block.type, []):
            lay.addWidget(self._field(key, kind, opts, o, i))
        lay.addStretch()
        self.together = QToolButton(checkable=True, text=i18n.tr("∥ insieme"))
        self.together.setObjectName("together")
        self.together.setChecked(block.with_prev and not first)
        self.together.setCursor(Qt.PointingHandCursor)
        self.together.setToolTip(i18n.tr("Parte insieme al blocco sopra invece che dopo (es. crossfader e filtro nello stesso momento)"))
        self.together.toggled.connect(self._together)
        lay.addWidget(self.together)
        self.together.setVisible(not first)  # after addWidget: shown without a parent it flashes as its own window
        self._indent()
        self.timing = QComboBox()
        self.timing.addItem(i18n.tr("dopo"), "after")
        self.timing.setItemData(0, i18n.tr("Aspetta, poi agisce di colpo"), Qt.ToolTipRole)
        if BLOCKS[block.type].rampable:
            self.timing.addItem(i18n.tr("in"), "over")
            self.timing.setItemData(1, i18n.tr("Si sposta gradualmente durante questo tempo"), Qt.ToolTipRole)
        self.timing.setCurrentIndex(max(self.timing.findData(block.timing), 0))
        self.timing.setFixedWidth(72)
        self.sec = QDoubleSpinBox(maximum=3599.5, singleStep=0.5, decimals=1, suffix=" s")
        self.sec.setValue(block.seconds)
        self.sec.setFixedWidth(88)
        rm = QToolButton()
        rm.setObjectName("icon")
        rm.setProperty("trash", True)
        rm.setIcon(icons.icon("trash", theme.tok("muted"), 16))
        rm.setToolTip(i18n.tr("Togli il blocco"))
        rm.clicked.connect(lambda: self.removed.emit(self.block))
        for w in (self.timing, self.sec, rm):
            lay.addWidget(w)
        self.timing.currentIndexChanged.connect(self._timing)
        self.sec.valueChanged.connect(self._timing)
        self._progress: float | None = None  # while the transition plays this block: 0..1

    def set_run(self, progress: float | None) -> bool:
        """Highlight while the transition (or its preview) plays: None = not yet, 0..1 = acting, 1 = done.
        Returns True when the block has just started."""
        state = "" if progress is None else ("done" if progress >= 1 else "active")
        started = state == "active" and self.property("run") != "active"
        self._progress = progress
        if self.property("run") != state:  # polish is slow: only on a change
            self.setProperty("run", state)
            self.style().unpolish(self)
            self.style().polish(self)
        if state == "active":
            self.update()
        return started

    def paintEvent(self, ev):
        opt = QStyleOption()
        opt.initFrom(self)
        p = QPainter(self)
        self.style().drawPrimitive(QStyle.PE_Widget, opt, p, self)  # the style sheet background and border
        if self._progress is not None and self._progress < 1:  # how far the ramp or the wait has gone
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.tok("accent")))
            p.drawRoundedRect(QRectF(6, self.height() - 4, (self.width() - 12) * self._progress, 3), 1.5, 1.5)

    def _field(self, key, kind, opts, o, i) -> QWidget:
        value = self.block.params.get(key, DEFAULTS[self.block.type].get(key))
        if kind == "spin":
            lo, hi, step, suffix, base = (*opts, 0)[:5]  # base: stored value shown as 0
            w = QDoubleSpinBox(minimum=lo, maximum=hi, singleStep=step, decimals=1 if step < 1 else 0, suffix=suffix)
            w.setValue(float(value if value is not None else base) - base)
            w.setFixedWidth(84)
            if base and self.block.type == "melvox":
                w.setToolTip(i18n.tr("0 = normale · verso − più melodia (−50 = solo melodia) · verso + più voce (+50 = solo voce)"))
            elif base:
                w.setToolTip(i18n.tr("0 = nessuna modifica · verso − più bassi · verso + più alti"))
            w.valueChanged.connect(lambda v: self._set(key, v + base if step < 1 else int(v) + base))
            return w
        w = QComboBox()
        for v, label in opts(o, i):
            w.addItem(label, v)
        if w.findData(value) < 0:  # e.g. a numeric crossfader target edited by hand in the JSON
            w.addItem(f"{value}", value)
        w.setCurrentIndex(w.findData(value))
        w.currentIndexChanged.connect(lambda _: self._set(key, w.currentData()))
        return _compact(w)

    def _set(self, key, value) -> None:
        self.block.params[key] = value
        self.edited.emit()

    def _indent(self) -> None:
        self._lay.setContentsMargins(34 if self.together.isChecked() else 10, 3, 8, 3)

    def _together(self, on: bool) -> None:
        self.block.with_prev = on
        self._indent()
        self.edited.emit()

    def _timing(self) -> None:
        self.block.timing = self.timing.currentData()
        self.block.seconds = self.sec.value()
        self.edited.emit()


class TransitionEditor(QFrame):
    changed = Signal(bool)  # True when the incoming track must be reloaded (its start cue changed)
    profile_saved = Signal(object)  # Profile
    profile_renamed = Signal(str, str)  # id, new name
    profile_updated = Signal(str, list)  # id, its new blocks
    profile_deleted = Signal(str)  # id
    preview_toggled = Signal(bool)
    record_toggled = Signal(bool)

    def __init__(self):
        super().__init__()
        self.setObjectName("card")
        self.entry: Entry | None = None
        self._busy = False
        self._profiles: dict[str, Profile] = {}
        self._chips: dict[str, QPushButton] = {}
        self._track: Track | None = None
        self._next: Track | None = None
        self._out_deck = 1
        self._default_profile = ""
        self.title = ElidedLabel()
        self.title.setAlignment(Qt.AlignCenter)
        self.title.setStyleSheet("font-weight: 700;")
        self.total = QLabel(alignment=Qt.AlignCenter)
        self.total.setStyleSheet("font-weight: 700;")
        self.chips = QWidget()
        self.chips.setLayout(FlowLayout(spacing=6))
        self.start_cue, self.offset = QComboBox(), QDoubleSpinBox(minimum=-120, maximum=120, singleStep=0.5, decimals=1, suffix=" s")
        self.in_cue = QComboBox()
        self.offset.setToolTip(i18n.tr("Anticipa (−) o ritarda (+) la partenza rispetto al cue"))
        self.starts_at = QLabel()
        self.starts_at.setProperty("muted", True)
        self.sync_warn = QLabel(wordWrap=True)
        self.sync_warn.setObjectName("warn")
        self.sync_warn.hide()
        self.list = QListWidget()
        self.list.setDragDropMode(QAbstractItemView.InternalMove)
        self.list.setSpacing(3)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)  # only when the card is narrower than a row
        self.list.setResizeMode(QListWidget.Adjust)
        self.adders = QWidget()
        adders = FlowLayout(self.adders, spacing=5)
        plus = QLabel(i18n.tr("Aggiungi"))
        plus.setProperty("muted", True)
        adders.addWidget(plus)
        for type_, d in BLOCKS.items():
            b = _chip("+ " + i18n.tr(d.label), "add", color=theme.CATEGORY[d.category])
            b.clicked.connect(lambda _=False, t=type_: self._add(t))
            adders.addWidget(b)
        self.preview = QPushButton("▶  Preview", checkable=True)
        self.preview.setObjectName("preview")
        self.preview.setCursor(Qt.PointingHandCursor)
        self.preview.setToolTip(i18n.tr("Prova questa transizione: il brano riparte qualche secondo prima (vedi Impostazioni), "
                                        "la transizione suona e dopo 3 s ricomincia (il brano entrante torna al suo punto di "
                                        "partenza). Spegni per proseguire; a transizione in corso la interrompe subito e "
                                        "passa in manuale (Automix OFF)."))
        self.preview.toggled.connect(self._preview_text)
        self.preview.toggled.connect(self.preview_toggled)
        self.record = QPushButton(checkable=True)
        self.record.setCursor(Qt.PointingHandCursor)
        self.record.setToolTip(i18n.tr("Registra un mix fatto a mano in VirtualDJ (modalità manuale): premi, mixa i due brani, "
                                       "poi premi Stop. BrainDJ propone le tue mosse come blocchi di questa transizione."))
        self._record_text(False)
        self.record.toggled.connect(self._record_text)
        self.record.toggled.connect(self.record_toggled)
        self.save = QPushButton()  # shown only while the blocks differ from the saved version
        self.save.setObjectName("save")
        self.save.clicked.connect(self._save)
        self.save_song = QPushButton(i18n.tr("Salva solo per questo brano"))
        self.save_song.setObjectName("save_song")
        self.save_song.setToolTip(i18n.tr("Salva queste modifiche come transizione personalizzata di questo brano: "
                                          "il profilo non cambia"))
        self.save_song.clicked.connect(self._save_for_song)
        self.discard = QPushButton(i18n.tr("Annulla modifiche"))
        self.discard.setObjectName("discard")
        self.discard.setToolTip(i18n.tr("Scarta le modifiche non salvate e torna alla versione salvata"))
        self.discard.clicked.connect(self.revert)
        for b in (self.save, self.save_song, self.discard):
            b.setCursor(Qt.PointingHandCursor)
            b.hide()
        head = QHBoxLayout()  # the header row: the card folds to it
        section = QLabel(i18n.tr("Transizione"))
        section.setObjectName("section")
        head.addWidget(section)
        head.addStretch()
        actions = QWidget()  # wraps when the card is narrow: the save buttons do not widen it
        buttons = FlowLayout(actions, spacing=8, right=True)
        for b in (self.save, self.save_song, self.discard, self.record, self.preview):
            buttons.addWidget(b)
        cues = QWidget()  # wraps to two rows when the card is narrow
        flow = FlowLayout(cues, spacing=8, last_right=True)  # the next song's start on the right
        self.start_cue.setToolTip(i18n.tr("Punto di questo brano in cui inizia il mix"))
        self.in_cue.setToolTip(i18n.tr("Punto da cui parte il prossimo brano quando entra nel mix"))
        for label, group in ((i18n.tr("La transizione inizia a:"), (_compact(self.start_cue, 19), self.offset,
                                                                          self.starts_at)),
                             (i18n.tr("Il prossimo brano parte a:"), (_compact(self.in_cue, 19),))):
            box = QWidget()  # the label above its controls: the long label does not widen the card
            col = QVBoxLayout(box)
            col.setContentsMargins(0, 0, 0, 0)
            col.setSpacing(2)
            right = len(group) == 1  # the next song's start: label and selector aligned right
            col.addWidget(QLabel(label), alignment=Qt.AlignRight if right else Qt.AlignLeft)
            row = QHBoxLayout()
            row.setSpacing(6)
            if right:
                row.addStretch(1)
            for w in group:
                row.addWidget(w)
            if not right:
                row.addStretch(1)
            col.addLayout(row)
            flow.addWidget(box)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*[theme.CARD_MARGIN] * 4)
        lay.setSpacing(8)
        lay.addLayout(head)
        lay.addWidget(actions)
        lay.addWidget(self.title)
        lay.addWidget(self.total)
        lay.addWidget(self.chips)
        lay.addWidget(cues)
        lay.addWidget(self.sync_warn)
        lay.addWidget(self.list, 1)
        lay.addWidget(self.adders)
        self.start_cue.activated.connect(self._start_changed)
        self.offset.valueChanged.connect(self._start_changed)
        self.in_cue.activated.connect(self._incoming_changed)
        self.list.model().rowsMoved.connect(lambda *_: QTimer.singleShot(0, self._reordered))

    def set_previewing(self, on: bool) -> None:
        if self.preview.isChecked() != on:
            self.preview.blockSignals(True)
            self.preview.setChecked(on)
            self.preview.blockSignals(False)
            self._preview_text(on)

    def set_recording(self, on: bool, allowed: bool) -> None:
        """`allowed`: Manual mode (in Automatic BrainDJ's own commands would be recorded)."""
        self.record.setEnabled(allowed or on)
        if self.record.isChecked() != on:
            self.record.blockSignals(True)
            self.record.setChecked(on)
            self.record.blockSignals(False)
            self._record_text(on)

    def _record_text(self, on: bool) -> None:
        self.record.setText(i18n.tr("■  Stop") if on else i18n.tr("●  Registra"))

    def _preview_text(self, on: bool) -> None:
        self.preview.setText(i18n.tr("■  Ferma preview") if on else "▶  Preview")

    # ---- loading an entry ----
    def show_entry(self, entry: Entry | None, track: Track | None, nxt: Track | None, out_deck: int,
                   profiles: dict[str, Profile], default_profile_id: str = "classic_mix") -> None:
        self.entry, self._track, self._next, self._out_deck, self._profiles = entry, track, nxt, out_deck, profiles
        self._default_profile = default_profile_id
        head = self.layout().itemAt(0).layout()
        for w in self.findChildren(QWidget, options=Qt.FindDirectChildrenOnly):
            if head.indexOf(w) < 0:  # not the header: its fold button works with no transition too
                w.setEnabled(bool(entry and track and nxt))
        self.sync_warn.hide()
        for b in (self.save, self.save_song, self.discard):
            b.hide()
        if not (entry and track):
            self.title.setText(i18n.tr("Nessun brano"))
            self.total.setText("")
            self.list.clear()
            return
        if not nxt:
            self.title.setText(i18n.tr("«{title}» è l'ultimo brano: nessuna transizione", title=track.title))
            self.total.setText("")
            self.list.clear()
            return
        if entry.transition is None:
            p = default_profile(profiles, default_profile_id)
            entry.transition = Transition(CueRef("end_cue"), CueRef("start_cue"), p.id, p.copy_blocks())
        tr = entry.transition
        o, i = "AB"[out_deck - 1], "AB"[2 - out_deck]
        self.title.setText(f"«{track.title}» (Deck {o}) → «{nxt.title}» (Deck {i})")
        self._busy = True
        self._fill_chips()
        end, start = track.end_cue, nxt.start_cue  # "auto" names the point it resolves to
        self._fill_cues(self.start_cue, track, i18n.tr("Cue di fine (auto, {time})", time=fmt_time(end.pos)) if end
                        else i18n.tr("Fine brano (auto)"), tr.start.cue_num,
                        i18n.tr("Fine brano ({time})", time=fmt_time(track.real_end or track.length)))
        self._fill_cues(self.in_cue, nxt, i18n.tr("Cue di inizio (auto, {time})", time=fmt_time(start.pos)) if start
                        else i18n.tr("Inizio brano (auto)"),
                        tr.incoming_cue.cue_num, i18n.tr("Inizio brano (0:00)"))
        self.offset.setValue(tr.start.offset_s)
        self._busy = False
        self._rebuild()

    def _fill_chips(self) -> None:
        """One pill per profile, then this song's custom transition (its own color) when it has one."""
        tr = self.entry.transition
        flow = self.chips.layout()
        while flow.count():
            flow.takeAt(0).widget().deleteLater()
        self._chips = {}
        pills = [(p.id, p.label, "profile") for p in self._profiles.values()]
        if tr.custom is not None:
            pills.append((CUSTOM, self._custom_label(), "custom"))
        for pid, label, kind in pills:
            b = _chip(label, kind, checkable=True)
            b.clicked.connect(lambda _=False, pid=pid: self._pick_profile(pid))
            b.setToolTip(i18n.tr("Clic: usa questo profilo · tasto destro: rinomina o elimina") if kind == "profile"
                         else i18n.tr("Transizione personalizzata di questo brano · tasto destro: rinomina o elimina"))
            b.setContextMenuPolicy(Qt.CustomContextMenu)
            b.customContextMenuRequested.connect(lambda pos, pid=pid, b=b: self._pill_menu(pid, b.mapToGlobal(pos)))
            self._chips[pid] = b
            flow.addWidget(b)
        new = _chip(i18n.tr("Nuovo profilo…"), "ghost")
        new.setToolTip(i18n.tr("Salva i blocchi di questa transizione come nuovo profilo"))
        new.clicked.connect(self._save_profile)
        flow.addWidget(new)
        self._mark_profile(tr.profile)

    def _custom_label(self) -> str:
        return self.entry.transition.custom_name or i18n.tr("Personalizzata")

    def _mark_profile(self, pid: str) -> None:
        for key, b in self._chips.items():
            b.setChecked(key == pid)
        self._show_save()

    def _show_save(self) -> None:
        tr = self.entry.transition
        dirty = tr.dirty(self._profiles)
        on_profile = tr.profile != CUSTOM
        self.save.setText(i18n.tr("Salva nel profilo") if on_profile else i18n.tr("Salva"))
        self.save.setToolTip(i18n.tr("Salva le modifiche nel profilo: valgono per tutti i brani che lo usano") if on_profile
                             else i18n.tr("Salva le modifiche nella transizione personalizzata di questo brano"))
        self.save.setVisible(dirty)
        self.save_song.setVisible(dirty and on_profile)
        self.discard.setVisible(dirty)

    def _pill_label(self) -> str:
        tr = self.entry.transition
        return self._custom_label() if tr.profile == CUSTOM else self._profiles[tr.profile].label

    def confirm_discard(self) -> bool:
        """Before leaving unsaved edits: True = go on (the caller then reverts), False = stay."""
        tr = self.entry.transition if self.entry else None
        if tr is None or not tr.dirty(self._profiles):
            return True
        text = (i18n.tr("Hai modificato «{name}» senza salvare. Vuoi annullare le modifiche?\n\n"
                        "Per tenerle, premi «Continua a modificare» e poi «Salva nel profilo» (vale per tutti i brani "
                        "che lo usano) o «Salva solo per questo brano».", name=self._pill_label())
                if tr.profile != CUSTOM else
                i18n.tr("Hai modificato «{name}» senza salvare. Vuoi annullare le modifiche?\n\n"
                        "Per tenerle, premi «Continua a modificare» e poi «Salva».", name=self._pill_label()))
        return theme.confirm(self, i18n.tr("Modifiche non salvate"), text, i18n.tr("Annulla modifiche"),
                             i18n.tr("Continua a modificare"), QMessageBox.Warning)

    def revert(self) -> None:
        """Back to the saved version of the pill in use."""
        tr = self.entry.transition if self.entry else None
        if tr is not None and tr.dirty(self._profiles):
            tr.blocks = [b.copy() for b in tr.saved_blocks(self._profiles)]
            self._rebuild()
            self._show_save()
            self.changed.emit(False)

    @staticmethod
    def _fill_cues(combo: QComboBox, track: Track, auto: str, current, song_edge: str) -> None:
        """song_edge: the label of choice 0 (start of the song for the next one, end of the song for this one)."""
        combo.clear()
        combo.addItem(auto, None)
        combo.addItem(song_edge, 0)
        for c in track.cues:
            combo.addItem(icons.icon("dot", theme.cue_color(c.num), 12), f"Cue {c.num} ({fmt_time(c.pos)})", c.num)
        combo.setCurrentIndex(max(combo.findData(current), 0))
        combo.view().setMinimumWidth(combo.view().sizeHintForColumn(0) + 30)  # the closed combo is compact

    def _rebuild(self) -> None:
        tr = self.entry.transition
        self.list.clear()
        for k, b in enumerate(tr.blocks):
            row = BlockRow(b, self._out_deck, first=k == 0)
            row.edited.connect(self._edited)
            row.removed.connect(self._remove)
            item = QListWidgetItem()
            item.setData(Qt.UserRole, b)
            # minimum width, not the preferred one: the row then follows the list width (a scroll bar narrows it)
            item.setSizeHint(QSize(row.minimumSizeHint().width(), row.sizeHint().height()))
            self.list.addItem(item)
            self.list.setItemWidget(item, row)
        self._update_totals()

    def set_activity(self, activity: dict[int, float | None]) -> None:
        """Engine.block_activity() for this transition ({} = it is not playing)."""
        for r in range(self.list.count()):
            item = self.list.item(r)
            row = self.list.itemWidget(item)
            if row and row.set_run(activity.get(id(row.block))):
                self.list.scrollToItem(item)  # follow the block that is acting

    def _update_totals(self) -> None:
        tr = self.entry.transition
        tr.start.start_at_s = transition_start(self._track, tr)
        self.total.setText(i18n.tr("Durata {time} ({seconds:.1f} s)", time=fmt_time(duration(tr.blocks)),
                                   seconds=duration(tr.blocks)))
        self.starts_at.setText(f"→ {fmt_time(tr.start.start_at_s)}")
        self.starts_at.setToolTip(i18n.tr("Punto di questo brano in cui inizia il mix"))
        a, b = self._track.bpm, self._next.bpm
        warns = []
        if bool(a and b) and wants_sync(tr.blocks) and not sync_ok(a, b):
            warns.append(i18n.tr(
                "I BPM dei due brani ({bpm_out:.0f} → {bpm_in:.0f}) differiscono più del {limit:.0f}%: il sync "
                "può portare il brano entrante a un multiplo del tempo (es. doppio). Valuta un mix senza sync.", bpm_out=a, bpm_in=b, limit=(SYNC_MAX_RATIO - 1) * 100))
        if not any(x.type == "play_incoming" or (x.type == "effect" and x.params.get("effect") == "brakestart"
                                                 and x.params.get("on", True) and x.params.get("deck") == "incoming")
                   for x in tr.blocks):
            warns.append(i18n.tr("Nessun blocco avvia il brano entrante: aggiungi «Avvia entrante», o partirà "
                                 "solo a mix finito."))
        self.sync_warn.setText("\n\n".join(warns))
        self.sync_warn.setVisible(bool(warns))

    # ---- edits ----
    def _edited(self) -> None:
        self._show_save()
        self._update_totals()
        self.changed.emit(False)

    def _remove(self, block) -> None:
        tr = self.entry.transition
        tr.blocks = [b for b in tr.blocks if b is not block]
        QTimer.singleShot(0, self._rebuild)
        self._edited()

    def _reordered(self) -> None:
        self.entry.transition.blocks = [self.list.item(r).data(Qt.UserRole) for r in range(self.list.count())]
        self._show_save()
        self._rebuild()  # setItemWidget loses the widget on a drag: rebuild from the model
        self.changed.emit(False)

    def _pick_profile(self, pid: str) -> None:
        """Click on a pill: a profile, or CUSTOM = this song's own transition."""
        tr = self.entry.transition if self.entry else None
        if tr is None:
            return
        known = tr.custom is not None if pid == CUSTOM else pid in self._profiles
        if pid == tr.profile or not known or not self.confirm_discard():
            self._mark_profile(tr.profile)  # a click toggles the pill: put the marks back
            return
        self._use(pid)

    def _use(self, pid: str) -> None:
        tr = self.entry.transition
        tr.profile = pid
        tr.blocks = [b.copy() for b in tr.custom] if pid == CUSTOM else self._profiles[pid].copy_blocks()
        self._mark_profile(pid)
        self._rebuild()
        self.changed.emit(False)

    def _save(self) -> None:
        tr = self.entry.transition
        if tr.profile == CUSTOM:
            tr.custom = [b.copy() for b in tr.blocks]
            self._show_save()
            self.changed.emit(False)
        else:
            self.profile_updated.emit(tr.profile, tr.blocks)  # every song on this profile gets the blocks

    def _save_for_song(self) -> None:
        tr = self.entry.transition
        if tr.custom is not None and QMessageBox.question(
                self, self._custom_label(),
                i18n.tr("Questo brano ha già la transizione personalizzata «{name}»: la sostituisco con queste modifiche?",
                        name=self._custom_label()),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        tr.custom, tr.profile = [b.copy() for b in tr.blocks], CUSTOM
        self._fill_chips()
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

    def _add(self, type_: str) -> None:
        if self.entry and self.entry.transition:
            self.entry.transition.blocks.append(Block(type_, dict(DEFAULTS[type_])))
            self._rebuild()
            self._edited()
            self.list.scrollToBottom()

    def _pill_menu(self, pid: str, at) -> None:
        tr = self.entry.transition if self.entry else None
        if tr is None or (pid != CUSTOM and pid not in self._profiles):
            return
        menu = QMenu(self)
        rename = menu.addAction(i18n.tr("Rinomina…"))
        delete = menu.addAction(i18n.tr("Elimina"))
        chosen = menu.exec(at)
        if pid == CUSTOM:
            self._custom_menu(chosen, rename, delete)
            return
        label = self._profiles[pid].label
        if chosen is rename:
            name, ok = QInputDialog.getText(self, i18n.tr("Rinomina profilo"), i18n.tr("Nome del profilo:"), text=label)
            if ok and name.strip() and name.strip() != label:
                self.profile_renamed.emit(pid, name.strip())
        elif chosen is delete and QMessageBox.question(
                self, label, i18n.tr("Elimino il profilo «{name}»? I brani che lo usano passano al profilo predefinito; "
                                     "le loro transizioni personalizzate restano.", name=label),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            self.profile_deleted.emit(pid)

    def _custom_menu(self, chosen, rename, delete) -> None:
        tr, label = self.entry.transition, self._custom_label()
        if chosen is rename:
            name, ok = QInputDialog.getText(self, i18n.tr("Rinomina transizione"), i18n.tr("Nome della transizione:"),
                                            text=label)
            if ok and name.strip():
                tr.custom_name = name.strip()
                self._fill_chips()
                self.changed.emit(False)
        elif chosen is delete and QMessageBox.question(
                self, label, i18n.tr("Elimino la transizione personalizzata «{name}» di questo brano?", name=label),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            tr.custom, tr.custom_name = None, ""
            if tr.profile == CUSTOM:  # it was in use: the default profile takes over
                p = default_profile(self._profiles, self._default_profile)
                if p.id == CUSTOM:  # no profile at all: a transition is still needed
                    tr.custom = p.copy_blocks()
                self._fill_chips()
                self._use(p.id)
            else:
                self._fill_chips()
                self.changed.emit(False)

    def _save_profile(self) -> None:
        if not (self.entry and self.entry.transition):
            return
        name, ok = QInputDialog.getText(self, i18n.tr("Salva come profilo"), i18n.tr("Nome del profilo:"))
        if ok and name.strip():
            tr = self.entry.transition
            base = pid = "user_" + "".join(c if c.isalnum() else "_" for c in name.strip().lower())
            n = 1
            while pid in self._profiles:  # a new profile never replaces one that exists
                n += 1
                pid = f"{base}_{n}"
            p = Profile(pid, name.strip(), tuple(b.copy() for b in tr.blocks))
            tr.profile = pid
            self.profile_saved.emit(p)
