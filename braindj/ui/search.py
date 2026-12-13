"""Library search: a click adds the track to the setlist."""
from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout

from braindj import library
from braindj.ui import icons, theme
from braindj.ui.flow import ElidedLabel
from braindj.i18n import tr


class SearchPanel(QFrame):
    add = Signal(str)  # track path

    def __init__(self):
        super().__init__()
        self.setObjectName("card")
        self._lib: dict[str, library.Track] = {}
        self._used: set[str] = set()
        title = QLabel(tr("Libreria"))
        title.setObjectName("section")
        hint = ElidedLabel(tr("Clicca un brano per aggiungerlo alla scaletta"))
        hint.setProperty("muted", True)
        self.box = QLineEdit(placeholderText=tr("Cerca titolo, artista o file…"), clearButtonEnabled=True)
        self.list = QListWidget()
        self.list.setObjectName("library")
        self.list.setIconSize(QSize(40, 40))
        self.list.setSpacing(1)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setTextElideMode(Qt.ElideRight)
        self.list.setUniformItemSizes(True)  # every row is a cover and two lines: no per-row size pass
        self.warn = QLabel(wordWrap=True)
        self.warn.setObjectName("warn")
        self.warn.hide()
        self.count = ElidedLabel()
        self.count.setProperty("muted", True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*[theme.CARD_MARGIN] * 4)
        head = QHBoxLayout()  # the header row: the card folds to it
        head.addWidget(title)
        head.addStretch()
        lay.addLayout(head)
        lay.addWidget(hint)
        lay.addWidget(self.warn)
        lay.addWidget(self.box)
        lay.addWidget(self.list, 1)
        lay.addWidget(self.count)
        self._typing = QTimer(self, singleShot=True, interval=150, timeout=self._refresh)  # search once typing pauses
        self.box.textChanged.connect(self._typing.start)
        icons.covers().ready.connect(self._cover_ready)
        self.list.itemClicked.connect(lambda it: self.add.emit(it.data(Qt.UserRole)))

    def set_library(self, lib: dict[str, library.Track]) -> None:
        self._lib = lib
        self._refresh()

    def set_online_options(self, names: list[str]) -> None:
        """Warns while VirtualDJ also searches streaming catalogs: BrainDJ loads the first search result."""
        self.warn.setVisible(bool(names))
        self.warn.setText(tr("VirtualDJ cerca anche nei cataloghi online, quindi può caricare la versione in streaming "
                             "invece di quella locale. In VirtualDJ: Impostazioni → Opzioni, cerca {names} e metti «no».",
                             names=", ".join(f"«{n}»" for n in names)))

    def set_used(self, paths: set[str]) -> None:
        if paths != self._used:
            self._used = paths
            self._refresh()

    def _cover_ready(self, path: str) -> None:
        for i in range(self.list.count()):
            it = self.list.item(i)
            if it.data(Qt.UserRole) == path and (t := self._lib.get(path)):
                it.setIcon(QIcon(icons.cover(t, 40, 8)))

    def _refresh(self) -> None:
        self._typing.stop()
        self.list.clear()
        hits = library.search(self._lib, self.box.text()) if self.box.text().strip() else []
        for t in hits:
            bpm = f"{t.bpm:.0f}" if t.bpm else "–"
            text = f"{'✓ ' if t.path in self._used else ''}{t.title}\n{t.artist or '–'} · {bpm} BPM · {len(t.cues)} cue"
            item = QListWidgetItem(QIcon(icons.cover(t, 40, 8)), text)
            item.setData(Qt.UserRole, t.path)
            self.list.addItem(item)
        self.count.setText(tr("{hits} brani (max 50) su {total}", hits=len(hits), total=len(self._lib))
                           if self.box.text().strip() else tr("Scrivi per cercare fra {total} brani", total=len(self._lib)))
