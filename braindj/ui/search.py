"""Add tracks: search the library, tick songs, append them to the setlist."""
from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout

from braindj import library
from braindj.ui import icons
from braindj.ui.flow import ElidedLabel
from braindj.i18n import tr


class AddTracksDialog(QDialog):
    """`paths()` after accept: the ticked songs, in the order they were ticked (ticks survive a new search)."""

    def __init__(self, parent, lib: dict[str, library.Track], used: set[str], online: list[str]):
        super().__init__(parent, windowTitle=tr("Aggiungi brano"))
        self.resize(560, 640)
        self._lib, self._used = lib, used
        self._checked: list[str] = []
        hint = ElidedLabel(tr("Spunta i brani da aggiungere in fondo alla scaletta"))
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
        self.warn.setVisible(bool(online))  # BrainDJ loads the first search result of VirtualDJ
        self.warn.setText(tr("VirtualDJ cerca anche nei cataloghi online, quindi può caricare la versione in streaming "
                             "invece di quella locale. In VirtualDJ: Impostazioni → Opzioni, cerca {names} e metti «no».",
                             names=", ".join(f"«{n}»" for n in online)))
        self.count = ElidedLabel()
        self.count.setProperty("muted", True)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.buttons.button(QDialogButtonBox.Cancel).setText(tr("Annulla"))
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        for w in (hint, self.warn, self.box):
            lay.addWidget(w)
        lay.addWidget(self.list, 1)
        lay.addWidget(self.count)
        lay.addWidget(self.buttons)
        self._typing = QTimer(self, singleShot=True, interval=150, timeout=self._refresh)  # search once typing pauses
        self.box.textChanged.connect(self._typing.start)
        icons.covers().ready.connect(self._cover_ready)
        self._box_hit = None  # the item whose box this very click ticked
        self.list.itemChanged.connect(self._ticked)
        self.list.itemClicked.connect(self._row_clicked)
        self._refresh()

    def _row_clicked(self, item: QListWidgetItem) -> None:
        """The whole row ticks, not only its box (a click on the box already did)."""
        if self._box_hit is not item:
            item.setCheckState(Qt.Unchecked if item.checkState() == Qt.Checked else Qt.Checked)

    def paths(self) -> list[str]:
        return list(self._checked)

    def _ticked(self, item: QListWidgetItem) -> None:
        path, on = item.data(Qt.UserRole), item.checkState() == Qt.Checked
        if on and path not in self._checked:
            self._checked.append(path)
        elif not on and path in self._checked:
            self._checked.remove(path)
        self._box_hit = item
        QTimer.singleShot(0, self, lambda: setattr(self, "_box_hit", None))  # the click that follows is the same one
        self._show_count()

    def _show_count(self) -> None:
        ok = self.buttons.button(QDialogButtonBox.Ok)
        ok.setText(tr("Aggiungi ({n})", n=len(self._checked)))
        ok.setEnabled(bool(self._checked))

    def _cover_ready(self, path: str) -> None:
        for i in range(self.list.count()):
            it = self.list.item(i)
            if it.data(Qt.UserRole) == path and (t := self._lib.get(path)):
                it.setIcon(QIcon(icons.cover(t, 40, 8)))

    def _refresh(self) -> None:
        self._typing.stop()
        self.list.blockSignals(True)  # restoring the ticks is not a tick
        self.list.clear()
        hits = library.search(self._lib, self.box.text()) if self.box.text().strip() else []
        for t in hits:
            bpm = f"{t.bpm:.0f}" if t.bpm else "–"
            text = f"{'✓ ' if t.path in self._used else ''}{t.title}\n{t.artist or '–'} · {bpm} BPM · {len(t.cues)} cue"
            item = QListWidgetItem(QIcon(icons.cover(t, 40, 8)), text)
            item.setData(Qt.UserRole, t.path)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if t.path in self._checked else Qt.Unchecked)
            self.list.addItem(item)
        self.list.blockSignals(False)
        self.count.setText(tr("{hits} brani (max 50) su {total}", hits=len(hits), total=len(self._lib))
                           if self.box.text().strip() else tr("Scrivi per cercare fra {total} brani", total=len(self._lib)))
        self._show_count()
