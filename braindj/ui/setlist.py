"""Setlist table: drag the grip to reorder, trash to remove, current row highlighted."""
from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (QAbstractItemView, QFrame, QMenu, QHBoxLayout, QLabel, QPushButton, QStyledItemDelegate,
                               QTableView, QToolButton, QVBoxLayout)

from braindj import library
from braindj.model import Entry
from braindj.ui import icons, theme

CURRENT_ROLE = Qt.UserRole + 2  # True on the cells of the row the engine is on
HEADERS = ["", "#", "Titolo", "Artista", "Durata", "BPM", "Mix", ""]
GRIP, NUM, TITLE, ARTIST, LENGTH, BPM, MIX, TRASH = range(8)
ROW_H, COVER = 56, 40


def fmt_time(s: float) -> str:
    return f"{int(s) // 60}:{int(s) % 60:02d}"


class _RowDelegate(QStyledItemDelegate):
    """Highlights the current row: a style sheet with `::item` rules ignores the items' own background."""

    def paint(self, painter, option, index):
        if index.data(CURRENT_ROLE):
            c = QColor(theme.tok("accent"))
            c.setAlpha(60)
            painter.fillRect(option.rect, c)
        super().paint(painter, option, index)


class _Table(QTableView):
    """Drops are not applied by Qt: it moves cells inside the model, and a drop on any column but the first
    scrambles the rows. Instead the drop only reports where, and the setlist rebuilds the table."""
    moved = Signal(int, int)  # row dragged, row it was dropped before (index in the list before the move)

    def dropEvent(self, ev):
        rows = self.selectionModel().selectedRows()
        y, row = ev.position().toPoint().y(), self.rowAt(ev.position().toPoint().y())
        ev.setDropAction(Qt.IgnoreAction)  # the source must not delete its row: the rebuild does it
        ev.accept()
        self.viewport().update()
        if rows and ev.mimeData().hasFormat(self.model().mimeTypes()[0]):  # a drag of this table's rows
            below = row >= 0 and y > self.visualRect(self.model().index(row, 0)).center().y()
            self.moved.emit(rows[0].row(), self.model().rowCount() if row < 0 else row + below)


