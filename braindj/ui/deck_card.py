"""One deck: cover, title, BPM, times, progress bar with cue markers, play/pause and the transition countdown."""
from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QToolButton, QVBoxLayout, QWidget

from braindj.ui import icons, theme
from braindj.i18n import tr
from braindj.ui.flow import ElidedLabel
from braindj.ui.setlist import fmt_time

COVER = 76
GAP = 12
DECK_COLORS = {"A": "#1e7b96", "B": "#b73841"}  # VirtualDJ's BPM color of each deck


class ProgressBar(QWidget):
    def __init__(self, color: str):
        super().__init__()
        self.color = color  # the played part
        self.setMinimumHeight(39)  # room for the cue numbers above the bar
        self.length, self.pos, self.cues, self.mark = 0.0, 0.0, [], None

    def set_state(self, length, pos, cues, mark) -> None:
        if (length, pos, cues, mark) != (self.length, self.pos, self.cues, self.mark):  # a stopped deck: no repaint
            self.length, self.pos, self.cues, self.mark = length, pos, cues, mark
            self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, y = self.width() - 2, self.height() - 14
        x = lambda s: 1 + (min(max(s / self.length, 0), 1) * w if self.length else 0)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.tok("border")))
        p.drawRoundedRect(QRectF(1, y - 5, w, 10), 5, 5)
        if self.length:
            p.setBrush(QColor(self.color))
            p.drawRoundedRect(QRectF(1, y - 5, x(self.pos) - 1, 10), 5, 5)
            at_mark = lambda pos: self.mark is not None and abs(self.mark - pos) <= 0.05
            font, bold = p.font(), QFont(p.font())
            bold.setBold(True)
            for num, pos in self.cues:  # the cue the transition starts from is bold
                p.setPen(QPen(QColor(theme.cue_color(num)), 4 if at_mark(pos) else 2))
                p.setFont(bold if at_mark(pos) else font)
                p.drawLine(int(x(pos)), int(y - 9), int(x(pos)), int(y + 9))
                p.drawText(QRectF(int(x(pos)) - 10, 0, 20, y - 12), Qt.AlignHCenter | Qt.AlignBottom, str(num))
            # where the outgoing transition starts, unless a cue already marks it
            if self.mark is not None and not any(at_mark(pos) for _, pos in self.cues):
                p.setPen(QPen(QColor(theme.tok("text")), 3))
                p.drawLine(int(x(self.mark)), int(y - 12), int(x(self.mark)), int(y + 12))
            p.setPen(QPen(QColor(theme.tok("text")), 2))
            p.drawLine(int(x(self.pos)), int(y - 10), int(x(self.pos)), int(y + 10))


def _label(text="", muted=False, size=None, bold=False, elide=False) -> QLabel:
    lab = (ElidedLabel if elide else QLabel)(text)
    lab.setProperty("muted", muted)
    if size or bold:  # a style sheet: the app's "* { font-size }" rule would override setFont()
        lab.setStyleSheet((f"font-size: {size}pt;" if size else "") + ("font-weight: 700;" if bold else ""))
    return lab


def _row(*items, mirrored=False, spacing=None, stretch_at=None, free=None) -> QHBoxLayout:
    """Widgets and layouts left to right, or right to left when mirrored. `stretch_at`: the item (index before
    mirroring) that takes the free width; `free`: "start" or "end" (before mirroring) gets it instead."""
    row = QHBoxLayout()
    if spacing is not None:
        row.setSpacing(spacing)
    order = list(enumerate(items))
    if mirrored:
        order.reverse()
        free = {"start": "end", "end": "start"}.get(free)
    if free == "start":
        row.addStretch()
    for k, item in order:
        stretch = 1 if k == stretch_at else 0
        if isinstance(item, QWidget):
            row.addWidget(item, stretch)
        else:
            row.addLayout(item, stretch)
    if free == "end":
        row.addStretch()
    return row


