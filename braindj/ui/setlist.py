"""Setlist table: drag to reorder, current row highlighted."""
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QLabel, QPushButton, QTableView, QVBoxLayout,
                               QWidget)

from braindj import library
from braindj.model import Entry

ID_ROLE = Qt.UserRole + 1
HEADERS = ["#", "Titolo", "Artista", "Durata", "BPM", "Mix"]


def fmt_time(s: float) -> str:
    return f"{int(s) // 60}:{int(s) % 60:02d}"


class SetlistView(QWidget):
    reordered = Signal(list)  # new list[Entry]
    remove_requested = Signal(list)  # rows
    selected = Signal(int)
    play_requested = Signal(int)  # row to start from (the selected one), -1 for the current position

    def __init__(self):
        super().__init__()
        self._entries: list[Entry] = []
        self._rebuilding = False
        self.model = QStandardItemModel(0, len(HEADERS))
        self.model.setHorizontalHeaderLabels(HEADERS)
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setDragDropMode(QAbstractItemView.InternalMove)
        self.table.setDefaultDropAction(Qt.MoveAction)
        self.table.setDragDropOverwriteMode(False)
        self.table.setDropIndicatorShown(True)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setColumnWidth(0, 36)
        self.table.setColumnWidth(1, 240)
        self.table.setColumnWidth(2, 160)
        self.table.setColumnWidth(3, 60)
        self.table.setColumnWidth(4, 50)
        remove = QPushButton("🗑 Rimuovi")
        remove.clicked.connect(self._remove)
        bar = QHBoxLayout()
        bar.addStretch()
        bar.addWidget(remove)
        play = QPushButton("▶  Avvia scaletta")
        play.setObjectName("play")
        play.setToolTip("Passa in automatico e fa partire la scaletta dal brano selezionato")
        play.clicked.connect(lambda: self.play_requested.emit(-1 if self.selected_row() is None else self.selected_row()))
        title = QLabel("Scaletta")
        title.setStyleSheet("font-weight: 700; font-size: 12pt;")
        head = QHBoxLayout()
        head.addWidget(title)
        head.addStretch()
        head.addWidget(play)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(head)
        lay.addWidget(self.table, 1)
        lay.addLayout(bar)
        # An internal move is "insert the dropped row, then remove the source row": sync after the removal.
        self.model.rowsRemoved.connect(lambda *_: QTimer.singleShot(0, self._sync_order))
        self.table.selectionModel().currentRowChanged.connect(lambda cur, _: self.selected.emit(cur.row()))

    def selected_row(self) -> int | None:
        r = self.table.currentIndex().row()
        return r if r >= 0 else None

    def refresh(self, entries: list[Entry], lib: dict[str, library.Track], current: int, labels: dict[str, str]) -> None:
        keep = self.selected_row()
        self._entries, self._rebuilding = list(entries), True
        self.model.setRowCount(0)
        for i, e in enumerate(entries):
            t = lib.get(e.path)
            mix = labels.get(e.transition.profile, "Personalizzata") if e.transition and i < len(entries) - 1 else ""
            cols = [str(i + 1), t.title if t else f"(non trovato) {e.path}", t.artist if t else "",
                    fmt_time(t.length) if t else "", f"{t.bpm:.0f}" if t and t.bpm else "", mix]
            items = [QStandardItem(c) for c in cols]
            items[0].setData(id(e), ID_ROLE)
            for it in items:
                it.setDropEnabled(False)
                if i == current:
                    it.setBackground(QBrush(QColor("#554f8cff")))
                if not t:
                    it.setForeground(QBrush(QColor("#ef4444")))
            self.model.appendRow(items)
        self._rebuilding = False
        if keep is not None and keep < len(entries):
            self.table.selectRow(keep)

    def _sync_order(self) -> None:
        if self._rebuilding:
            return
        by_id = {id(e): e for e in self._entries}
        ids = [self.model.item(r, 0).data(ID_ROLE) for r in range(self.model.rowCount())]
        if len(ids) == len(self._entries) and all(i in by_id for i in ids):
            new = [by_id[i] for i in ids]
            if any(a is not b for a, b in zip(new, self._entries)):
                self.reordered.emit(new)

    def _remove(self) -> None:
        if (r := self.selected_row()) is not None:
            self.remove_requested.emit([r])
