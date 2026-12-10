"""Automix OFF | ON switch (OFF = Manual, ON = Automatic): the active side is filled with its color."""
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QLabel, QPushButton, QWidget


class ModeSwitch(QWidget):
    toggled = Signal(bool)  # True = Automatic

    def __init__(self):
        super().__init__()
        self.manual = QPushButton("OFF", checkable=True, checked=True)
        self.auto = QPushButton("ON", checkable=True)
        self.manual.setObjectName("segManual")
        self.auto.setObjectName("segAuto")
        self.manual.setToolTip("BrainDJ osserva soltanto: non invia nessun comando a VirtualDJ")
        self.auto.setToolTip("BrainDJ guida VirtualDJ: segue la scaletta e fa le transizioni")
        group = QButtonGroup(self)
        group.setExclusive(True)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        title = QLabel("Automix")
        title.setStyleSheet("font-weight: 700; margin-right: 8px;")
        lay.addWidget(title)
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
