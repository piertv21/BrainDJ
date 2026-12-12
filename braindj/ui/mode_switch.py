"""iPhone-like on/off switch, and the Automix switch built on it (off = Manual, on = Automatic)."""
from PySide6.QtCore import QEasingCurve, QRectF, QSize, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QAbstractButton, QHBoxLayout, QLabel, QWidget

from braindj.ui import theme
from braindj.i18n import tr


class Switch(QAbstractButton):
    """Painted pill with a sliding knob: green when on. Click or Space toggles it."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)
        self._pos = 0.0  # knob: 0 = left (off), 1 = right (on)
        self._key_focus = False  # focus ring only when reached with Tab, not when the window gives it focus
        self._anim = QVariantAnimation(self, duration=220, valueChanged=self._move)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)  # fast start, soft landing
        self.setFixedSize(self.sizeHint())  # a form layout would stretch it into a long, distorted pill
        self.toggled.connect(self._slide)

    def sizeHint(self) -> QSize:
        return QSize(52, 30)

    def focusInEvent(self, ev):
        self._key_focus = ev.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason)
        super().focusInEvent(ev)

    def _slide(self, on: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._pos)
        self._anim.setEndValue(1.0 if on else 0.0)
        self._anim.start()

    def _move(self, v) -> None:
        self._pos = float(v)
        self.update()

    def paintEvent(self, _):
        if self._anim.state() != QVariantAnimation.Running:  # a programmatic change with signals blocked
            self._pos = 1.0 if self.isChecked() else 0.0
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(1, 1, self.width() - 2, self.height() - 2)
        off, on = QColor(theme.tok("border")), QColor(theme.tok("ok"))
        track = QColor.fromRgbF(*(a + (b - a) * self._pos for a, b in zip(off.getRgbF(), on.getRgbF())))
        if not self.isEnabled():
            track.setAlphaF(0.5)
        p.setPen(Qt.NoPen)
        p.setBrush(track)
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        d = r.height() - 4
        knob = QRectF(r.left() + 2 + (r.width() - d - 4) * self._pos, r.top() + 2, d, d)
        p.setBrush(QColor(0, 0, 0, 40))  # soft shadow under the knob
        p.drawEllipse(knob.translated(0, 1))
        p.setBrush(QColor("#ffffff"))
        p.drawEllipse(knob)
        if self.hasFocus() and self._key_focus:
            p.setPen(QColor(theme.tok("accent")))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(r, r.height() / 2, r.height() / 2)


class ModeSwitch(QWidget):
    toggled = Signal(bool)  # True = Automatic

    def __init__(self):
        super().__init__()
        self.switch = Switch()
        self.switch.setAccessibleName("Automix")
        title = QLabel("Automix")
        title.setStyleSheet("font-weight: 700;")
        title.setBuddy(self.switch)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        lay.addWidget(title)
        lay.addWidget(self.switch)
        self.switch.toggled.connect(self._toggled)
        self._toggled(False)

    def _toggled(self, auto: bool) -> None:
        self.setToolTip(tr("Automix ON: BrainDJ guida VirtualDJ, segue la scaletta e fa le transizioni") if auto else
                        tr("Automix OFF: BrainDJ osserva soltanto, non invia nessun comando a VirtualDJ"))
        self.toggled.emit(auto)

    def isChecked(self) -> bool:
        return self.switch.isChecked()

    def setChecked(self, auto: bool) -> None:
        self.switch.setChecked(auto)

    def blockSignals(self, block: bool) -> bool:
        self.switch.blockSignals(block)  # refresh() blocks while it mirrors the engine
        return super().blockSignals(block)
