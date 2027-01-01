"""Qt wiring: controller (engine + bridge + OS2L + persistence) and application entry point."""
import logging
import logging.handlers
import os
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

from PySide6.QtCore import QLibraryInfo, QLocale, QLockFile, QObject, Qt, QTimer, QTranslator, Signal
from PySide6.QtGui import QFontDatabase, QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from braindj import config, i18n, storage
from braindj.engine import Engine, Load
from braindj.library import Track, load_library, relink
from braindj.model import CueRef, Entry, Session, Transition
from dataclasses import replace

from braindj.blocks import Block
from braindj.profiles import CUSTOM, STARTER, Profile, default_profile
from braindj.recorder import Recorder
from braindj.vdj.os2l import TELEMETRY_BY_ID, Os2lServer
from braindj.vdj.shortcuts import MAPPER_NAME, TELEMETRY_SCALE, render_mapper

log = logging.getLogger("braindj.app")
SILENT_S = 3.0  # no OS2L message for this long: VirtualDJ is not connected (or its telemetry loop died)


class Controller(QObject):
    message = Signal(float, dict)  # (arrival time, OS2L event): emitted on the server thread, delivered queued on the GUI thread
    connection = Signal(bool)
    library_loaded = Signal()
    changed = Signal()  # setlist or session changed: views must rebuild
    calibrated = Signal(object)  # (delay, press) found, or None
    setlist_report = Signal(str, bool)  # (text, something to fix): the setlist on this PC, shown when it changes

    def __init__(self, session: Session, user_profiles: dict[str, Profile], bridge=None, serve: bool = True):
        super().__init__()
        self.session, self.user_profiles, self.bridge = session, user_profiles, bridge
        if bridge is not None:
            bridge.key_delays = session.key_delays
        if not session.starter_profiles:  # the profiles that used to be built in become the user's, once
            for p in STARTER.values():
                user_profiles.setdefault(p.id, p)
            session.starter_profiles = True
            storage.save_profiles(user_profiles)
            storage.save_session(session)
        self.engine = Engine(session, {}, log=logging.getLogger("braindj.engine").info, profiles=user_profiles)
        self._closed = False
        self._last_msg, self._last_telemetry = float("-inf"), float("-inf")
        self._db_mtime: float | None = None
        self._reported: tuple | None = None  # the setlist problems last shown
        self.recorder: Recorder | None = None  # a hand-made mix being recorded (Registra)
        self.server = None
        self.message.connect(self._on_message)
        self.connection.connect(self._on_connection)
        if serve:
            try:
                self.server = Os2lServer(lambda m: None if self._closed else self.message.emit(time.monotonic(), m), on_connect=lambda: self.connection.emit(True),
                                         on_disconnect=lambda: self.connection.emit(False))
            except OSError as e:
                log.error("Porta OS2L %d occupata: %s", config.OS2L_PORT, e)
        self._save = QTimer(self, singleShot=True, interval=500, timeout=self.flush)
        self._tick = QTimer(self, interval=25, timeout=self._on_tick, timerType=Qt.PreciseTimer)  # coarse = ~16 ms steps on Windows
        self._db = QTimer(self, interval=5000, timeout=self.poll_library)
        self._tick.start()
        self._db.start()
        self.poll_library()
        self._send("telemetry.rec_stop")  # a recording loop outlives BrainDJ in VirtualDJ

    # ---- profiles, library ----
    def all_profiles(self) -> dict[str, Profile]:
        return self.user_profiles

    def save_profile(self, p: Profile) -> None:
        self.user_profiles[p.id] = p
        storage.save_profiles(self.user_profiles)
        self.save_soon()
        self.changed.emit()

    def rename_profile(self, pid: str, label: str) -> None:
        self.save_profile(replace(self.user_profiles[pid], label=label))

    def update_profile(self, pid: str, blocks: list[Block]) -> None:
        """New blocks for a profile: the transitions that use it get them too (a profile is what they follow)."""
        p = replace(self.user_profiles[pid], blocks=tuple(b.copy() for b in blocks))
        for e in self.session.setlist:
            if e.transition and e.transition.profile == pid:
                e.transition.blocks = p.copy_blocks()
        self.save_profile(p)

    def delete_profile(self, pid: str) -> None:
        """Transitions that use it move to the default profile; their own custom transition stays."""
        self.user_profiles.pop(pid, None)
        if self.session.default_profile == pid:
            self.session.default_profile = next(iter(self.user_profiles), "")
        p = default_profile(self.user_profiles, self.session.default_profile)
        for e in self.session.setlist:
            tr = e.transition
            if tr and tr.profile == pid:
                if p.id == CUSTOM and tr.custom is None:  # no profile left: a plain quick mix of its own
                    tr.custom = p.copy_blocks()
                tr.profile = p.id
                tr.blocks = [b.copy() for b in tr.custom] if p.id == CUSTOM else p.copy_blocks()
        storage.save_profiles(self.user_profiles)
        self.save_soon()
        self.changed.emit()

    def poll_library(self) -> None:
        """Re-read database.xml (in a thread) when VirtualDJ changed it."""
        try:
            mtime = config.VDJ_DATABASE.stat().st_mtime
        except OSError:
            return
        if mtime == self._db_mtime:
            return
        self._db_mtime = mtime
        paths = [e.path for e in self.session.setlist]

        def work():
            try:
                found = scan_library(paths)
            except Exception:
                log.exception("Lettura di database.xml fallita")
                return
            QTimer.singleShot(0, self, lambda: self._set_library(*found))  # back to the GUI thread

        threading.Thread(target=work, name="library", daemon=True).start()

    def _set_library(self, lib: dict[str, Track], moved: dict[str, str] | None = None,
                     missing: set[str] = frozenset()) -> None:
        """`moved`: setlist paths found under another folder on this PC; `missing`: setlist files not on disk."""
        self.engine.library = lib
        log.info("Libreria: %d brani", len(lib))
        moved = {k: v for k, v in (moved or {}).items() if any(e.path == k for e in self.session.setlist)}
        for e in self.session.setlist:
            if e.path in moved:
                log.info("Brano ricollegato alla libreria di questo PC: %s -> %s", e.path, moved[e.path])
                e.path = moved[e.path]
        if moved:
            self.save_soon()
        cues = self._drop_missing_cues()
        self.engine.on_setlist_changed()  # the preloaded song may have left the library, or lost its start cue
        self._report(moved, missing, cues)
        self.library_loaded.emit()

    def _drop_missing_cues(self) -> list[str]:
        """Transitions on a cue that VirtualDJ no longer has go back to the automatic point. Returns what changed."""
        lib, entries, dropped = self.engine.library, self.session.setlist, []

        def lacks(track: Track, num: int) -> bool:
            return all(c.num != num for c in track.cues)

        for i, e in enumerate(entries):
            t, out = e.transition, lib.get(e.path)
            if not t:
                continue
            if out and (num := t.start.cue_num) and lacks(out, num):
                dropped.append(i18n.tr("«{title}»: cue di uscita {num}", title=out.title, num=num))
                t.start = CueRef("end_cue")  # the offset goes too: it was measured from that cue
            nxt = lib.get(entries[i + 1].path) if i + 1 < len(entries) else None
            k = self.engine.following(i)  # not the row below when that one was played: the choice may be for this one
            after = lib.get(entries[k].path) if k is not None else None
            if nxt and (num := t.incoming_cue.cue_num) and lacks(nxt, num) and lacks(after or nxt, num):
                dropped.append(i18n.tr("«{title}»: cue d'ingresso {num}", title=nxt.title, num=num))
                t.incoming_cue = CueRef("start_cue")
        if dropped:
            self.save_soon()
        return dropped

    def _report(self, moved: dict[str, str], missing: set[str], cues: list[str]) -> None:
        """What to fix in VirtualDJ before playing this setlist here (another PC, music moved): once per change."""
        lib, entries = self.engine.library, self.session.setlist
        lost = [Path(e.path).stem for e in entries if e.path not in lib]
        gone = [lib[e.path].title for e in entries if e.path in missing and e.path in lib]
        problems = (tuple(lost), tuple(gone))
        if not (moved or cues) and problems == self._reported:
            return
        self._reported = problems
        if not (moved or cues or any(problems)):
            return

        def bullets(items, limit=12):
            more = [i18n.tr("… e altri {n}", n=len(items) - limit)] if len(items) > limit else []
            return "\n".join(f"• {x}" for x in list(items[:limit]) + more)

        parts = [text + "\n" + bullets(items) for text, items in (
            (i18n.tr("Ricollegati ai file di questo PC ({n}):", n=len(moved)), [Path(p).stem for p in moved.values()]),
            (i18n.tr("Non trovati nella libreria di VirtualDJ ({n}):", n=len(lost)), lost),
            (i18n.tr("File che non esistono su questo PC ({n}):", n=len(gone)), gone),
            (i18n.tr("Cue usate dalle transizioni che in VirtualDJ non esistono ({n}): ora vale il punto "
                     "automatico.", n=len(cues)), cues)) if items]
        self.setlist_report.emit("\n\n".join(parts), bool(cues) or any(problems))

    # ---- OS2L in, commands out ----
    def _on_connection(self, ok: bool) -> None:
        log.info("VirtualDJ %s", "connesso" if ok else "disconnesso")

    def _on_message(self, now: float, msg: dict) -> None:
        """`now`: when the server thread read it, so a busy GUI thread does not make the sample look newer."""
        self._last_msg = now
        meta = TELEMETRY_BY_ID.get(msg.get("id")) if msg.get("evt") == "cmd" else None
        if meta and isinstance(msg.get("param"), (int, float)):
            self.engine.on_sample(now, meta[0], meta[1], msg["param"] / TELEMETRY_SCALE)
            if self.recorder and meta[1].startswith("rec_"):
                self.recorder.sample(now, meta[0], meta[1], msg["param"] / TELEMETRY_SCALE)

    def vdj_alive(self, now: float) -> bool:
        return now - self._last_msg < SILENT_S

    def _on_tick(self) -> None:
        now = time.monotonic()
        try:
            cmds = self.engine.tick(now)
        except Exception:  # a bug must not freeze the mix in silence: log it and show it
            log_unhandled(*sys.exc_info())
            self.engine.alarm, cmds = i18n.tr("Errore interno di BrainDJ: i dettagli sono in braindj.log"), []
        for cmd in cmds:
            self._send(cmd)
        if self.recorder:
            self.recorder.tick(self.engine.decks)
        if not self.engine.auto and not self.vdj_alive(now) and now - self._last_telemetry > 5:
            # Manual mode only watches, but VirtualDJ must be asked to stream telemetry (read-only queries).
            self._last_telemetry = now
            self._send("telemetry.fast")
            self._send("telemetry.slow")
        elif (not self.engine.auto and not self.recorder  # a recording pauses the slow loop on purpose
              and self.engine.slow_stale(now) and now - self._last_telemetry > 5):
            self._last_telemetry = now
            self._send("telemetry.slow")
        s = self.session
        if (s.index, s.deck) != (self.engine.index, self.engine.cur_deck):
            s.index, s.deck = self.engine.index, self.engine.cur_deck
            self.save_soon()

    def _send(self, cmd) -> None:
        if self.bridge is None:
            log.info("(senza bridge) %s", cmd)
        elif isinstance(cmd, Load):
            self.bridge.load_track(cmd.deck, cmd.search_text)
        else:
            self.bridge.send(cmd)

    # ---- user actions ----
    def set_auto(self, auto: bool) -> None:
        if auto and self.recorder:  # BrainDJ's own commands must not end up in the recording
            self.recorder = None
            self._send("telemetry.rec_stop")
        if not auto and self.engine.preview:
            self.engine.set_preview(None)
        self.engine.set_auto(auto)
        if not auto and self.bridge is not None:
            self.bridge.clear()  # e.g. a load still waiting for the search to settle
        self.session.auto_mode = auto
        self.save_soon()

    def set_preview(self, entry: Entry | None) -> None:
        """Preview button of a transition card: loop that transition (Automatic mode), None = stop."""
        if entry is None:
            if self.engine._sched:  # mid-transition: drop what is still to come; Automatic would finish the mix or redo it
                self.set_auto(False)
            else:
                self.engine.set_preview(None)
            return
        row = next((i for i, x in enumerate(self.session.setlist) if x is entry), None)
        if row is not None:
            self.set_auto(True)
            self.engine.set_preview(row)

    def deck_command(self, deck: int, action: str) -> None:
        """Play/Pause buttons of a deck card. A click is the user acting, so it is sent in Manual mode too."""
        self._send(f"d{deck}.{action}")

    def start_recording(self) -> str | None:
        """Registra: record the mix the user makes by hand. Returns why it cannot start (in the UI language), or None."""
        e, now = self.engine, time.monotonic()
        if e.auto:
            return i18n.tr("Passa prima in modalità manuale (Automix OFF).")
        if self.bridge is None or not self.vdj_alive(now):
            return i18n.tr("VirtualDJ non è connesso.")
        playing = [n for n in (1, 2) if e.decks[n].playing]
        if not playing:
            return i18n.tr("Fai partire il brano uscente, poi premi Registra.")
        out = min(playing, key=lambda n: e.decks[n].since)  # both playing: the one that started first is leaving
        self.recorder = Recorder(out, now)
        self._send("telemetry.rec")
        log.info("Registrazione del mix: uscente Deck %s", "AB"[out - 1])
        return None

    def stop_recording(self) -> tuple[int, Transition, list[str]] | str | None:
        """(setlist row of the outgoing song, recorded transition, notes), or why there is none (UI language)."""
        rec, self.recorder = self.recorder, None
        if rec is None:
            return None
        self._send("telemetry.rec_stop")
        e = self.engine
        row, out_track = e.identify(rec.out)
        if row is None:
            return i18n.tr("Il brano uscente non è in scaletta: aggiungilo e registra di nuovo.")
        _, in_track = e.identify(3 - rec.out, want=row + 1)
        tran, notes = rec.result(out_track, in_track)
        if tran is None:
            return notes[0]
        nxt = self.session.setlist[row + 1].path if row + 1 < len(self.session.setlist) else None
        if in_track and in_track.path != nxt:
            notes.append(i18n.tr("Il brano entrante non è il successivo in scaletta."))
        log.info("Mix registrato: %d blocchi, %.1f s", len(tran.blocks), tran.duration_s)
        return row, tran, notes

    def apply_recording(self, row: int, tran: Transition) -> None:
        old = self.session.setlist[row].transition
        tran.custom_name = old.custom_name if old else ""  # it replaces the custom transition, keeping its name
        self.session.setlist[row].transition = tran
        self.transition_edited(True)  # the incoming cue may have changed
        self.changed.emit()

    def set_mark_played(self, on: bool) -> None:
        self.session.mark_played = on
        if not on:  # a darkened row would still be skipped
            for e in self.session.setlist:
                e.played = False
        self.save_soon()

    def calibration_problem(self) -> str | None:
        """Why the key-delay calibration cannot run now (Italian), or None."""
        e = self.engine
        if self.bridge is None or not self.vdj_alive(time.monotonic()):
            return i18n.tr("VirtualDJ non è connesso.")
        if e.auto:
            return i18n.tr("Passa prima in modalità manuale (Automix OFF).")
        if any(d.playing for d in e.decks.values()):
            return i18n.tr("Metti in pausa entrambi i deck.")
        if not all(d.length for d in e.decks.values()):
            return i18n.tr("Carica un brano su entrambi i deck.")
        return None

    def calibrate(self) -> None:
        """Key-delay calibration on a worker thread (it waits for telemetry); `calibrated` reports the result."""
        from braindj.vdj.calibrate import calibrate

        def read(what):
            return self.engine.xf if what == "xf" else self.engine.decks[what].pos

        def work():
            try:
                found = calibrate(self.bridge, read, log=log.info)
            except Exception:
                log.exception("Taratura fallita")
                found = None
            QTimer.singleShot(0, self, lambda: self._calibrated(found))  # back to the GUI thread

        threading.Thread(target=work, name="calibrate", daemon=True).start()

    def _calibrated(self, found) -> None:
        if found:
            self.session.key_delays = tuple(found)
            self.save_soon()
        self.calibrated.emit(found)

    def play_setlist(self, index: int | None = None, from_song_start: bool = False) -> None:
        """Play button of the setlist card (first song not played yet) or "Riproduci playlist da qui" (that row, even
        if played): Automatic. With a song on air the chosen one comes next, mixed in; otherwise it starts now."""
        if index is None:
            index = next((i for i, x in enumerate(self.session.setlist) if not x.played), 0)
        if self.engine.preview:  # the setlist plays on, it does not loop one transition
            self.engine.set_preview(None)
        self.set_auto(True)  # like the switch: it also ends a recording, which must not catch BrainDJ's own commands
        if any(d.playing for d in self.engine.decks.values()) and index < len(self.session.setlist):
            self.engine.play_next(self.session.setlist[index])
        else:
            self.engine.start(index, from_song_start)

    def set_setlist(self, entries: list[Entry]) -> None:
        """New order/content: the engine keeps following the entry that is currently playing."""
        old, e = self.session.setlist, self.engine
        cur = old[e.index] if 0 <= e.index < len(old) else None
        to = old[e._to] if e._to is not None and e._to < len(old) else None  # a running transition's incoming entry
        self.session.setlist = entries
        e.index = next((i for i, x in enumerate(entries) if x is cur), min(e.index, max(len(entries) - 1, 0)))
        e._to = next((i for i, x in enumerate(entries) if x is to), None)
        e.on_setlist_changed()
        self.save_soon()
        self.changed.emit()

    def remove_rows(self, rows: list[int]) -> None:
        self.set_setlist([x for i, x in enumerate(self.session.setlist) if i not in rows])

    def transition_edited(self, reload_next: bool) -> None:
        if reload_next:
            self.engine.on_setlist_changed()
        self.save_soon()

    def replace_all(self, session: Session, profiles: dict[str, Profile]) -> None:
        """Import: save the new data now. The caller restarts the app, which rebuilds everything from it."""
        self._tick.stop()  # the engine still follows the old setlist: it must not write into the new session
        self.engine.set_auto(False)
        session.key_delays = self.session.key_delays  # calibrated for this PC, not the exporting one
        session.auto_mode = False
        self.session, self.user_profiles = session, profiles
        storage.save_profiles(profiles)
        self.flush()

    def save_soon(self) -> None:
        self._save.start()

    def flush(self) -> None:
        storage.save_session(self.session)

    def close(self) -> None:
        self._closed = True  # the server thread may still deliver a message while Qt tears down
        self._tick.stop()
        self.flush()
        if self.server:
            self.server.close()
        if self.bridge:
            self.bridge.close()


