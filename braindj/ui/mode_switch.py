"""Two-segment Manual | Automatic switch: the active side is filled with its color."""
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QPushButton, QWidget


class ModeSwitch(QWidget):
    toggled = Signal(bool)  # True = Automatic

    def __init__(self):
        super().__init__()
        self.manual = QPushButton("MANUALE", checkable=True, checked=True)
        self.auto = QPushButton("AUTOMATICA", checkable=True)
        self.manual.setObjectName("segManual")
        self.auto.setObjectName("segAuto")
        self.manual.setToolTip("BrainDJ osserva soltanto: non invia nessun comando a VirtualDJ")
        self.auto.setToolTip("BrainDJ guida VirtualDJ: segue la scaletta e fa le transizioni")
        group = QButtonGroup(self)
        group.setExclusive(True)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        for b in (self.manual, self.auto):
            b.setProperty("seg", True)
            b.setCursor(b.cursor())
            group.addButton(b)
            lay.addWidget(b)
        self.auto.toggled.connect(self.toggled)

    def isChecked(self) -> bool:
        return self.auto.isChecked()

    def setChecked(self, auto: bool) -> None:
        (self.auto if auto else self.manual).setChecked(True)
