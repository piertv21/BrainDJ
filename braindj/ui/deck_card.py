"""One deck: disc, title, BPM, times, progress bar with cue markers and the transition countdown."""
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from braindj.ui import theme
from braindj.ui.setlist import fmt_time


class ProgressBar(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(40)
        self.length, self.pos, self.cues, self.mark = 0.0, 0.0, [], None

    def set_state(self, length, pos, cues, mark) -> None:
        self.length, self.pos, self.cues, self.mark = length, pos, cues, mark
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, y = self.width() - 2, self.height() - 14
        x = lambda s: 1 + (min(max(s / self.length, 0), 1) * w if self.length else 0)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.tok("border")))
        p.drawRoundedRect(QRectF(1, y - 4, w, 8), 4, 4)
        if self.length:
            p.setBrush(QColor(theme.tok("accent")))
            p.drawRoundedRect(QRectF(1, y - 4, x(self.pos) - 1, 8), 4, 4)
            for num, pos in self.cues:
                p.setPen(QPen(QColor(theme.tok("muted")), 1))
                p.drawLine(int(x(pos)), int(y - 9), int(x(pos)), int(y + 9))
                p.drawText(int(x(pos)) + 3, int(y - 10) + 2, str(num))
            if self.mark is not None:  # where the outgoing transition starts
                p.setPen(QPen(QColor(theme.tok("warn")), 3))
                p.drawLine(int(x(self.mark)), int(y - 12), int(x(self.mark)), int(y + 12))
            p.setPen(QPen(QColor(theme.tok("text")), 2))
            p.drawLine(int(x(self.pos)), int(y - 10), int(x(self.pos)), int(y + 10))


def _label(text="", muted=False, mono=False, size=None, bold=False) -> QLabel:
    lab = QLabel(text)
    lab.setProperty("muted", muted)
    lab.setProperty("mono", mono)
    if size or bold:
        f = lab.font()
        if size:
            f.setPointSize(size)
        f.setBold(bold)
        lab.setFont(f)
    return lab


class DeckCard(QFrame):
    def __init__(self, letter: str):
        super().__init__()
        self.setObjectName("card")
        disc = QLabel(letter, alignment=Qt.AlignCenter)
        disc.setObjectName("disc")
        disc.setFixedSize(56, 56)
        self.title, self.artist = _label(size=13, bold=True), _label(muted=True)
        self.bpm = _label("–", mono=True, size=24, bold=True)
        self.elapsed, self.remaining = _label("0:00", mono=True, size=14), _label("-0:00", mono=True, size=14)
        self.bar = ProgressBar()
        self.countdown = _label(size=12, bold=True)
        self.countdown.setStyleSheet(f"color: {theme.TOKENS['dark']['warn']};")
        self.key, self.pitch, self.live = QLabel(), QLabel(), QLabel()
        for b in (self.key, self.pitch, self.live):
            b.setProperty("badge", "off")
        names = QVBoxLayout()
        names.addWidget(self.title)
        names.addWidget(self.artist)
        head = QHBoxLayout()
        head.addWidget(disc)
        head.addLayout(names, 1)
        head.addWidget(self.bpm)
        head.addWidget(_label("BPM", muted=True))
        times = QHBoxLayout()
        times.addWidget(self.elapsed)
        times.addStretch()
        times.addWidget(self.countdown)
        times.addStretch()
        times.addWidget(self.remaining)
        badges = QHBoxLayout()
        for b in (self.live, self.key, self.pitch):
            badges.addWidget(b)
        badges.addStretch()
        lay = QVBoxLayout(self)
        for part in (head, self.bar, times, badges):
            lay.addWidget(part) if isinstance(part, QWidget) else lay.addLayout(part)

    def show_view(self, track, pos, length, bpm, playing, countdown, mark, on_air: bool) -> None:
        """track may be None (a song that is not in the setlist); pos/length/bpm come from telemetry."""
        self.title.setText(track.title if track else ("Brano sconosciuto" if length else "Deck vuoto"))
        self.artist.setText(track.artist if track else "")
        self.bpm.setText(f"{bpm:.1f}" if length and bpm else "–")
        pos = pos or 0.0
        self.elapsed.setText(fmt_time(pos))
        self.remaining.setText("-" + fmt_time(max(length - pos, 0)))
        self.bar.set_state(length, pos, [(c.num, c.pos) for c in track.cues] if track else [], mark)
        self.countdown.setText("" if countdown is None else f"Inizio transizione tra: {fmt_time(countdown)}")
        theme.set_badge(self.live, "IN ONDA" if on_air else ("PLAY" if playing else "STOP"),
                        "ok" if on_air else ("warn" if playing else "off"))
        theme.set_badge(self.key, track.camelot or "key –" if track else "key –", "off")
        pitch = (bpm / track.bpm - 1) * 100 if track and track.bpm and bpm else None
        theme.set_badge(self.pitch, "pitch –" if pitch is None else f"pitch {pitch:+.1f}%", "off")