class SetlistView(QFrame):
    reordered = Signal(list)  # new list[Entry]
    remove_requested = Signal(list)  # rows
    selected = Signal(int)
    play_requested = Signal()  # play button: from the first song
    play_from_requested = Signal(int)  # "Avvia playlist da qui": from that row, at 0:00
    import_requested = Signal()
    clear_requested = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("card")
        self._entries: list[Entry] = []
        self._rebuilding = False
        self._follow: int | None = None  # id of an entry that was just moved: keep it selected
        self.model = QStandardItemModel(0, len(HEADERS))
        self.model.setHorizontalHeaderLabels(HEADERS)
        self.table = _Table()
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setDragDropMode(QAbstractItemView.InternalMove)
        self.table.setDefaultDropAction(Qt.MoveAction)
        self.table.setDragDropOverwriteMode(False)
        self.table.setDropIndicatorShown(True)
        self.table.setShowGrid(False)
        self.table.setItemDelegate(_RowDelegate(self.table))
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.table.setIconSize(QSize(COVER, COVER))
        self.table.verticalHeader().hide()
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._context_menu)
        self.table.verticalHeader().setDefaultSectionSize(ROW_H)
        self.table.horizontalHeader().setSectionResizeMode(TITLE, self.table.horizontalHeader().ResizeMode.Stretch)
        for col, w in ((GRIP, 44), (NUM, 32), (ARTIST, 170), (LENGTH, 64), (BPM, 52), (MIX, 130), (TRASH, 48)):
            self.table.setColumnWidth(col, w)
        play = self.play = QPushButton("▶  Avvia playlist")
        play.setObjectName("play")
        play.setCursor(Qt.PointingHandCursor)
        play.setToolTip("Passa in automatico e fa partire la scaletta dal primo brano (mette in pausa ciò che sta suonando)")
        play.clicked.connect(self.play_requested)
        imp = QPushButton("Importa playlist…")
        imp.setCursor(Qt.PointingHandCursor)
        imp.setToolTip("Aggiunge in fondo alla scaletta le canzoni di un file .txt (una per riga, es. «Artista - Titolo»)")
        imp.clicked.connect(self.import_requested)
        clear = QPushButton("Svuota")
        clear.setCursor(Qt.PointingHandCursor)
        clear.setToolTip("Toglie tutti i brani dalla scaletta (chiede conferma)")
        clear.clicked.connect(self.clear_requested)
        title = QLabel("Scaletta")
        title.setObjectName("section")
        self.hint = QLabel("Trascina ≡ per cambiare l'ordine")
        self.hint.setProperty("muted", True)
        head = QHBoxLayout()
        head.addWidget(title)
        head.addWidget(self.hint)
        head.addStretch()
        head.addWidget(clear)
        head.addWidget(imp)
        head.addWidget(play)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.addLayout(head)
        lay.addWidget(self.table, 1)
        self.table.moved.connect(self._move)
        self.table.selectionModel().currentRowChanged.connect(lambda cur, _: self.selected.emit(cur.row()))

    def selected_row(self) -> int | None:
        r = self.table.currentIndex().row()
        return r if r >= 0 else None

    def refresh(self, entries: list[Entry], lib: dict[str, library.Track], current: int, labels: dict[str, str],
                default_profile: str = "", on_air: int | None = None) -> None:
        """`on_air` is the row BrainDJ is playing: it cannot be removed (the engine would lose its place)."""
        keep = next((i for i, e in enumerate(entries) if id(e) == self._follow), self.selected_row())
        self._follow = None
        self._entries, self._rebuilding = list(entries), True
        self.model.setRowCount(0)
        grip = icons.icon("grip", theme.tok("muted"), 22, COVER)
        for i, e in enumerate(entries):
            t = lib.get(e.path)
            profile = e.transition.profile if e.transition else default_profile  # no transition yet = the default one
            mix = labels.get(profile, "Personalizzata") if i < len(entries) - 1 else ""
            cols = ["", str(i + 1), t.title if t else f"(non trovato) {e.path}", t.artist if t else "",
                    fmt_time(t.length) if t else "", f"{t.bpm:.0f}" if t and t.bpm else "", mix, ""]
            items = [QStandardItem(c) for c in cols]
            items[GRIP].setIcon(grip)
            items[TITLE].setIcon(icons.cover(t, COVER, 8))
            for col, it in enumerate(items):
                it.setDropEnabled(False)
                if col in (NUM, LENGTH, BPM):
                    it.setForeground(QBrush(QColor(theme.tok("muted"))))
                it.setData(i == current, CURRENT_ROLE)
                if not t:
                    it.setForeground(QBrush(QColor(theme.tok("bad"))))
            self.model.appendRow(items)
            self.table.setIndexWidget(self.model.index(i, TRASH), self._trash_button(id(e), i == on_air))
        self._rebuilding = False
        self.play.setEnabled(bool(entries))
        if keep is not None and keep < len(entries):
            self.table.selectRow(keep)

    def _trash_button(self, entry_id: int, locked: bool) -> QToolButton:
        b = QToolButton()
        b.setEnabled(not locked)
        b.setObjectName("icon")
        b.setProperty("trash", True)
        b.setIcon(icons.icon("trash", theme.tok("muted"), 20))
        b.setIconSize(QSize(20, 20))
        b.setAccessibleName("In onda: non si può togliere" if locked else "Rimuovi dalla scaletta")  # no tooltip: it popped up on every hover
        b.setCursor(Qt.PointingHandCursor)
        b.clicked.connect(lambda: self._remove(entry_id))
        return b

    def _context_menu(self, pos) -> None:
        row = self.table.indexAt(pos).row()
        if row < 0:
            return
        menu = QMenu(self)
        menu.addAction("▶  Avvia playlist da qui", lambda: self.play_from_requested.emit(row))
        menu.exec(self.table.viewport().mapToGlobal(pos))

    def dragging(self) -> bool:
        return self.table.state() == QAbstractItemView.DraggingState

    def _move(self, src: int, dst: int) -> None:
        new = list(self._entries)
        entry = new.pop(src)
        new.insert(dst - (dst > src), entry)
        if any(a is not b for a, b in zip(new, self._entries)):
            self._follow = id(entry)
            self.reordered.emit(new)

    def _remove(self, entry_id: int) -> None:
        row = next((i for i, e in enumerate(self._entries) if id(e) == entry_id), None)
        if row is not None:
            self.remove_requested.emit([row])