_logged: set[tuple] = set()


def log_unhandled(kind, value, tb) -> None:
    """The exe has no console: an unhandled error goes to braindj.log, once per place (a slot that fails at every
    tick would flood it)."""
    key = (kind, *(f"{f.filename}:{f.lineno}" for f in traceback.extract_tb(tb)[-1:]))
    if key not in _logged:
        _logged.add(key)
        log.error("Errore non gestito", exc_info=(kind, value, tb))


def scan_library(paths: list[str], exists=os.path.exists) -> tuple[dict[str, Track], dict[str, str], set[str]]:
    """Worker thread: the library, the setlist paths it relinks to this PC's files, and the setlist files not on disk."""
    lib = load_library(config.VDJ_DATABASE)
    moved = relink(paths, lib)
    return lib, moved, {p for p in (moved.get(q, q) for q in paths) if p in lib and not exists(p)}


def setup_logging() -> None:
    """The `braindj` loggers write to braindj.log (there is no log view in the window)."""
    root = logging.getLogger("braindj")
    root.setLevel(logging.INFO)
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    # bounded: with VirtualDJ closed a failed telemetry restart is logged every few seconds
    fh = logging.handlers.RotatingFileHandler(config.LOG_PATH, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    root.addHandler(fh)
    sys.excepthook = log_unhandled  # Qt slots included: PySide hands their errors to it
    threading.excepthook = lambda a: log_unhandled(a.exc_type, a.exc_value, a.exc_traceback)


def single_instance(wait_ms: int = 5000) -> QLockFile | None:
    """This BrainDJ's lock, or None if another one runs (a double click on the slow one-file exe): two would both drive
    VirtualDJ, and the one closed last would overwrite the other's session. The wait covers a restart."""
    lock = QLockFile(str(config.DATA_DIR / "braindj.lock"))
    return lock if lock.tryLock(wait_ms) else None


_restart = False


def restart(window) -> None:
    """Close BrainDJ (saving as usual) and start it again: after an import or an update."""
    global _restart
    _restart = True
    window.close()


def _relaunch() -> None:
    """Runs after the window closed, so the old instance has already freed the OS2L port."""
    args = [sys.executable] if config.FROZEN else [sys.executable, "-m", "braindj"]
    # PyInstaller: without the reset the new exe would reuse this process's unpacked files, deleted on exit.
    subprocess.Popen(args, cwd=config.ROOT, env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"})


def main() -> None:
    from braindj.ui.main_window import MainWindow
    from braindj.vdj.bridge import AhkBridge

    if sys.platform == "win32":  # own taskbar entry, with our icon instead of python.exe's
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("BrainDJ")
    app = QApplication(sys.argv)
    app.setWindowIcon(QIcon(str(config.LOGO)))  # every window and dialog
    for font in sorted(config.FONTS_DIR.glob("*.otf")):
        QFontDatabase.addApplicationFont(str(font))
    app.setEffectEnabled(Qt.UI_AnimateTooltip, False)  # the roll-in animation showed tooltips as an empty box first
    setup_logging()
    system = (QLocale.system().uiLanguages() or [QLocale.system().name()])[0]  # Windows display language first
    lock = single_instance()
    if lock is None:
        i18n.set_language(i18n.resolve("system", system))
        QMessageBox.warning(None, "BrainDJ", i18n.tr("BrainDJ è già aperto: usa la finestra che c'è già."))
        return
    if config.FROZEN:
        from braindj import updater
        threading.Thread(target=updater.cleanup, args=(Path(sys.executable),), name="cleanup", daemon=True).start()
    first_run = not config.SESSION_PATH.exists()
    try:
        storage.daily_backup(config.BACKUP_DIR, config.SESSION_PATH, config.PROFILES_PATH)
    except OSError:
        log.exception("Backup giornaliero non riuscito")
    session = storage.load_session()
    session.auto_mode = False  # always start in Manual: nothing plays by surprise
    i18n.set_language(i18n.resolve(session.language, system))
    if not system.lower().startswith(i18n.language()):
        QLocale.setDefault(QLocale(i18n.language()))  # numbers (0.5 / 0,5) follow the chosen language
    qt = QTranslator(app)  # Qt's own texts: Yes/No/Close buttons, file dialogs
    if qt.load(QLocale(i18n.language()), "qtbase", "_", QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
        app.installTranslator(qt)
    ctl = Controller(session, storage.load_profiles(), AhkBridge())
    win = MainWindow(ctl)
    win.show()
    if ctl.server is None:
        QTimer.singleShot(0, lambda: QMessageBox.warning(win, "BrainDJ", i18n.tr(
            "La porta {port} è occupata da un altro programma: BrainDJ non riceve lo stato di VirtualDJ e non può "
            "mixare. Chiudi quel programma e riapri BrainDJ.", port=config.OS2L_PORT)))
    if storage.recovered:  # set aside, not lost: say where, or an empty setlist would look like everything is gone
        QTimer.singleShot(0, lambda: QMessageBox.warning(win, i18n.tr("File danneggiato"), i18n.tr(
            "Non riesco a leggere questi file, li ho messi da parte senza cancellarli:\n{files}\n\n"
            "Le copie dei giorni precedenti sono in {folder}.",
            files="\n".join(str(p) for p in storage.recovered), folder=config.BACKUP_DIR)))
    mapper = config.VDJ_MAPPERS / MAPPER_NAME
    # an update changed the shortcuts or the telemetry: the old mapper would feed the engine wrong values
    stale = mapper.exists() and mapper.read_bytes() != render_mapper().encode("utf-8")
    if first_run:
        win.open_wizard()
    elif stale:
        from braindj.ui.wizard import offer_mapper_update
        QTimer.singleShot(0, lambda: offer_mapper_update(win))  # inside the event loop, over the shown window
    code = app.exec()
    lock.unlock()
    if _restart:
        _relaunch()
    sys.exit(code)
