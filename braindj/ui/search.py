"""Library search: a click adds the track to the setlist."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QLabel, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout, QWidget

from braindj import library


class SearchPanel(QWidget):
    add = Signal(str)  # track path

    def __init__(self):
        super().__init__()
        self._lib: dict[str, library.Track] = {}
        self._used: set[str] = set()
        self.box = QLineEdit(placeholderText="Cerca titolo, artista o file…")
        self.list = QListWidget()
        self.count = QLabel()
        self.count.setProperty("muted", True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.box)
        lay.addWidget(self.list, 1)
        lay.addWidget(self.count)
        self.box.textChanged.connect(self._refresh)
        self.list.itemClicked.connect(lambda it: self.add.emit(it.data(Qt.UserRole)))

    def set_library(self, lib: dict[str, library.Track]) -> None:
        self._lib = lib
        self._refresh()

    def set_used(self, paths: set[str]) -> None:
        self._used = paths
        self._refresh()

    def _refresh(self) -> None:
        self.list.clear()
        hits = library.search(self._lib, self.box.text())
        for t in hits:
            bpm = f"{t.bpm:.0f}" if t.bpm else "–"
            text = f"{'✓ ' if t.path in self._used else ''}{t.title} · {t.artist or '–'} · {bpm} BPM · {len(t.cues)} cue"
            item = QListWidgetItem(text)
            item.setData(Qt.UserRole, t.path)
            self.list.addItem(item)
        self.count.setText(f"{len(hits)} brani (max 50) su {len(self._lib)}")
