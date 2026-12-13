"""Setlist table: drag the grip to reorder, trash to remove, current row highlighted."""
from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (QAbstractItemView, QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu, QPushButton, QStyle,
                               QStyledItemDelegate, QTableView, QVBoxLayout)

from braindj import library
from braindj.model import Entry
from braindj.ui import icons, theme
from braindj.ui.flow import ElidedLabel
from braindj.i18n import tr

CURRENT_ROLE = Qt.UserRole + 2  # True on the cells of the row the engine is on
LOCKED_ROLE = Qt.UserRole + 3  # True on the trash cell of the row on air: it cannot be removed
PLAYED_ROLE = Qt.UserRole + 4  # True on the cells of a song already played: darkened, the engine skips it
HEADERS = ["", "#", "Titolo", "Artista", "Durata", "BPM", "Mix", ""]
GRIP, NUM, TITLE, ARTIST, LENGTH, BPM, MIX, TRASH = range(8)
ROW_H, COVER = 56, 40


def fmt_time(s: float) -> str:
    return f"{int(s) // 60}:{int(s) % 60:02d}"


class _RowDelegate(QStyledItemDelegate):
    """Highlights the current row (a style sheet with `::item` rules ignores the items' own background) and draws
    the trash button: one painted icon instead of a widget per row, which made every rebuild slow."""

    def paint(self, painter, option, index):
        if index.data(CURRENT_ROLE):
            c = QColor(theme.tok("accent"))
            c.setAlpha(60)
            painter.fillRect(option.rect, c)
        super().paint(painter, option, index)
        if index.data(PLAYED_ROLE):
            painter.fillRect(option.rect, QColor(0, 0, 0, 120))
        if index.column() == TRASH:
            locked = bool(index.data(LOCKED_ROLE))
            box = QRectF(0, 0, 30, 30)
            box.moveCenter(QRectF(option.rect).center())
            if option.state & QStyle.State_MouseOver and not locked:
                painter.save()
                painter.setRenderHint(painter.RenderHint.Antialiasing)
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(theme.tok("bad")))
                painter.drawRoundedRect(box, 8, 8)
                painter.restore()
            icons.icon("trash", theme.tok("border" if locked else "muted"), 20).paint(painter, box.toRect())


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
    play_from_requested = Signal(int)  # "Riproduci playlist da qui": that row next (now, at 0:00, if nothing plays)
    import_requested = Signal()
    clear_requested = Signal()
    add_requested = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("card")
        self._entries: list[Entry] = []
        self._follow: int | None = None  # id of an entry that was just moved: keep it selected
        self._lib: dict[str, library.Track] = {}
        self._current: tuple[int | None, int | None] = (None, None)
        self._played: set[int] = set()
        self.model = QStandardItemModel(0, len(HEADERS))
        self.model.setHorizontalHeaderLabels([tr(h) for h in HEADERS])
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
        self.table.clicked.connect(self._clicked)
        self.table.verticalHeader().setDefaultSectionSize(ROW_H)
        self.table.horizontalHeader().setSectionResizeMode(TITLE, self.table.horizontalHeader().ResizeMode.Stretch)
        num_w = self.table.fontMetrics().horizontalAdvance("000") + 28  # three digits + the cell padding
        for col, w in ((GRIP, 44), (NUM, num_w), (ARTIST, 170), (LENGTH, 64), (BPM, 52), (MIX, 130), (TRASH, 48)):
            self.table.setColumnWidth(col, w)
        play = self.play = QPushButton(tr("▶  Avvia playlist"))
        play.setObjectName("play")
        play.setCursor(Qt.PointingHandCursor)
        play.setToolTip(tr("Passa in automatico e fa partire la scaletta dal primo brano (mette in pausa ciò che sta suonando)"))
        play.clicked.connect(self.play_requested)
        imp = QPushButton(tr("Importa playlist…"))
        imp.setCursor(Qt.PointingHandCursor)
        imp.setToolTip(tr("Aggiunge in fondo alla scaletta le canzoni di un file .txt (una per riga, es. «Artista - Titolo»)"))
        imp.clicked.connect(self.import_requested)
        add = QPushButton(tr("+ Aggiungi brano"))
        add.setCursor(Qt.PointingHandCursor)
        add.setToolTip(tr("Cerca nella libreria di VirtualDJ e aggiunge i brani scelti in fondo alla scaletta"))
        add.clicked.connect(self.add_requested)
        clear = QPushButton(tr("Svuota"))
        clear.setCursor(Qt.PointingHandCursor)
        clear.setToolTip(tr("Toglie tutti i brani dalla scaletta (chiede conferma)"))
        clear.clicked.connect(self.clear_requested)
        title = QLabel(tr("Scaletta"))
        title.setObjectName("section")
        self.hint = ElidedLabel(tr("Trascina ≡ per cambiare l'ordine"))
        self.hint.setProperty("muted", True)
        self.filter = QLineEdit(placeholderText=tr("Cerca nella scaletta…"), clearButtonEnabled=True)
        self.filter.setMaximumWidth(240)  # shrinks with the card
        self.filter.setToolTip(tr("Mostra solo i brani con tutte le parole nel titolo, nell'artista o nel nome del file"))
        self.filter.textChanged.connect(self._apply_filter)
        head = QHBoxLayout()  # the header row: the card folds to it
        head.addWidget(title)
        head.addStretch()
        tools = QHBoxLayout()
        tools.addWidget(self.filter)
        tools.addWidget(self.hint, 1)
        for b in (clear, add, imp, play):
            tools.addWidget(b)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*[theme.CARD_MARGIN] * 4)
        lay.addLayout(head)
        lay.addLayout(tools)
        lay.addWidget(self.table, 1)
        self.table.moved.connect(self._move)
        self.table.selectionModel().currentRowChanged.connect(lambda cur, _: self.selected.emit(cur.row()))
        icons.covers().ready.connect(self._cover_ready)

    def selected_row(self) -> int | None:
        r = self.table.currentIndex().row()
        return r if r >= 0 else None

    def refresh(self, entries: list[Entry], lib: dict[str, library.Track], current: int, labels: dict[str, str],
                default_profile: str = "", on_air: int | None = None) -> None:
        """`on_air` is the row BrainDJ is playing: it cannot be removed (the engine would lose its place)."""
        keep = next((i for i, e in enumerate(entries) if id(e) == self._follow), self.selected_row())
        self._follow = None
        self._entries, self._lib = list(entries), lib
        self.table.setUpdatesEnabled(False)
        self.model.setRowCount(0)
        grip = icons.icon("grip", theme.tok("muted"), 22, COVER)
        for i, e in enumerate(entries):
            t = lib.get(e.path)
            profile = e.transition.profile if e.transition else default_profile  # no transition yet = the default one
            mix = (labels.get(profile) or (e.transition and e.transition.custom_name) or tr("Personalizzata")
                   if i < len(entries) - 1 else "")
            cols = ["", str(i + 1), t.title if t else tr("(non trovato) {path}", path=e.path), t.artist if t else "",
                    fmt_time(t.length) if t else "", f"{t.bpm:.0f}" if t and t.bpm else "", mix, ""]
            items = [QStandardItem(c) for c in cols]
            items[GRIP].setIcon(grip)
            items[TITLE].setIcon(icons.cover(t, COVER, 8))
            for col, it in enumerate(items):
                it.setDropEnabled(False)
                if col in (NUM, LENGTH, BPM):
                    it.setForeground(QBrush(QColor(theme.tok("muted"))))
                if not t:
                    it.setForeground(QBrush(QColor(theme.tok("bad"))))
            self.model.appendRow(items)
        self._current, self._played = (None, None), set()
        self.set_current(current, on_air)
        self._apply_filter()
        self.table.setUpdatesEnabled(True)
        self.play.setEnabled(bool(entries))
        if keep is not None and keep < len(entries):
            self.table.selectRow(keep)

    def set_current(self, current: int | None, on_air: int | None) -> None:
        """Highlight the engine's row and lock the one on air, without rebuilding the table."""
        if (current, on_air) == self._current:
            return
        old = self._current
        self._current = (current, on_air)
        for row in {*old, current, on_air} - {None}:
            if row >= self.model.rowCount():
                continue
            for col in range(len(HEADERS)):
                self.model.item(row, col).setData(row == current, CURRENT_ROLE)
            trash = self.model.item(row, TRASH)
            trash.setData(row == on_air, LOCKED_ROLE)
            trash.setData(tr("In onda: non si può togliere") if row == on_air else tr("Rimuovi dalla scaletta"),
                          Qt.AccessibleTextRole)  # no tooltip: it popped up on every hover

    def set_played(self, rows: set[int]) -> None:
        """Darken the rows of the songs already played, without rebuilding the table."""
        if rows == self._played:
            return
        for row in rows ^ self._played:
            for col in range(len(HEADERS)):
                if item := self.model.item(row, col):
                    item.setData(row in rows, PLAYED_ROLE)
        self._played = set(rows)

    def _apply_filter(self) -> None:
        words = self.filter.text().lower().split()
        for i, e in enumerate(self._entries):
            t = self._lib.get(e.path)
            ok = library.matches(t, words) if t else all(w in e.path.lower() for w in words)
            self.table.setRowHidden(i, not ok)

    def _cover_ready(self, path: str) -> None:
        for i, e in enumerate(self._entries):
            if e.path == path and (t := self._lib.get(path)) and i < self.model.rowCount():
                self.model.item(i, TITLE).setIcon(icons.cover(t, COVER, 8))

    def _clicked(self, index) -> None:
        if index.column() == TRASH and not index.data(LOCKED_ROLE):
            self.remove_requested.emit([index.row()])

    def _context_menu(self, pos) -> None:
        row = self.table.indexAt(pos).row()
        if row < 0:
            return
        menu = QMenu(self)
        menu.addAction(tr("▶  Riproduci playlist da qui"), lambda: self.play_from_requested.emit(row))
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
