"""Main window: top bar, two decks, two transition editors, setlist and library search."""
import sys
import threading
import time
from pathlib import Path

import shiboken6
from PySide6.QtCore import QByteArray, Qt, QTimer
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QLabel, QMainWindow, QMessageBox, QPushButton, QSplitter, QToolButton,
                               QVBoxLayout, QWidget)

from braindj import __version__, config, library, storage, updater
from braindj.app import restart
from braindj.model import Entry

from braindj.engine import State, transition_start
from braindj.profiles import BUILTIN
from braindj.ui import theme
from braindj.ui.deck_card import DeckCard
from braindj.ui.mode_switch import ModeSwitch, Switch
from braindj.ui.search import SearchPanel
from braindj.ui.setlist import SetlistView
from braindj.ui.transition_editor import TransitionEditor

STATE_TEXT = {State.IDLE: "in attesa", State.PLAYING: "in riproduzione", State.PRELOADING: "carico il prossimo",
              State.READY: "prossimo pronto", State.TRANSITION: "transizione"}


class MainWindow(QMainWindow):
    def __init__(self, ctl):
        super().__init__()
        self.ctl = ctl
        self.setWindowTitle("BrainDJ")
        self.setWindowFlag(Qt.WindowStaysOnTopHint, ctl.session.on_top)  # over VirtualDJ while the user works there
        self.resize(1500, 1000)
        self.decks = {1: DeckCard("A"), 2: DeckCard("B")}
        self.editors = {1: TransitionEditor(), 2: TransitionEditor()}
        self.setlist, self.search = SetlistView(), SearchPanel()
        self._editor_keys: dict[int, tuple] = {}
        self._setlist_key = None

        self.logo = QLabel()
        self.logo.setObjectName("logo")
        self.vdj, self.state = QLabel(), QLabel()
        self.state.setProperty("muted", True)
        self.auto = ModeSwitch()
        self.settings_btn = QToolButton(text="⚙")
        self.settings_btn.setObjectName("ghost")
        self.settings_btn.setToolTip("Impostazioni")
        top = QHBoxLayout()
        top.setSpacing(12)
        for w in (self.logo, self.vdj):
            top.addWidget(w)
        top.addStretch()
        for w in (self.state, self.auto, self.settings_btn):
            top.addWidget(w)
        self.alarm = QLabel()
        self.alarm.setObjectName("alarm")
        dismiss = QPushButton("Ignora")  # the alarm bar is the only place engine problems show up
        self.alarm_bar = QWidget()
        bar = QHBoxLayout(self.alarm_bar)
        bar.setContentsMargins(0, 0, 0, 0)
        bar.addWidget(self.alarm, 1)
        bar.addWidget(dismiss)
        self.alarm_bar.hide()

        # Every card can be resized by dragging the gaps between them; the sizes are saved in the session.
        self.splitters = {
            "decks": self._splitter(Qt.Horizontal, self.decks[1], self.decks[2]),
            "editors": self._splitter(Qt.Horizontal, self.editors[1], self.editors[2]),
            "bottom": self._splitter(Qt.Horizontal, self.setlist, self.search),
        }
        self.splitters["top"] = self._splitter(Qt.Vertical, self.splitters["decks"], self.splitters["editors"])
        self.splitters["main"] = split = self._splitter(Qt.Vertical, self.splitters["top"], self.splitters["bottom"])
        self.splitters["top"].setStretchFactor(1, 1)  # extra height goes to the editors, not the decks
        root = QWidget()
        root.setObjectName("root")
        lay = QVBoxLayout(root)
        lay.setContentsMargins(18, 14, 18, 18)
        lay.setSpacing(12)
        lay.addLayout(top)
        lay.addWidget(self.alarm_bar)
        lay.addWidget(split, 1)
        self.setCentralWidget(root)

        self.auto.toggled.connect(ctl.set_auto)
        self.settings_btn.clicked.connect(self._settings)
        dismiss.clicked.connect(ctl.engine.clear_alarm)
        self.search.add.connect(lambda path: ctl.add_track(path, None))  # always at the end of the setlist
        self.setlist.reordered.connect(ctl.set_setlist)
        self.setlist.play_requested.connect(ctl.play_setlist)
        self.setlist.play_from_requested.connect(lambda row: ctl.play_setlist(row, from_song_start=True))
        self.setlist.import_requested.connect(self._import_playlist)
        self.setlist.clear_requested.connect(self._clear_setlist)
        self.setlist.remove_requested.connect(ctl.remove_rows)
        for n, card in self.decks.items():
            card.play_clicked.connect(lambda n=n: ctl.deck_command(n, "play"))
            card.pause_clicked.connect(lambda n=n: ctl.deck_command(n, "pause"))
        for ed in self.editors.values():
            ed.changed.connect(ctl.transition_edited)
            ed.profile_saved.connect(ctl.save_profile)
            ed.preview_toggled.connect(lambda on, ed=ed: ctl.set_preview(ed.entry if on else None))
        ctl.library_loaded.connect(self._library_loaded)
        ctl.changed.connect(self._force_refresh)
        self._apply_theme(ctl.session.theme)
        self.timer = QTimer(self, interval=100, timeout=self.refresh)
        self.timer.start()
        self._library_loaded()
        self.refresh()
        QTimer.singleShot(0, self._restore_layout)  # after the first layout pass: sizes are known then

    @staticmethod
    def _splitter(orientation, *widgets) -> QSplitter:
        s = QSplitter(orientation)
        s.setChildrenCollapsible(False)  # a card can be made small, never hidden by mistake
        s.setHandleWidth(12)
        for w in widgets:
            s.addWidget(w)
        return s

    # ---- layout ----
    DEFAULT_RATIOS = {"decks": (1, 1), "editors": (1, 1), "bottom": (850, 600), "main": (640, 340)}

    def _restore_layout(self) -> None:
        saved = self.ctl.session.layout
        self.reset_layout(save=False)
        for name, s in self.splitters.items():
            if name in saved:
                s.restoreState(QByteArray.fromBase64(saved[name].encode()))
            s.splitterMoved.connect(self._layout_moved)

    def _layout_moved(self) -> None:
        self.ctl.session.layout = {n: bytes(s.saveState().toBase64()).decode() for n, s in self.splitters.items()}
        self.ctl.save_soon()

    def reset_layout(self, save: bool = True) -> None:
        """Default card sizes (Impostazioni -> Ripristina disposizione)."""
        for name, s in self.splitters.items():
            total = sum(s.sizes())
            if name == "top":  # the decks keep their natural height, the editors take the rest
                deck = max(self.decks[n].sizeHint().height() for n in (1, 2))
                s.setSizes([deck, max(total - deck, 0)])
            else:
                a, b = self.DEFAULT_RATIOS[name]
                s.setSizes([round(total * a / (a + b)), total - round(total * a / (a + b))])
        if save:
            self.ctl.session.layout = {}
            self.ctl.save_soon()

    def closeEvent(self, ev):
        self.ctl.close()
        super().closeEvent(ev)

    def _clear_setlist(self) -> None:
        n = len(self.ctl.session.setlist)
        if n and QMessageBox.question(
                self, "Svuota scaletta", f"Vuoi togliere tutti i {n} brani dalla scaletta?\n"
                "Le transizioni impostate andranno perse. Quello che sta suonando in VirtualDJ continua.",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            self.ctl.set_setlist([])

    def _import_playlist(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Importa playlist", "", "Testo (*.txt);;Tutti i file (*)")
        if not path:
            return
        raw = Path(path).read_bytes()
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp1252", errors="replace")  # Notepad's old default on Italian Windows
        found, missing = library.match_playlist(self.ctl.engine.library, text)
        if found:
            self.ctl.set_setlist(self.ctl.session.setlist + [Entry(p) for p in found])
        msg = f"Aggiunte {len(found)} canzoni alla scaletta."
        if missing:
            msg += f"\n\nNon trovate nella libreria ({len(missing)}):\n" + "\n".join(f"• {m}" for m in missing)
            QMessageBox.warning(self, "Importa playlist", msg)
        else:
            QMessageBox.information(self, "Importa playlist", msg)

    def _settings(self) -> None:
        self._settings_dialog().exec()

    def _settings_dialog(self) -> QDialog:
        """Program settings; every change is saved at once."""
        s = self.ctl.session
        dlg = QDialog(self, windowTitle="Impostazioni")
        profile = QComboBox()
        for p in BUILTIN.values():  # the engine builds default transitions from the built-in profiles only
            profile.addItem(p.label, p.id)
        profile.setCurrentIndex(max(profile.findData(s.default_profile), 0))
        profile.setToolTip("Profilo usato per i brani della scaletta che non hanno ancora una transizione")
        profile.activated.connect(lambda: (setattr(s, "default_profile", profile.currentData()), self.ctl.save_soon()))
        preroll = QDoubleSpinBox(minimum=2, maximum=60, singleStep=1, decimals=0, suffix=" s", value=s.preview_preroll_s)
        preroll.setToolTip("Con Preview acceso, il brano uscente riparte questo tempo prima dell'inizio della transizione")
        preroll.valueChanged.connect(lambda v: (setattr(s, "preview_preroll_s", v), self.ctl.save_soon()))
        speed = QLabel()
        speed.setProperty("muted", True)
        show_speed = lambda: speed.setText(f"ritardi tasti {s.key_delays[0]} / {s.key_delays[1]} ms")
        show_speed()
        calib = QPushButton("Taratura…")
        calib.setToolTip("Trova i tempi più rapidi con cui VirtualDJ riceve tutti i comandi su questo PC")
        calib.clicked.connect(lambda: self._calibrate(calib, speed))
        def done(_found):
            show_speed()
            calib.setEnabled(True)
        self.ctl.calibrated.connect(done)
        dlg.finished.connect(lambda: self.ctl.calibrated.disconnect(done))  # its widgets are gone after closing
        row = QHBoxLayout()
        row.addWidget(speed, 1)
        row.addWidget(calib)
        dark = Switch()
        dark.setChecked(s.theme == "dark")
        dark.setToolTip("Acceso: tema scuro · spento: tema chiaro")
        dark.toggled.connect(self._set_dark)
        form = QFormLayout(dlg)
        on_top = Switch()
        on_top.setChecked(s.on_top)
        on_top.setToolTip("Acceso: BrainDJ resta sopra a VirtualDJ e alle altre finestre")
        on_top.toggled.connect(self._set_on_top)
        form.addRow("Tema scuro", dark)
        form.addRow("Sempre in primo piano", on_top)
        form.addRow("Transizione predefinita", profile)
        form.addRow("Preview: riparti prima della transizione di", preroll)
        form.addRow("Velocità dei comandi", row)
        reset = QPushButton("Ripristina disposizione")
        reset.setToolTip("Riporta le card alle dimensioni iniziali")
        reset.clicked.connect(lambda: self.reset_layout())
        form.addRow("Disposizione delle card", reset)
        export, import_ = QPushButton("Esporta…"), QPushButton("Importa…")
        export.setToolTip("Salva in un file scaletta, transizioni, profili e impostazioni")
        import_.setToolTip("Sostituisce scaletta, transizioni, profili e impostazioni con quelli di un file esportato")
        export.clicked.connect(self._export)
        import_.clicked.connect(lambda: self._import(dlg))
        row = QHBoxLayout()
        row.addWidget(export)
        row.addWidget(import_)
        form.addRow("Backup", row)
        guide = QPushButton("Configurazione guidata…")
        guide.setToolTip("Prepara VirtualDJ per BrainDJ passo per passo e importa la scaletta")
        guide.clicked.connect(lambda: (dlg.accept(), self.open_wizard()))
        form.addRow("Configurazione di VirtualDJ", guide)
        update = QPushButton("Controlla aggiornamenti")
        update.setToolTip("Cerca una versione più recente di BrainDJ su GitHub e la installa")
        update.clicked.connect(lambda: self._check_update(update))
        row = QHBoxLayout()
        version = QLabel(f"BrainDJ {__version__}")
        version.setProperty("muted", True)
        row.addWidget(version, 1)
        row.addWidget(update)
        form.addRow("Versione", row)
        ok = QDialogButtonBox(QDialogButtonBox.Close)
        ok.rejected.connect(dlg.accept)
        form.addRow(ok)
        return dlg

    def open_wizard(self) -> None:
        from braindj.ui.wizard import SetupWizard
        SetupWizard(self).open()

    # ---- update ----
    def _in_background(self, work, done) -> None:
        """work() on a thread (network), then done(result or exception) on the GUI thread."""
        def run():
            try:
                result = work()
            except Exception as e:  # shown to the user, nothing else to do with it
                result = e
            QTimer.singleShot(0, self, lambda: done(result))
        threading.Thread(target=run, name="update", daemon=True).start()

    def _check_update(self, button: QPushButton) -> None:
        button.setEnabled(False)
        button.setText("Controllo…")

        def done(result):
            if shiboken6.isValid(button):  # the settings dialog may have been closed meanwhile
                button.setEnabled(True)
                button.setText("Controlla aggiornamenti")
            title = "Aggiornamenti"
            try:
                if isinstance(result, Exception):
                    raise result
                tag, url = result
                newer = updater.is_newer(tag)
            except Exception as e:
                QMessageBox.warning(self, title, f"Non riesco a controllare gli aggiornamenti su GitHub:\n{e}")
                return
            if not newer:
                QMessageBox.information(self, title, f"Hai già l'ultima versione ({__version__}).")
            elif not config.FROZEN:
                QMessageBox.information(self, title, f"È uscita la versione {tag}. Stai usando BrainDJ dai sorgenti: "
                                        "aggiornalo con git pull.")
            elif not url:
                QMessageBox.warning(self, title, f"La versione {tag} non contiene ancora il programma: riprova più tardi.")
            elif QMessageBox.question(
                    self, title, f"È disponibile la versione {tag} (hai la {__version__}). La scarico e riavvio "
                    "BrainDJ? Scaletta, transizioni e impostazioni restano. BrainDJ riparte in modalità manuale.",
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes) == QMessageBox.Yes:
                if shiboken6.isValid(button):
                    button.setEnabled(False)
                    button.setText(f"Scarico la {tag}…")
                self._in_background(lambda: updater.install(url, Path(sys.executable)), self._update_installed)

        self._in_background(updater.latest_release, done)

    def _update_installed(self, error) -> None:
        if isinstance(error, Exception):
            QMessageBox.warning(self, "Aggiornamenti", f"Aggiornamento non riuscito, resta la versione attuale:\n{error}")
            return
        restart(self)

    BACKUP_FILTER = "Backup BrainDJ (*.braindj.json);;Tutti i file (*)"

    def _export(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Esporta", "BrainDJ.braindj.json", self.BACKUP_FILTER)
        if not path:
            return
        try:
            storage.export_all(Path(path), self.ctl.session, self.ctl.user_profiles)
        except OSError as e:
            QMessageBox.warning(self, "Esporta", f"Non riesco a scrivere il file:\n{e}")
            return
        QMessageBox.information(self, "Esporta", "Fatto: scaletta, transizioni, profili e impostazioni salvati.")

    def _import(self, dlg: QDialog) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Importa", "", self.BACKUP_FILTER)
        if not path:
            return
        try:
            session, profiles = storage.import_all(Path(path))
        except (OSError, ValueError):
            QMessageBox.warning(self, "Importa", "Il file non è un backup valido di BrainDJ: non ho cambiato niente.")
            return
        if QMessageBox.question(
                self, "Importa", f"Sostituisco scaletta e transizioni ({len(session.setlist)} brani), profili e "
                "impostazioni con quelli del file? Quelli attuali andranno persi (esportali prima, se ti servono). "
                "La velocità dei comandi resta quella tarata su questo PC.\n\nBrainDJ si riavvia in modalità manuale.",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        self.ctl.replace_all(session, profiles)
        dlg.accept()
        QTimer.singleShot(0, lambda: restart(self))

    def _calibrate(self, button: QPushButton, label: QLabel) -> None:
        problem = self.ctl.calibration_problem()
        if problem:
            QMessageBox.warning(self, "Taratura", problem)
            return
        if QMessageBox.question(
                self, "Taratura", "BrainDJ prova diverse velocità e controlla con la telemetria che VirtualDJ riceva "
                "ogni comando. Durante la prova (fino a un paio di minuti) muove il crossfader e la posizione dei due "
                "deck in pausa; alla fine il crossfader torna al centro e i deck all'inizio.\n\nProcedo?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes) != QMessageBox.Yes:
            return
        button.setEnabled(False)
        label.setText("taratura in corso…")
        self.ctl.calibrated.connect(self._calibration_done, Qt.SingleShotConnection)
        self.ctl.calibrate()

    def _calibration_done(self, found) -> None:
        if found:
            QMessageBox.information(self, "Taratura", f"Fatto: ritardi tasti {found[0]} / {found[1]} ms, salvati per questo PC.")
        else:
            QMessageBox.warning(self, "Taratura", "Nessuna velocità ha passato tutte le prove: restano i tempi di prima. "
                                "Controlla che VirtualDJ abbia le shortcut di BrainDJ e riprova.")

    # ---- theme ----
    def _set_on_top(self, on: bool) -> None:
        self.ctl.session.on_top = on
        self.ctl.save_soon()
        self.setWindowFlag(Qt.WindowStaysOnTopHint, on)
        self.show()  # changing a window flag hides the window

    def _set_dark(self, dark: bool) -> None:
        self.ctl.session.theme = "dark" if dark else "light"
        self._apply_theme(self.ctl.session.theme)
        self.ctl.save_soon()

    def _apply_theme(self, name: str) -> None:
        QApplication.instance().setStyleSheet(theme.stylesheet(name))
        self.logo.setText(f'Brain<span style="color:{theme.tok("accent")}">DJ</span>')
        self._setlist_key = None  # the row icons are drawn in the theme colors
        for w in self.findChildren(QWidget):
            w.update()

    # ---- refresh ----
    def _library_loaded(self) -> None:
        self.search.set_library(self.ctl.engine.library)
        self.search.set_online_options(library.online_search_options(config.VDJ_SETTINGS))
        self._force_refresh()

    def _force_refresh(self) -> None:
        self._setlist_key, self._editor_keys = None, {}
        self.refresh()

    def refresh(self) -> None:
        ctl, e, now = self.ctl, self.ctl.engine, time.monotonic()
        entries, lib = ctl.session.setlist, e.library
        self.auto.blockSignals(True)
        self.auto.setChecked(e.auto)
        self.auto.blockSignals(False)
        theme.set_badge(self.vdj, "VirtualDJ connesso" if ctl.vdj_alive(now) else "VirtualDJ non connesso",
                        "ok" if ctl.vdj_alive(now) else "bad")
        self.state.setText(STATE_TEXT[e.state] if e.auto else "BrainDJ osserva soltanto: non invia comandi")
        self.alarm_bar.setVisible(bool(e.alarm))
        self.alarm.setText(e.alarm or "")

        for n, card in self.decks.items():
            d, idx = e.decks[n], e.deck_index(n)
            track = lib.get(entries[idx].path) if idx is not None else None
            playing = d.playing
            on_air = playing and (e.xf is None or (e.xf <= 50 if n == 1 else e.xf >= 50))
            mark = countdown = None
            if track and idx + 1 < len(entries):
                mark = transition_start(track, e.transition(idx))
                if n == e.cur_deck and e.state is not State.IDLE:
                    countdown = e.countdown(now)
            card.show_view(track, e.position(n, now), d.length, d.bpm, playing, countdown, mark, on_air)

        self._refresh_editors(entries, lib)
        cur = entries[e.index] if e.preview and e.index < len(entries) else None
        running = entries[e.index] if e.state is State.TRANSITION and e.index < len(entries) else None
        activity = e.block_activity(now)
        for ed in self.editors.values():
            ed.set_previewing(cur is not None and ed.entry is cur)
            ed.set_activity(activity if running is not None and ed.entry is running else {})
        on_air = e.index if e.state is not State.IDLE else None
        key = (tuple((id(x), x.transition and x.transition.profile) for x in entries), id(lib),
               len(ctl.all_profiles()), ctl.session.default_profile)
        if self.setlist.dragging():  # a rebuild would cut the drag
            return
        if key != self._setlist_key:
            self._setlist_key = key
            labels = {p.id: p.label for p in ctl.all_profiles().values()}
            self.setlist.refresh(entries, lib, e.index, labels, ctl.session.default_profile, on_air)
            self.search.set_used({x.path for x in entries})
        else:
            self.setlist.set_current(e.index, on_air)  # a song change only moves the highlight

    def _refresh_editors(self, entries, lib) -> None:
        e = self.ctl.engine
        base, cur = e.index, e.cur_deck
        if not e.starting and e.state is State.IDLE and not any(d.playing for d in e.decks.values()):
            base, cur = self.setlist.selected_row() or 0, 1  # nothing plays: follow the selected row
            # (while Automatic starts the setlist, e.g. "Avvia playlist da qui", its row is the truth)
        for n, ed in self.editors.items():
            row = base if n == cur else base + 1
            key = (row, *(id(entries[r]) if r < len(entries) else None for r in (row, row + 1)), id(lib))
            if self._editor_keys.get(n) == key:
                continue
            self._editor_keys[n] = key
            entry = entries[row] if row < len(entries) else None
            track = lib.get(entry.path) if entry else None
            nxt = lib.get(entries[row + 1].path) if entry and row + 1 < len(entries) else None
            ed.show_entry(entry, track, nxt, n, self.ctl.all_profiles(), self.ctl.session.default_profile)
