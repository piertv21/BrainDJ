"""Main window: top bar, two decks, the setlist and the transition editor."""
import logging
import sys
import threading
import time
from pathlib import Path

import shiboken6
from PySide6.QtCore import QByteArray, Qt, QTimer
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QLabel, QMainWindow, QMessageBox, QProgressBar, QPushButton, QSizePolicy, QSpacerItem, QSplitter,
                               QToolButton, QVBoxLayout, QWidget)

from braindj import __version__, config, library, storage, updater
from braindj.app import restart
from braindj.i18n import tr
from braindj.model import Entry

from braindj.engine import State, transition_start
from braindj.ui import theme
from braindj.ui.deck_card import DeckCard
from braindj.ui.fold import Folds, holder
from braindj.ui.mode_switch import ModeSwitch, Switch
from braindj.ui.search import AddTracksDialog
from braindj.ui.setlist import SetlistView
from braindj.ui.transition_editor import TransitionEditor

log = logging.getLogger("braindj.ui")
STATE_TEXT = {State.IDLE: "In attesa", State.PLAYING: "In riproduzione", State.PRELOADING: "Carico il prossimo",
              State.READY: "Prossimo pronto", State.TRANSITION: "Transizione"}
STATE_KIND = {State.IDLE: "off", State.PLAYING: "off", State.PRELOADING: "warn", State.READY: "ok",
              State.TRANSITION: "warn"}  # badge colors: yellow while it works on the next song, green when it is ready
BLINK_S = 0.4  # half period of the outgoing deck's blinking border during a transition