def _column(*widgets, spacing, align=None) -> QVBoxLayout:
    """Widgets stacked and centered vertically; `align` sets their horizontal alignment."""
    col = QVBoxLayout()
    col.setSpacing(spacing)
    col.addStretch()
    for w in widgets:
        col.addWidget(w, alignment=align) if align is not None else col.addWidget(w)
    col.addStretch()
    return col


class DeckCard(QFrame):
    play_clicked = Signal()
    pause_clicked = Signal()  # one button: it asks for the action that is available now

    def __init__(self, letter: str, mirrored: bool = False):
        """mirrored: the right deck, song on the right and tempo on the left."""
        super().__init__()
        self.setObjectName("card")
        self.setProperty("glow", "off")  # always 2 px, so a color change never moves the content
        color = DECK_COLORS[letter]  # on air, the BPM and the play button wear the deck's color
        self.setStyleSheet(f'QFrame#card[glow="ok"] {{ border-color: {color}; }} '
                           f'QLabel[badge="ok"] {{ background: {color}; }} '
                           f'QToolButton#round[active="true"] {{ background: {color}; }}')
        self.cover = QLabel()
        self.cover.setFixedSize(COVER, COVER)
        self.tag = QLabel(f"DECK {letter}")
        self.tag.setObjectName("tag")
        self.tag.setStyleSheet("background: transparent; padding: 0;")  # flush with the cover
        self.title, self.artist = _label(size=14, bold=True, elide=True), _label(muted=True, elide=True)
        self.bpm = _label("–", size=26, bold=True)
        self.bpm.setStyleSheet(self.bpm.styleSheet() + f"color: {color};")
        self.elapsed, self.remaining = _label("0:00", size=13), _label("-0:00", size=13)
        self.bar = ProgressBar(color)
        self.countdown = _label(size=10, bold=True)
        self.countdown.setMinimumHeight(18)  # always takes its row, so an idle deck lines up with a playing one
        self.countdown.setObjectName("countdown")  # its color is in the theme
        self.key, self.pitch, self.live = QLabel(), QLabel(), QLabel()
        for b in (self.key, self.pitch, self.live):
            b.setProperty("badge", "off")
        self.playing = False
        self._shown_play: tuple | None = None  # (playing, theme) the button shows
        self._shown_track: tuple | None = None  # (track path, deck loaded, theme) the title and cover show
        self._track = None
        self.toggle = self._round()
        self.toggle.clicked.connect(lambda: (self.pause_clicked if self.playing else self.play_clicked).emit())
        self._set_playing(False)
        self.live.setAlignment(Qt.AlignCenter)
        # Deck A: tag and state on top, song on the left, tempo on the right; deck B mirrors it.
        # One gap everywhere (GAP) so the card reads as an even grid.
        side = Qt.AlignLeft if mirrored else Qt.AlignRight  # the edge toward the middle of the window
        outer = Qt.AlignRight if mirrored else Qt.AlignLeft
        top = QHBoxLayout()
        top.addWidget(self.live if mirrored else self.tag)
        top.addStretch()
        top.addWidget(self.tag if mirrored else self.live)
        for w in (self.title, self.artist):
            w.setAlignment(outer)
        names = _column(self.title, self.artist, spacing=2)
        badges = _column(self.key, self.pitch, spacing=GAP // 2, align=side)
        bpm = _column(self.bpm, _label("BPM", muted=True), spacing=0, align=side)
        head = _row(self.cover, names, badges, bpm, mirrored=mirrored, spacing=GAP, stretch_at=1)
        times = _row(self.elapsed, self.remaining, stretch_at=0)  # elapsed left, remaining right on both decks
        track = QVBoxLayout()
        track.setSpacing(0)
        track.addLayout(times)
        track.addWidget(self.bar)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*[theme.CARD_MARGIN] * 4)  # same space above the tag and below the countdown
        lay.setSpacing(GAP)
        lay.addLayout(top)
        lay.addLayout(head)
        lay.addLayout(track)
        lay.addWidget(self.toggle, alignment=Qt.AlignCenter)
        lay.addSpacing(4 - GAP)  # the countdown belongs to the button
        lay.addWidget(self.countdown, alignment=Qt.AlignCenter)
        icons.covers().ready.connect(self._cover_ready)

    @staticmethod
    def _round() -> QToolButton:
        b = QToolButton()
        b.setObjectName("round")
        b.setFixedSize(44, 44)
        b.setIconSize(QSize(22, 22))
        b.setCursor(Qt.PointingHandCursor)
        return b

    def _set_playing(self, playing: bool) -> None:
        """Playing: the button offers Pause (and is highlighted); stopped: it offers Play."""
        self.playing = playing
        if self._shown_play == (playing, theme.current()):  # polish is slow: only on a change
            return
        self._shown_play = (playing, theme.current())
        self.toggle.setIcon(icons.icon("pause" if playing else "play", "#ffffff" if playing else theme.tok("text"), 22))
        self.toggle.setToolTip(tr("Pausa") if playing else "Play")
        self.toggle.setProperty("active", playing)
        self.toggle.style().unpolish(self.toggle)
        self.toggle.style().polish(self.toggle)

    def set_glow(self, kind: str) -> None:
        """Border: ok = on air (green), warn = coming in (yellow), off = plain."""
        if self.property("glow") != kind:  # polish is slow: only on a change
            self.setProperty("glow", kind)
            self.style().unpolish(self)
            self.style().polish(self)

    def show_view(self, track, pos, length, bpm, base_bpm, playing, countdown, mark, on_air: bool) -> None:
        """track may be None (a song that is not in the setlist); pos/length/bpm/base_bpm come from telemetry."""
        shown = (track.path if track else None, bool(length), theme.current())
        if shown != self._shown_track:
            self._shown_track, self._track = shown, track
            self.title.setText(track.title if track else (tr("Brano sconosciuto") if length else tr("Deck vuoto")))
            self.artist.setText(track.artist if track else "")
            self.cover.setPixmap(icons.cover(track, COVER, 12))
        self.bpm.setText(f"{bpm:.2f}" if length and bpm else "–")
        pos = pos or 0.0
        self.elapsed.setText(fmt_time(pos))
        self.remaining.setText("-" + fmt_time(max(length - pos, 0)))
        self.bar.set_state(length, pos, [(c.num, c.pos) for c in track.cues] if track else [], mark)
        self.countdown.setText("" if countdown is None else tr("Inizio transizione tra {time}", time=fmt_time(countdown)))
        self._set_playing(bool(playing))
        self.toggle.setEnabled(bool(length))
        if not self.live.minimumWidth():  # first update, the app's style sheet is set by now
            self._fit_live()
        theme.set_badge(self.live, tr("IN ONDA") if on_air else ("PLAY" if playing else "STOP"),
                        "ok" if on_air else ("warn" if playing else "off"))
        theme.set_badge(self.key, track.camelot or "key –" if track else "key –", "off")
        base = base_bpm or (track.bpm if track else None)
        pitch = round((bpm / base - 1) * 100, 1) + 0.0 if base and bpm else None  # + 0.0: no "-0.0%"
        theme.set_badge(self.pitch, "pitch –" if pitch is None else f"pitch {pitch:+.1f}%", "off")

    def _fit_live(self) -> None:
        """One width for every state, so the badge never changes size."""
        widths = []
        for text, kind in ((tr("IN ONDA"), "ok"), ("PLAY", "warn"), ("STOP", "off")):
            theme.set_badge(self.live, text, kind)
            widths.append(self.live.sizeHint().width())
        self.live.setMinimumWidth(max(widths))

    def _cover_ready(self, path: str) -> None:
        if self._track and self._track.path == path:
            self.cover.setPixmap(icons.cover(self._track, COVER, 12))