class MainWindow(QMainWindow):
    def __init__(self, ctl):
        super().__init__()
        self.ctl = ctl
        self.setWindowTitle(f"BrainDJ by PierTV | {__version__}")
        self.setWindowFlag(Qt.WindowStaysOnTopHint, ctl.session.on_top)  # over VirtualDJ while the user works there
        self.resize(1500, 1000)
        self.decks = {1: DeckCard("A"), 2: DeckCard("B", mirrored=True)}
        self.editor = TransitionEditor()  # the transition of the songs in the decks: the one Preview can play
        self.setlist = SetlistView()
        self._editor_key = None
        self._setlist_key = None

        self.logo = QLabel()
        self.logo.setObjectName("logo")
        self.vdj, self.state = QLabel(), QLabel()
        for pill in (self.vdj, self.state):
            pill.setObjectName("pill")
            pill.setFixedHeight(20)  # = 2 x the style sheet's border-radius: round ends
        self.auto = ModeSwitch()
        self.settings_btn = QToolButton(text="⚙")
        self.settings_btn.setObjectName("ghost")
        self.settings_btn.setToolTip(tr("Impostazioni"))
        top = QHBoxLayout()
        top.setSpacing(12)
        for w in (self.logo, self.vdj):
            top.addWidget(w)
        top.addStretch()
        for w in (self.state, self.auto, self.settings_btn):
            top.addWidget(w)
        self.alarm = QLabel()
        self.alarm.setObjectName("alarm")
        dismiss = QPushButton(tr("Ignora"))  # the alarm bar is the only place engine problems show up
        self.alarm_bar = QWidget()
        bar = QHBoxLayout(self.alarm_bar)
        bar.setContentsMargins(0, 0, 0, 0)
        bar.addWidget(self.alarm, 1)
        bar.addWidget(dismiss)
        self.alarm_bar.hide()

        # Every card can be resized by dragging the gaps between them; the sizes are saved in the session.
        self.splitters = {
            "decks": self._splitter(Qt.Horizontal, self.decks[1], self.decks[2]),
            "main": self._splitter(Qt.Horizontal, holder(self.setlist), holder(self.editor)),
        }
        self.splitters["rows"] = split = self._splitter(Qt.Vertical, self.splitters["decks"], self.splitters["main"])
        split.setStretchFactor(1, 1)  # extra height goes to the setlist and the transition, not the decks
        self._tail = QSpacerItem(0, 0, QSizePolicy.Minimum, QSizePolicy.Expanding)  # below the cards when all fold
        self.folds = Folds(split, {"setlist": (self.setlist, 1), "editor": (self.editor, 1)},
                           slack=self._slack, parent=self)
        self.folds.changed.connect(self._layout_moved)
        self.setlist.header.dragged.connect(self._layout_moved)
        root = QWidget()
        root.setObjectName("root")
        lay = QVBoxLayout(root)
        lay.setContentsMargins(18, 14, 18, 18)
        lay.setSpacing(12)
        lay.addLayout(top)
        lay.addWidget(self.alarm_bar)
        lay.addWidget(split, 1)
        lay.addItem(self._tail)
        self.setCentralWidget(root)

        self.auto.toggled.connect(ctl.set_auto)
        self.settings_btn.clicked.connect(self._settings)
        dismiss.clicked.connect(ctl.engine.clear_alarm)
        self.setlist.add_requested.connect(self._add_tracks)
        self.setlist.reordered.connect(ctl.set_setlist)
        self.setlist.play_requested.connect(ctl.play_setlist)
        self.setlist.play_from_requested.connect(lambda row: ctl.play_setlist(row, from_song_start=True))
        self.setlist.remove_requested.connect(self._remove_rows)
        self.setlist.selected.connect(self._row_selected)
        self._quiet_selection = False  # a setlist rebuild moves the selection by itself: no question then
        for n, card in self.decks.items():
            card.play_clicked.connect(lambda n=n: ctl.deck_command(n, "play"))
            card.pause_clicked.connect(lambda n=n: ctl.deck_command(n, "pause"))
        ed = self.editor
        ed.changed.connect(ctl.transition_edited)
        ed.profile_saved.connect(ctl.save_profile)
        ed.profile_renamed.connect(ctl.rename_profile)
        ed.profile_updated.connect(ctl.update_profile)
        ed.profile_deleted.connect(ctl.delete_profile)
        ed.preview_toggled.connect(self._preview)
        ed.record_toggled.connect(self._record)
        ctl.library_loaded.connect(self._library_loaded)
        ctl.changed.connect(self._force_refresh)
        ctl.setlist_report.connect(lambda text, bad: (QMessageBox.warning if bad else QMessageBox.information)(
            self, tr("Controllo della scaletta"), text))
        self._apply_theme(ctl.session.theme)
        self.folds.even_headers()  # sizes are right only with the style sheet
        self.timer = QTimer(self, interval=100, timeout=self.refresh)
        self.timer.start()
        self._library_loaded()
        self.refresh()
        QTimer.singleShot(0, self._restore_layout)  # after the first layout pass: sizes are known then
        if config.FROZEN:  # from the sources, updates come with git pull
            QTimer.singleShot(2000, self._check_update)  # quiet unless a new version is out

    @staticmethod
    def _splitter(orientation, *widgets) -> QSplitter:
        s = QSplitter(orientation)
        s.setChildrenCollapsible(False)  # a card can be made small, never hidden by mistake
        s.setHandleWidth(12)
        for w in widgets:
            s.addWidget(w)
        return s

    # ---- layout ----
    DEFAULT_RATIOS = {"decks": (1, 1), "main": (1, 1)}

    def _restore_layout(self) -> None:
        saved = self.ctl.session.layout
        for card in self.decks.values():  # the decks never grow, whatever folds (a QSplitter resets its own limits)
            card.setFixedHeight(self._deck_height())
        self.reset_layout(save=False)
        for name, s in self.splitters.items():
            if name in saved:
                s.restoreState(QByteArray.fromBase64(saved[name].encode()))
            s.splitterMoved.connect(self._layout_moved)
        self.setlist.restore_columns(saved.get("columns", ""))
        self.folds.set_folded(saved.get("folded", "").split(","))

    def _layout_moved(self) -> None:
        layout = {n: bytes(s.saveState().toBase64()).decode() for n, s in self.splitters.items()}
        self.ctl.session.layout = {**layout, "folded": ",".join(self.folds.folded_names()),
                                   "columns": self.setlist.column_widths()}
        self.ctl.save_soon()

    def _slack(self) -> int:
        """Empty height below the cards: computed, the spacer's geometry lags behind a fold."""
        rows, root = self.splitters["rows"], self.centralWidget()
        used = rows.y() + sum(rows.sizes()) + rows.handleWidth() * (rows.count() - 1)
        return max(root.height() - root.layout().contentsMargins().bottom() - used, 0)

    def _deck_height(self) -> int:
        return max(self.decks[n].layout().sizeHint().height() for n in (1, 2))

    def reset_layout(self, save: bool = True) -> None:
        """Default card and column sizes, every card open (Impostazioni -> Ripristina disposizione)."""
        self.folds.set_folded([])
        self.setlist.reset_columns()
        for name, s in self.splitters.items():
            total = sum(s.sizes())
            if name == "rows":  # the decks keep their natural height, the setlist and the transition take the rest
                deck = self._deck_height()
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

    def _preview(self, on: bool) -> None:
        ctl, ed = self.ctl, self.editor
        ask = on and ctl.session.preview_confirm and any(d.playing for d in ctl.engine.decks.values())
        if ask and not theme.confirm(
                self, "Preview", tr("Un brano sta suonando: la preview lo interrompe per provare questa transizione. "
                                    "Continuo?"), tr("Avvia preview"), tr("Annulla"), QMessageBox.Warning):
            ed.set_previewing(False)
            return
        ctl.set_preview(ed.entry if on else None)

    def _record(self, on: bool) -> None:
        title = tr("Registra mix")
        if on:
            problem = self.ctl.start_recording()
            if problem:
                QMessageBox.warning(self, title, problem)
            self.refresh()
            return
        res = self.ctl.stop_recording()
        self.refresh()
        if res is None:
            return
        if isinstance(res, str):
            QMessageBox.information(self, title, res)
            return
        row, tran, notes = res
        lib, entries = self.ctl.engine.library, self.ctl.session.setlist
        name = lambda i: lib[entries[i].path].title if i < len(entries) and entries[i].path in lib else "?"
        text = tr("Mix registrato da «{out}»: {n} blocchi, {seconds:.1f} s.\n\nLo uso come transizione di «{out}»? "
                  "Quella attuale viene sostituita; poi puoi ritoccarla qui.", out=name(row), n=len(tran.blocks),
                  seconds=tran.duration_s)
        if notes:
            text += "\n\n" + "\n".join(f"• {n}" for n in notes)
        if QMessageBox.question(self, title, text, QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes) == QMessageBox.Yes:
            self.ctl.apply_recording(row, tran)

    def _clear_setlist(self) -> None:
        n = len(self.ctl.session.setlist)
        if n and QMessageBox.question(
                self, tr("Svuota scaletta"), tr("Vuoi togliere tutti i {n} brani dalla scaletta?\n"
                "Le transizioni impostate andranno perse. Quello che sta suonando in VirtualDJ continua.", n=n),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            self.ctl.set_setlist([])

    def _remove_rows(self, rows: list[int]) -> None:
        """The trash button of one row: ask first."""
        entries = self.ctl.session.setlist
        if len(rows) != 1 or not 0 <= rows[0] < len(entries):
            return
        entry = entries[rows[0]]
        t = self.ctl.engine.library.get(entry.path)
        if not theme.confirm(self, tr("Rimuovi brano"), tr("Tolgo «{title}» dalla scaletta? La sua transizione andrà persa.",
                             title=t.title if t else Path(entry.path).stem), tr("Rimuovi"), tr("Annulla")):
            return
        # the setlist may have changed while the question was open: remove that entry, wherever it is now
        row = next((i for i, e in enumerate(self.ctl.session.setlist) if e is entry), -1)
        if row >= 0:
            self.ctl.remove_rows([row])

    def _import_playlist(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr("Importa playlist"), "", tr("Testo (*.txt);;Tutti i file (*)"))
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
        msg = tr("Aggiunte {n} canzoni alla scaletta.", n=len(found))
        if missing:
            msg += tr("\n\nNon trovate nella libreria ({n}):\n", n=len(missing)) + "\n".join(f"• {m}" for m in missing)
            QMessageBox.warning(self, tr("Importa playlist"), msg)
        else:
            QMessageBox.information(self, tr("Importa playlist"), msg)

    def _settings(self) -> None:
        self._settings_dialog().exec()

    def _settings_dialog(self) -> QDialog:
        """Program settings; every change is saved at once."""
        s = self.ctl.session
        dlg = QDialog(self, windowTitle=tr("Impostazioni"))
        profile = QComboBox()
        for p in self.ctl.user_profiles.values():
            profile.addItem(p.label, p.id)
        profile.setEnabled(bool(self.ctl.user_profiles))  # none left: a plain quick mix
        profile.setCurrentIndex(max(profile.findData(s.default_profile), 0))
        profile.setToolTip(tr("Profilo usato per i brani della scaletta che non hanno ancora una transizione"))
        profile.activated.connect(lambda: (setattr(s, "default_profile", profile.currentData()), self.ctl.save_soon()))
        preroll = QDoubleSpinBox(minimum=2, maximum=60, singleStep=1, decimals=0, suffix=" s", value=s.preview_preroll_s)
        preroll.setToolTip(tr("Con Preview acceso, il brano uscente riparte questo tempo prima dell'inizio della transizione"))
        preroll.valueChanged.connect(lambda v: (setattr(s, "preview_preroll_s", v), self.ctl.save_soon()))
        confirm = Switch()
        confirm.setChecked(s.preview_confirm)
        confirm.setToolTip(tr("Acceso: se un brano sta suonando, BrainDJ chiede conferma prima di avviare la preview · "
                              "spento: la preview parte subito e lo interrompe"))
        confirm.toggled.connect(lambda on: (setattr(s, "preview_confirm", on), self.ctl.save_soon()))
        speed = QLabel()
        speed.setProperty("muted", True)
        show_speed = lambda: speed.setText(tr("ritardi tasti {delay} / {press} ms", delay=s.key_delays[0], press=s.key_delays[1]))
        show_speed()
        calib = QPushButton(tr("Taratura…"))
        calib.setToolTip(tr("Trova i tempi più rapidi con cui VirtualDJ riceve tutti i comandi su questo PC"))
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
        dark.setToolTip(tr("Acceso: tema scuro · spento: tema chiaro"))
        dark.toggled.connect(self._set_dark)
        form = QFormLayout(dlg)
        on_top = Switch()
        on_top.setChecked(s.on_top)
        on_top.setToolTip(tr("Acceso: BrainDJ resta sopra a VirtualDJ e alle altre finestre"))
        on_top.toggled.connect(self._set_on_top)
        mark = Switch()
        mark.setChecked(s.mark_played)
        mark.setToolTip(tr("Acceso: i brani della scaletta già andati in onda si scuriscono e vengono saltati "
                           "(fino al riavvio di BrainDJ) · spento: nessun brano viene segnato"))
        mark.toggled.connect(self.ctl.set_mark_played)
        reset = QPushButton(tr("Ripristina disposizione"))
        reset.setToolTip(tr("Riporta le card e le colonne della scaletta alle dimensioni iniziali"))
        reset.clicked.connect(lambda: self.reset_layout())
        language = QComboBox()
        for value, label in (("system", tr("Lingua del sistema")), ("it", "Italiano"), ("en", "English")):
            language.addItem(label, value)
        language.setCurrentIndex(max(language.findData(s.language), 0))
        language.setToolTip(tr("Lingua del sistema: italiano se Windows è in italiano, altrimenti inglese"))
        language.activated.connect(lambda: self._set_language(language.currentData(), dlg))
        import_list = QPushButton(tr("Importa playlist…"))
        import_list.setToolTip(tr("Aggiunge in fondo alla scaletta le canzoni di un file .txt (una per riga, es. «Artista - Titolo»)"))
        import_list.clicked.connect(self._import_playlist)
        clear = QPushButton(tr("Svuota"))
        clear.setToolTip(tr("Toglie tutti i brani dalla scaletta (chiede conferma)"))
        clear.clicked.connect(self._clear_setlist)
        guide = QPushButton(tr("Configurazione guidata…"))
        guide.setToolTip(tr("Prepara VirtualDJ per BrainDJ passo per passo e importa la scaletta"))
        guide.clicked.connect(lambda: (dlg.accept(), self.open_wizard()))
        export, import_ = QPushButton(tr("Esporta…")), QPushButton(tr("Importa…"))
        export.setToolTip(tr("Salva in un file scaletta, transizioni, profili e impostazioni"))
        import_.setToolTip(tr("Sostituisce scaletta, transizioni, profili e impostazioni con quelli di un file esportato"))
        export.clicked.connect(self._export)
        import_.clicked.connect(lambda: self._import(dlg))
        backup = QHBoxLayout()
        backup.addWidget(export)
        backup.addWidget(import_)
        update = QPushButton(tr("Controlla aggiornamenti"))
        update.setToolTip(tr("Cerca una versione più recente di BrainDJ su GitHub e la installa"))
        update.clicked.connect(lambda: self._check_update(update))
        version_row = QHBoxLayout()
        version = QLabel(f"BrainDJ {__version__}")
        version.setProperty("muted", True)
        version_row.addWidget(version, 1)
        version_row.addWidget(update)
        for section, rows in (
                (tr("Aspetto"), ((tr("Tema scuro"), dark), (tr("Lingua"), language),
                                 (tr("Sempre in primo piano"), on_top), (tr("Disposizione delle card"), reset))),
                (tr("Scaletta"), ((tr("Segna i brani riprodotti"), mark), (tr("Importa da file"), import_list),
                                  (tr("Svuota scaletta"), clear))),
                (tr("Transizioni"), ((tr("Transizione predefinita"), profile),
                                     (tr("Preview: riparti prima della transizione di"), preroll),
                                     (tr("Preview: chiedi conferma se un brano suona"), confirm))),
                ("VirtualDJ", ((tr("Configurazione di VirtualDJ"), guide), (tr("Velocità dei comandi"), row))),
                (tr("Backup e versione"), (("Backup", backup), (tr("Versione"), version_row)))):
            head = QLabel(section)
            head.setObjectName("section")
            if form.rowCount():
                head.setContentsMargins(0, 12, 0, 0)  # space above every section but the first
            form.addRow(head)
            for label, field in rows:
                form.addRow(label, field)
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

    def _check_update(self, button: QPushButton | None = None) -> None:
        """From the settings button, or at startup (no button): then only a new version is reported."""
        if button is not None:
            button.setEnabled(False)
            button.setText(tr("Controllo…"))

        def done(result):
            if button is not None and shiboken6.isValid(button):  # the settings dialog may have been closed meanwhile
                button.setEnabled(True)
                button.setText(tr("Controlla aggiornamenti"))
            title = tr("Aggiornamenti")
            try:
                if isinstance(result, Exception):
                    raise result
                tag, url = result
                newer = updater.is_newer(tag)
            except Exception as e:
                if button is None:
                    log.info("update check failed: %s", e)
                else:
                    QMessageBox.warning(self, title, tr("Non riesco a controllare gli aggiornamenti su GitHub:\n{error}", error=e))
                return
            if button is None and not (newer and config.FROZEN and url):
                return
            if not newer:
                QMessageBox.information(self, title, tr("Hai già l'ultima versione ({version}).", version=__version__))
            elif not config.FROZEN:
                QMessageBox.information(self, title, tr("È uscita la versione {tag}. Stai usando BrainDJ dai sorgenti: "
                                                        "aggiornalo con git pull.", tag=tag))
            elif not url:
                QMessageBox.warning(self, title, tr("La versione {tag} non contiene ancora il programma: riprova più tardi.", tag=tag))
            elif QMessageBox.question(
                    self, title, tr("È disponibile la versione {tag} (hai la {version}). La scarico e riavvio "
                    "BrainDJ? Scaletta, transizioni e impostazioni restano. BrainDJ riparte in modalità manuale.",
                    tag=tag, version=__version__),
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes) == QMessageBox.Yes:
                self._install_update(tag, url)

        self._in_background(updater.latest_release, done)

    def _install_update(self, tag: str, url: str) -> None:
        """Download and install on a thread, with a progress bar for each phase."""
        dlg = QDialog(self, windowTitle=tr("Aggiornamento a {tag}", tag=tag))
        dlg.setWindowFlag(Qt.WindowCloseButtonHint, False)  # it cannot be stopped halfway
        dlg.setMinimumWidth(420)
        lay = QVBoxLayout(dlg)
        bars, labels = {}, {}
        for stage, text in (("download", tr("Download")), ("install", tr("Installazione"))):
            labels[stage], bars[stage] = QLabel(text), QProgressBar(maximum=1000, textVisible=False)
            lay.addWidget(labels[stage])
            lay.addWidget(bars[stage])
        dlg.reject = lambda: None  # Esc does not close it either
        shown = {}

        def show(stage, done, total):
            bar = bars[stage]
            if stage == "download":
                labels[stage].setText(tr("Download: {done} di {total} MB", done=f"{done / 1e6:.1f}", total=f"{total / 1e6:.1f}")
                                      if total else tr("Download: {done} MB", done=f"{done / 1e6:.1f}"))
                bar.setMaximum(1000 if total else 0)  # 0: busy, the size is unknown
            bar.setValue(round(done / total * 1000) if total else 0)

        def progress(stage, done, total):  # worker thread: hand it to the GUI, at most once per 1/1000
            key = (stage, round(done / total * 1000) if total else done // 1_000_000)
            if shown.get(stage) != key:
                shown[stage] = key
                QTimer.singleShot(0, dlg, lambda: show(stage, done, total))

        def finished(error):
            dlg.hide()
            dlg.deleteLater()
            self._update_installed(error)

        dlg.open()
        self._in_background(lambda: updater.install(url, Path(sys.executable), progress), finished)

    def _update_installed(self, error) -> None:
        if isinstance(error, Exception):
            QMessageBox.warning(self, tr("Aggiornamenti"), tr("Aggiornamento non riuscito, resta la versione attuale:\n{error}",
                                                              error=error))
            return
        restart(self)

    def _set_language(self, lang: str, dlg: QDialog) -> None:
        """Every text is built in the language chosen at startup: a change applies after a restart."""
        if lang == self.ctl.session.language:
            return
        self.ctl.session.language = lang
        self.ctl.flush()
        if QMessageBox.question(self, tr("Lingua"), tr("Riavvio BrainDJ ora per cambiare lingua?"),
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes) == QMessageBox.Yes:
            dlg.accept()
            QTimer.singleShot(0, lambda: restart(self))

    BACKUP_FILTER = "Backup BrainDJ (*.braindj.json);;{all} (*)"

    def _export(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, tr("Esporta"), "BrainDJ.braindj.json",
                                              self.BACKUP_FILTER.format(all=tr("Tutti i file")))
        if not path:
            return
        try:
            storage.export_all(Path(path), self.ctl.session, self.ctl.user_profiles)
        except OSError as e:
            QMessageBox.warning(self, tr("Esporta"), tr("Non riesco a scrivere il file:\n{error}", error=e))
            return
        QMessageBox.information(self, tr("Esporta"), tr("Fatto: scaletta, transizioni, profili e impostazioni salvati."))

    def _import(self, dlg: QDialog) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr("Importa"), "", self.BACKUP_FILTER.format(all=tr("Tutti i file")))
        if not path:
            return
        try:
            session, profiles = storage.import_all(Path(path))
        except (OSError, ValueError):
            QMessageBox.warning(self, tr("Importa"), tr("Il file non è un backup valido di BrainDJ: non ho cambiato niente."))
            return
        if QMessageBox.question(
                self, tr("Importa"), tr("Sostituisco scaletta e transizioni ({n} brani), profili e "
                "impostazioni con quelli del file? Quelli attuali andranno persi (esportali prima, se ti servono). "
                "La velocità dei comandi resta quella tarata su questo PC.\n\nBrainDJ si riavvia in modalità manuale.",
                n=len(session.setlist)),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        self.ctl.replace_all(session, profiles)
        dlg.accept()
        QTimer.singleShot(0, lambda: restart(self))

    def _calibrate(self, button: QPushButton, label: QLabel) -> None:
        problem = self.ctl.calibration_problem()
        if problem:
            QMessageBox.warning(self, tr("Taratura"), problem)
            return
        if QMessageBox.question(
                self, tr("Taratura"), tr("BrainDJ prova diverse velocità e controlla con la telemetria che VirtualDJ riceva "
                "ogni comando. Durante la prova (fino a un paio di minuti) muove il crossfader e la posizione dei due "
                "deck in pausa; alla fine il crossfader torna al centro e i deck all'inizio.\n\nProcedo?"),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes) != QMessageBox.Yes:
            return
        button.setEnabled(False)
        label.setText(tr("taratura in corso…"))
        self.ctl.calibrated.connect(self._calibration_done, Qt.SingleShotConnection)
        self.ctl.calibrate()

    def _calibration_done(self, found) -> None:
        if found:
            QMessageBox.information(self, tr("Taratura"), tr("Fatto: ritardi tasti {delay} / {press} ms, salvati per questo PC.",
                                                             delay=found[0], press=found[1]))
        else:
            QMessageBox.warning(self, tr("Taratura"), tr("Nessuna velocità ha passato tutte le prove: restano i tempi di prima. "
                                "Controlla che VirtualDJ abbia le shortcut di BrainDJ e riprova."))

    # ---- theme ----
    def _set_on_top(self, on: bool) -> None:
        self.ctl.session.on_top = on
        self.ctl.save_soon()
        if self.windowHandle():  # in place: setWindowFlag() would hide and show the window, which can bury the
            self.windowHandle().setFlag(Qt.WindowStaysOnTopHint, on)  # settings dialog behind other windows
            flags = self.windowFlags()
            self.overrideWindowFlags(flags | Qt.WindowStaysOnTopHint if on else flags & ~Qt.WindowStaysOnTopHint)
        else:
            self.setWindowFlag(Qt.WindowStaysOnTopHint, on)
        for dlg in self.findChildren(QDialog):  # an open dialog must follow, or Windows leaves it under a topmost window
            if dlg.isVisible() and dlg.windowHandle():
                dlg.windowHandle().setFlag(Qt.WindowStaysOnTopHint, on)
                dlg.raise_()
                dlg.activateWindow()

    def _set_dark(self, dark: bool) -> None:
        self.ctl.session.theme = "dark" if dark else "light"
        self._apply_theme(self.ctl.session.theme)
        self.ctl.save_soon()

    def _apply_theme(self, name: str) -> None:
        QApplication.instance().setStyleSheet(theme.stylesheet(name))
        self.logo.setText(f'Brain<span style="color:{theme.tok("accent")}">DJ</span>')
        self.folds.update_icons()
        self._setlist_key, self._editor_key = None, None  # the row icons are drawn in the theme colors
        for w in self.findChildren(QWidget):
            w.update()

    # ---- refresh ----
    def _library_loaded(self) -> None:
        self._force_refresh()

    def _force_refresh(self) -> None:
        self._setlist_key, self._editor_key = None, None
        self.refresh()

    def _add_tracks(self) -> None:
        """Ticked library songs go to the end of the setlist."""
        dlg = AddTracksDialog(self, self.ctl.engine.library, {x.path for x in self.ctl.session.setlist},
                              library.online_search_options(config.VDJ_SETTINGS))
        if dlg.exec() == QDialog.Accepted and dlg.paths():
            self.ctl.set_setlist(self.ctl.session.setlist + [Entry(p) for p in dlg.paths()])
        dlg.deleteLater()

    def refresh(self) -> None:
        ctl, e, now = self.ctl, self.ctl.engine, time.monotonic()
        entries, lib = ctl.session.setlist, e.library
        self.auto.blockSignals(True)
        self.auto.setChecked(e.auto)
        self.auto.blockSignals(False)
        theme.set_badge(self.vdj, tr("VirtualDJ connesso") if ctl.vdj_alive(now) else tr("VirtualDJ non connesso"),
                        "ok" if ctl.vdj_alive(now) else "bad")
        theme.set_badge(self.state, *self._state_badge(e))
        self.alarm_bar.setVisible(bool(e.alarm))
        self.alarm.setText(e.alarm or "")

        for n, card in self.decks.items():
            d, (idx, track) = e.decks[n], e.identify(n)
            if n == e.cur_deck and e.foreign and e.state is not State.IDLE:  # a song outside the setlist, then entry index + 1
                idx, track = e.index, e.foreign
            playing = d.playing
            on_air = playing and (e.xf is None or (e.xf <= 50 if n == 1 else e.xf >= 50))
            mark = countdown = None
            if track and idx is not None and e.following(idx) is not None:
                mark = transition_start(track, e.transition(idx))
                if n == e.cur_deck and e.state is not State.IDLE:
                    countdown = e.countdown(now)
            card.show_view(track, e.position(n, now), d.length, d.bpm, d.base_bpm, playing, countdown, mark, on_air)
            status = "ok" if on_air else ("warn" if playing else "off")  # the colors of the deck's status badge
            blink = e.state is State.TRANSITION and n == e.cur_deck and int(now / BLINK_S) % 2  # the outgoing song
            card.set_glow("off" if blink else status)

        self._refresh_editor(entries, lib)
        cur = entries[e.index] if e.preview and e.index < len(entries) else None
        running = entries[e.index] if e.state is State.TRANSITION and e.index < len(entries) else None
        ed = self.editor
        ed.set_previewing(cur is not None and ed.entry is cur)
        ed.set_recording(self.ctl.recorder is not None, not e.auto)
        ed.set_activity(e.block_activity(now) if running is not None and ed.entry is running else {})
        on_air = e.index if e.state is not State.IDLE else None
        key = (tuple((id(x), x.transition and (x.transition.profile, x.transition.custom_name)) for x in entries), id(lib),
               tuple((p.id, p.label) for p in ctl.all_profiles().values()), ctl.session.default_profile)
        if self.setlist.dragging():  # a rebuild would cut the drag
            return
        if key != self._setlist_key:
            self._setlist_key = key
            labels = {p.id: p.label for p in ctl.all_profiles().values()}
            self._quiet_selection = True
            try:
                self.setlist.refresh(entries, lib, e.index, labels, ctl.session.default_profile, on_air)
            finally:
                self._quiet_selection = False
        else:
            self.setlist.set_current(e.index, on_air)  # a song change only moves the highlight
        self.setlist.set_played({i for i, x in enumerate(entries) if x.played})

    @staticmethod
    def _state_badge(e) -> tuple[str, str]:
        if not e.auto:
            return tr("BrainDJ osserva soltanto: non invia comandi"), "off"
        if e.alarm:
            return tr("Problema"), "bad"
        if e.late:
            return tr("Mix in ritardo"), "bad"
        return tr(STATE_TEXT[e.state]), "warn" if e.starting else STATE_KIND[e.state]

    def _follows_selection(self) -> bool:
        """Nothing plays: the transition card shows the selected row (while Automatic starts the setlist, e.g.
        "Riproduci playlist da qui", its row is the truth)."""
        e = self.ctl.engine
        return not e.starting and e.state is State.IDLE and not any(d.playing for d in e.decks.values())

    def _row_selected(self, row: int) -> None:
        """Another row hides a transition with unsaved edits: ask first; going on drops the edits."""
        if self._quiet_selection or row < 0 or not self._follows_selection():
            return
        entries, ed = self.ctl.session.setlist, self.editor
        if ed.entry is None or (row < len(entries) and entries[row] is ed.entry):
            return
        self.timer.stop()  # the question's event loop must not move the editor to the new row meanwhile
        try:
            go_on = ed.confirm_discard()
            if go_on:
                ed.revert()
        finally:
            self.timer.start()
        if go_on:
            return
        shown = next((i for i, x in enumerate(entries) if x is ed.entry), None)  # with no row selected yet: row 1
        if shown is None:
            return

        def back():
            self._quiet_selection = True
            self.setlist.table.selectRow(shown)
            self._quiet_selection = False
        QTimer.singleShot(0, back)  # not from inside the selection change itself

    def _refresh_editor(self, entries, lib) -> None:
        """The transition of the song in the decks (or of the selected row when nothing plays)."""
        e = self.ctl.engine
        row, deck = e.index, e.cur_deck
        if self._follows_selection():
            row, deck = self.setlist.selected_row() or 0, 1
        after = e.following(row)  # played songs are skipped
        key = (row, after, deck, *(id(entries[r]) if r is not None and r < len(entries) else None for r in (row, after)),
               id(lib))
        if self._editor_key == key:
            return
        self._editor_key = key
        entry = entries[row] if row < len(entries) else None
        track = lib.get(entry.path) if entry else None
        nxt = lib.get(entries[after].path) if entry and after is not None else None
        self.editor.show_entry(entry, track, nxt, deck, self.ctl.all_profiles(), self.ctl.session.default_profile)
