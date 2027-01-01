"""Smoke tests for the Qt UI (offscreen): the window builds, follows telemetry and edits the session."""
import json
import os
import time
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QEvent, QObject, QPoint, Qt
from PySide6.QtGui import QFontDatabase
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QFormLayout, QMainWindow, QMenu, QPushButton

from braindj import config, storage
from braindj.app import Controller
from braindj.blocks import Block
from braindj.engine import State
from braindj.library import load_library
from braindj.model import Entry, Session
from braindj.recorder import Recorder
from braindj.ui.main_window import MainWindow

FIXTURE = Path(__file__).parent / "fixtures" / "database_sample.xml"



class _ShowSpy(QObject):
    def __init__(self):
        super().__init__()
        self.stray = []

    def eventFilter(self, obj, ev):
        if (ev.type() == QEvent.Show and obj.isWidgetType() and obj.isWindow()
                and not isinstance(obj, (QMainWindow, QDialog, QMenu))
                and obj.windowType() not in (Qt.Popup, Qt.ToolTip)):  # combo lists, tooltips
            self.stray.append(type(obj).__name__)
        return False


@pytest.fixture(scope="session", autouse=True)
def app_font():
    """The app's own font: a fallback one has other widths, and the layouts wrap elsewhere."""
    app = QApplication.instance() or QApplication([])
    for f in config.FONTS_DIR.glob("*.otf"):
        QFontDatabase.addApplicationFont(str(f))
    yield app


@pytest.fixture(autouse=True)
def no_stray_windows():
    """A child made visible before it has a parent shows up for a moment as a separate window."""
    app = QApplication.instance() or QApplication([])
    spy = _ShowSpy()
    app.installEventFilter(spy)
    yield
    app.removeEventFilter(spy)
    assert spy.stray == []

@pytest.fixture
def window(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(config, "VDJ_DATABASE", FIXTURE)
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "LOG_PATH", tmp_path / "braindj.log")
    monkeypatch.setattr(storage, "save_session", lambda s, path=None: None)
    monkeypatch.setattr(Controller, "poll_library", lambda self: None)  # the library is set by hand below
    paths = list(load_library(FIXTURE))[:3]
    ctl = Controller(Session(setlist=[Entry(p) for p in paths]), {}, bridge=None, serve=False)
    ctl.engine.library = load_library(FIXTURE)
    win = MainWindow(ctl)
    yield win
    ctl._tick.stop()
    win.timer.stop()
    win.deleteLater()  # the app-wide style sheet is re-applied to every live window: do not let them pile up
    app.sendPostedEvents(None, QEvent.DeferredDelete)


def test_window_builds_and_lists_the_setlist(window):
    window.refresh()
    assert window.setlist.model.rowCount() == 3
    assert window.editor.list.count() > 0  # default Classic Mix blocks for the selected pair


def test_follows_telemetry(window):
    e, lib = window.ctl.engine, window.ctl.engine.library
    t = lib[window.ctl.session.setlist[0].path]
    now = time.monotonic()
    for k in range(3):  # playing = moved in two samples in a row
        e.on_sample(now + k * 0.2, 1, "elapsed_ms", 20000 + k * 200)
        e.on_sample(now + k * 0.2, 2, "elapsed_ms", 0)
    e.on_sample(now, 1, "length_ms", round(t.length * 1000))
    window.refresh()
    assert window.decks[1].title.text() == t.title
    assert window.decks[1].live.text() == "IN ONDA"


def _drop(table, row, y_offset):
    """A real QDropEvent from the table to itself, on a cell of any column."""
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QDropEvent
    r = table.visualRect(table.model().index(row, 4))
    ev = QDropEvent(QPointF(r.center().x(), r.center().y() + y_offset), Qt.MoveAction,
                    table.model().mimeData([table.model().index(0, 0)]), Qt.LeftButton, Qt.NoModifier)
    ev.setDropAction(Qt.MoveAction)
    return ev


def test_reorder_by_drop_follows_the_playing_entry(window):
    ctl, view = window.ctl, window.setlist
    before = list(ctl.session.setlist)
    window.refresh()
    window.show()
    view.table.selectRow(0)
    view.table.dropEvent(_drop(view.table, 2, 20))  # below the last row's middle, on a middle column
    assert ctl.session.setlist == before[1:] + before[:1] and ctl.session.setlist[-1] is before[0]
    assert ctl.engine.index == 2  # entry 0 was current and moved to the end
    window.refresh()
    assert [view.model.item(r, 1).text() for r in range(3)] == ["1", "2", "3"]  # the table is intact
    assert all(view.model.item(r, c) is not None for r in range(3) for c in range(8))
    assert view.selected_row() == 2  # the moved row stays selected


def test_add_and_remove(window):
    ctl = window.ctl
    ctl.set_setlist(ctl.session.setlist + [Entry(ctl.session.setlist[0].path)])
    assert len(ctl.session.setlist) == 4
    ctl.remove_rows([1])
    assert len(ctl.session.setlist) == 3


def test_manual_by_default_and_toggle(window):
    assert not window.ctl.engine.auto
    window.auto.setChecked(True)
    assert window.ctl.engine.auto and window.ctl.session.auto_mode


def test_play_button_always_starts_from_the_first_song(window):
    window.setlist.table.selectRow(2)
    window.setlist.play.click()
    e = window.ctl.engine
    assert e.auto and e.index == 0 and window.ctl.session.auto_mode
    window.refresh()
    assert window.auto.isChecked()


def test_play_button_ends_a_running_preview(window):
    window.ctl.set_preview(window.ctl.session.setlist[1])
    assert window.ctl.engine.preview
    window.setlist.play.click()
    assert not window.ctl.engine.preview and window.ctl.engine.index == 0


def test_start_playlist_from_a_row(window):
    window.setlist.play_from_requested.emit(2)  # what "Riproduci playlist da qui" emits for the third row
    assert window.ctl.engine.auto and window.ctl.engine.index == 2


def test_add_tracks_dialog_appends_the_ticked_songs_in_tick_order(window, monkeypatch):
    from braindj.ui.search import AddTracksDialog
    lib, ctl = window.ctl.engine.library, window.ctl
    a, b = sorted(lib.values(), key=lambda t: t.title)[:2]
    ticked = []

    def run(dlg):
        for t in (b, a):  # b first
            dlg.box.setText(t.title)
            dlg._refresh()  # skip the typing pause; a new search keeps the earlier ticks
            item = next(dlg.list.item(i) for i in range(dlg.list.count()) if dlg.list.item(i).data(Qt.UserRole) == t.path)
            dlg._row_clicked(item)  # a click on the row ticks it
        dlg.box.setText(b.title)
        dlg._refresh()
        ticked.append(dlg.list.item(0).checkState() == Qt.Checked)
        return QDialog.Accepted

    monkeypatch.setattr(AddTracksDialog, "exec", run)
    window._add_tracks()
    assert ticked == [True] and [e.path for e in ctl.session.setlist][-2:] == [b.path, a.path]
    assert len(ctl.session.setlist) == 5


def test_import_playlist_appends_matches_and_reports_missing(window, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog, QMessageBox
    txt = tmp_path / "party.txt"
    txt.write_text("Bob - No Cues\nNobody - Nothing\n", encoding="cp1252")
    shown = []
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(txt), ""))
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: shown.append(a[2]))
    window._import_playlist()
    assert window.ctl.session.setlist[-1].path.endswith("No Cues.ogg") and len(window.ctl.session.setlist) == 4
    assert "Nobody - Nothing" in shown[0]


def test_empty_search_lists_nothing(window):
    from braindj.ui.search import AddTracksDialog
    dlg = AddTracksDialog(window, window.ctl.engine.library, set(), [])
    assert dlg.list.count() == 0 and not dlg.buttons.button(dlg.buttons.StandardButton.Ok).isEnabled()
    dlg.box.setText("anna")
    dlg._refresh()  # skip the typing pause
    assert dlg.list.count() == 1
    dlg.deleteLater()


def test_setlist_search_hides_the_other_rows(window):
    window.refresh()
    lib, entries = window.ctl.engine.library, window.ctl.session.setlist
    title = lib[entries[1].path].title
    window.setlist.filter.setText(title.upper())
    hidden = [window.setlist.table.isRowHidden(i) for i in range(3)]
    assert not hidden[1] and hidden.count(False) == sum(lib[e.path].title == title for e in entries)
    window.ctl.set_setlist(entries + [Entry(entries[0].path)])  # a rebuild keeps the filter
    window.refresh()
    assert window.setlist.table.isRowHidden(3) == hidden[0]
    window.setlist.filter.clear()
    assert not any(window.setlist.table.isRowHidden(i) for i in range(4))


def test_cover_shows_a_placeholder_then_the_real_one(window, monkeypatch, tmp_path):
    from PySide6.QtGui import QColor, QImage
    from braindj import library
    from braindj.ui import icons
    img = QImage(8, 8, QImage.Format_RGB32)
    img.fill(QColor("red"))
    img.save(str(tmp_path / "c.png"))
    monkeypatch.setattr(library, "cover", lambda t: tmp_path / "c.png")
    t = next(iter(window.ctl.engine.library.values()))
    ready = []
    icons.covers().ready.connect(ready.append)
    first = icons.cover(t, 33)  # a size no other test uses: not cached yet
    deadline = time.monotonic() + 5
    while not ready and time.monotonic() < deadline:
        QApplication.processEvents()
    assert ready == [t.path]
    assert icons.cover(t, 33).toImage().pixelColor(16, 16) == QColor("red") != first.toImage().pixelColor(16, 16)


def test_clear_setlist_asks_first(window, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.No)
    window._clear_setlist()
    assert len(window.ctl.session.setlist) == 3
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.Yes)
    e, now = window.ctl.engine, time.monotonic()
    e.set_auto(True)
    for k in range(3):
        e.on_sample(now + k * 0.2, 1, "elapsed_ms", 20000 + k * 200)
        e.tick(now + k * 0.2)
    window._clear_setlist()
    assert window.ctl.session.setlist == []
    e.tick(now + 1)
    window.refresh()
    assert window.setlist.model.rowCount() == 0


def test_setlist_locks_the_row_on_air_and_shows_the_default_mix(window, monkeypatch):
    from braindj.engine import State
    from braindj.ui import setlist as S, theme
    e = window.ctl.engine
    window.refresh()
    labels = {p.id: p.label for p in window.ctl.all_profiles().values()}
    assert window.setlist.model.item(1, S.MIX).text() == labels[window.ctl.session.default_profile]
    locked = lambda row: window.setlist.model.item(row, S.TRASH).data(S.LOCKED_ROLE)
    assert not locked(0)
    e.state, e.index = State.PLAYING, 1
    window.refresh()
    assert locked(1) and not locked(0)
    window.setlist._clicked(window.setlist.model.index(1, S.TRASH))  # the row on air stays
    assert len(window.ctl.session.setlist) == 3
    asked = []
    monkeypatch.setattr(theme, "confirm", lambda *a, **k: asked.append(a[2]) or False)
    window.setlist._clicked(window.setlist.model.index(0, S.TRASH))  # asked first: Cancel keeps it
    assert len(window.ctl.session.setlist) == 3 and len(asked) == 1
    monkeypatch.setattr(theme, "confirm", lambda *a, **k: True)
    window.setlist._clicked(window.setlist.model.index(0, S.TRASH))
    assert len(window.ctl.session.setlist) == 2
    e.state = State.IDLE
    window.ctl.set_setlist([])
    window.refresh()
    assert not window.setlist.play.isEnabled()


def test_state_badge_colors(window):
    from braindj.engine import State
    e = window.ctl.engine
    badge = lambda: (window.refresh(), window.state.property("badge"))[1]
    e.auto = True
    for state, kind in ((State.PRELOADING, "warn"), (State.READY, "ok"), (State.PLAYING, "off")):
        e.state = state
        assert badge() == kind
    e._missed = e.index
    assert badge() == "bad"
    e._missed, e.alarm = None, "x"
    assert badge() == "bad" and window.state.text() == "Problema"
    e.auto = False
    assert badge() == "off"


def test_settings_change_the_default_mix(window):
    from PySide6.QtWidgets import QComboBox
    combo = next(c for c in window._settings_dialog().findChildren(QComboBox) if c.findData("echo_out") >= 0)
    combo.setCurrentIndex(combo.findData("echo_out"))
    combo.activated.emit(combo.currentIndex())
    assert window.ctl.session.default_profile == "echo_out"
    assert window.ctl.engine.transition(2).profile == "echo_out"  # rows without a transition yet


def test_calibration_refuses_to_run_without_virtualdj(window, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    shown = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: shown.append(a[2]))
    dlg = window._settings_dialog()
    next(b for b in dlg.findChildren(QPushButton) if b.text() == "Taratura…").click()
    assert shown == ["VirtualDJ non è connesso."]
    dlg.done(0)


def test_card_sizes_are_saved_restored_and_reset(window):
    window.show()
    QApplication.processEvents()
    window._restore_layout()
    s = window.splitters["main"]
    total = sum(s.sizes())
    s.setSizes([total - 300, 300])
    s.splitterMoved.emit(0, 1)
    saved = dict(window.ctl.session.layout)
    assert set(saved) == set(window.splitters) | {"folded", "columns"}
    w2 = MainWindow(window.ctl)  # next start: same sizes
    w2.resize(window.size())
    w2.show()
    QApplication.processEvents()
    w2._restore_layout()
    assert w2.splitters["main"].sizes()[1] == s.sizes()[1]
    w2.timer.stop()
    w2.deleteLater()
    window.reset_layout()
    assert window.ctl.session.layout == {} and s.sizes()[1] != 300


def test_setlist_columns_resize_from_the_header(window):
    from braindj.ui import setlist as S
    window.show()
    QApplication.processEvents()
    window._restore_layout()
    view, h = window.setlist, window.setlist.header
    sizes = lambda: [h.sectionSize(c) for c in range(h.count())]
    default = sizes()

    def drag(dx):  # the border between title and artist
        x, y = h.sectionViewportPosition(S.ARTIST) - 1, h.height() // 2
        QTest.mousePress(h.viewport(), Qt.LeftButton, pos=QPoint(x, y))
        QTest.mouseMove(h.viewport(), QPoint(x + dx, y))
        QTest.mouseRelease(h.viewport(), Qt.LeftButton, pos=QPoint(x + dx, y))

    drag(40)
    assert h.sectionSize(S.TITLE) == default[S.TITLE] + 40 and h.sectionSize(S.ARTIST) == default[S.ARTIST] - 40
    assert h.length() == view.table.viewport().width()  # the trash stays in sight
    saved = sizes()
    view.reset_columns()
    assert sizes() == default
    window._restore_layout()  # as at the next start
    assert sizes() == saved
    window.resize(window.width() + 100, window.height())  # a wider card widens the title only
    QApplication.processEvents()
    assert h.length() == view.table.viewport().width() and h.sectionSize(S.ARTIST) == saved[S.ARTIST]
    view.reset_columns()
    drag(5000)  # the next column stops at its minimum
    assert h.sectionSize(S.ARTIST) == S.MIN_COL_W and h.length() == view.table.viewport().width()
    before = sizes()
    for bad in ("", "1,2", "a,b,c,d,e,f"):
        view.restore_columns(bad)
        assert sizes() == before


def test_hover_and_selection_cover_the_whole_setlist_row(window):
    from braindj.ui import setlist as S, theme
    window.show()
    QApplication.processEvents()
    t, model = window.setlist.table, window.setlist.model
    t.clearSelection()

    def edges(row):  # the color near both sides of every cell
        img = t.viewport().grab().toImage()
        k = img.devicePixelRatio()
        rects = [t.visualRect(model.index(row, c)) for c in range(model.columnCount())]
        return {img.pixelColor(int(x * k), int((r.top() + 4) * k)).name() for r in rects for x in (r.left() + 3, r.right() - 3)}

    plain = edges(1)
    QTest.mouseMove(t.viewport(), t.visualRect(model.index(1, S.LENGTH)).center())
    assert edges(1) == {theme.tok("hover")} != plain and edges(2) == plain
    QApplication.sendEvent(t.viewport(), QEvent(QEvent.Leave))
    assert edges(1) == plain
    t.selectRow(1)
    assert len(edges(1)) == 1 and edges(1) != plain


def test_start_from_a_row_shows_its_transition_at_once(window):
    window.setlist.table.selectRow(0)
    window.refresh()
    window.ctl.play_setlist(1, from_song_start=True)  # "Riproduci playlist da qui" on row 2: nothing plays yet
    window.refresh()
    assert window.editor.entry is window.ctl.session.setlist[1]


def test_long_titles_do_not_widen_the_transition_card(window):
    from dataclasses import replace
    e = window.ctl.engine
    e.library = {p: replace(t, title="Un titolo davvero lunghissimo " * 8) for p, t in e.library.items()}
    window.show()
    window._force_refresh()
    QApplication.processEvents()
    assert window.editor.title.text().startswith("«Un titolo")
    assert window.editor.minimumSizeHint().width() < 800  # was over 6000 px: the window grew past the screen


def test_theme_switch_is_in_the_settings(window):
    from braindj.ui.mode_switch import Switch
    dlg = window._settings_dialog()
    dark = dlg.findChildren(Switch)[0]
    assert dark.isChecked() == (window.ctl.session.theme == "dark")
    dark.click()
    assert window.ctl.session.theme == ("light" if dark.isChecked() is False else "dark")
    dark.click()
    assert window.ctl.session.theme == "dark"
    dlg.done(0)


def test_automix_switch_click_goes_automatic(window):
    window.auto.switch.click()
    assert window.ctl.engine.auto


def test_toggling_automix_keeps_the_transition_card(window):
    window.setlist.table.selectRow(0)
    window.ctl.engine.index = 1  # saved position differs from the selected row
    window.refresh()
    shown = window.editor.entry
    for on in (True, False, True):
        window.auto.setChecked(on)
        window.refresh()
        assert window.editor.entry is shown


def test_switch_keeps_its_size_in_a_form():
    from PySide6.QtWidgets import QFormLayout
    from braindj.ui.mode_switch import Switch
    w = QDialog()  # a real window on purpose: no_stray_windows allows dialogs
    form = QFormLayout(w)
    sw = Switch()
    form.addRow("Tema scuro", sw)
    w.resize(600, 100)
    w.show()
    QApplication.processEvents()
    assert sw.size() == sw.sizeHint()
    w.deleteLater()


def test_always_on_top_is_a_setting(window):
    from PySide6.QtCore import Qt
    from braindj.ui.mode_switch import Switch
    window.show()
    assert window.windowFlags() & Qt.WindowStaysOnTopHint
    dlg = window._settings_dialog()
    on_top = dlg.findChildren(Switch)[1]
    on_top.click()
    assert not window.ctl.session.on_top and not window.windowFlags() & Qt.WindowStaysOnTopHint
    assert window.isVisible()
    dlg.done(0)


def test_editor_lights_up_the_blocks_as_they_play(window):
    window.refresh()
    ed = window.editor
    blocks = ed.entry.transition.blocks
    rows = [ed.list.itemWidget(ed.list.item(r)) for r in range(ed.list.count())]
    ed.set_activity({id(blocks[0]): 1.0, id(blocks[1]): 0.4, id(blocks[2]): None})
    assert [r.property("run") for r in rows[:3]] == ["done", "active", ""]
    ed.set_activity({})
    assert {r.property("run") for r in rows} == {""}


def test_export_then_import_replaces_everything_and_restarts(window, tmp_path, monkeypatch):
    from braindj.profiles import STARTER
    from PySide6.QtWidgets import QFileDialog, QMessageBox
    from braindj.ui import main_window
    backup, saved, restarted = tmp_path / "b.braindj.json", [], []
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(backup), ""))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(backup), ""))
    monkeypatch.setattr(QMessageBox, "information", lambda *a: None)
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.Yes)
    monkeypatch.setattr(storage, "save_profiles", lambda p, path=None: saved.append(p))
    monkeypatch.setattr(main_window, "restart", lambda win: restarted.append(win))
    ctl = window.ctl
    dlg = window._settings_dialog()
    next(b for b in dlg.findChildren(QPushButton) if b.text() == "Esporta…").click()
    exported = list(ctl.session.setlist)
    ctl.set_setlist([])
    ctl.session.key_delays = (-1, 10)  # this PC's calibration survives the import
    next(b for b in dlg.findChildren(QPushButton) if b.text() == "Importa…").click()
    QApplication.processEvents()
    assert [e.path for e in ctl.session.setlist] == [e.path for e in exported]
    assert ctl.session.key_delays == (-1, 10) and saved == [STARTER] and restarted == [window]


def test_setup_wizard_walks_every_page_and_installs_the_mapper(window, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    from braindj.ui.wizard import SetupWizard
    from braindj.vdj.shortcuts import MAPPER_NAME, render_mapper
    monkeypatch.setattr(config, "VDJ_MAPPERS", tmp_path / "Mappers")
    monkeypatch.setattr(config, "VDJ_SETTINGS", tmp_path / "settings.xml")
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.Yes)
    wiz = SetupWizard(window)
    wiz.show()
    seen = []
    while True:
        wiz.currentPage().refresh()
        seen.append(wiz.currentPage().status.text())
        if wiz.currentPage().title().startswith("2 "):
            assert "non installata" in seen[-1]
            next(b for b in wiz.currentPage().findChildren(QPushButton) if b.text() == "Installa mappatura").click()
            assert (tmp_path / "Mappers" / MAPPER_NAME).read_bytes() == render_mapper().encode("utf-8")
            assert wiz.currentPage().status.text().startswith("✓")
        if wiz.currentId() == wiz.pageIds()[-1]:
            break
        wiz.next()
    assert len(seen) == 7 and "4 brani" in seen[1] and "3 brani" in seen[5]
    wiz.done(0)


def test_check_update_reports_up_to_date(window, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    from braindj import __version__, updater
    shown = []
    monkeypatch.setattr(updater, "latest_release", lambda: (f"v{__version__}", "https://x/BrainDJ.exe"))
    monkeypatch.setattr(QMessageBox, "information", lambda *a: shown.append(a[2]))
    dlg = window._settings_dialog()
    next(b for b in dlg.findChildren(QPushButton) if b.text() == "Controlla aggiornamenti").click()
    deadline = time.monotonic() + 5
    while not shown and time.monotonic() < deadline:
        QApplication.processEvents()
    assert shown == [f"Hai già l'ultima versione ({__version__})."]
    dlg.done(0)


def test_english_ui_builds_everywhere(tmp_path, monkeypatch):
    from braindj import i18n
    from braindj.ui.wizard import SetupWizard
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(Controller, "poll_library", lambda self: None)
    i18n.set_language("en")
    try:
        ctl = Controller(Session(setlist=[Entry(p) for p in list(load_library(FIXTURE))[:3]]), {}, bridge=None, serve=False)
        ctl.engine.library = load_library(FIXTURE)
        win = MainWindow(ctl)
        win.refresh()
        assert win.setlist.play.text() == "▶  Start playlist" and win.vdj.text() == "VirtualDJ not connected"
        assert "Transition" not in win.editor.title.text() and win.editor.list.count() > 0
        dlg = win._settings_dialog()
        assert dlg.windowTitle() == "Settings"
        assert {"Calibrate…", "Export…", "Check for updates"} <= {b.text() for b in dlg.findChildren(QPushButton)}
        dlg.done(0)
        wiz = SetupWizard(win)
        assert wiz.page(wiz.pageIds()[0]).title() == "Welcome to BrainDJ"
        wiz.done(0)
        ctl._tick.stop()
        win.timer.stop()
        win.deleteLater()
        app.sendPostedEvents(None, QEvent.DeferredDelete)
    finally:
        i18n.set_language("it")


def test_language_setting_asks_to_restart(window, monkeypatch):
    from PySide6.QtWidgets import QComboBox, QMessageBox
    from braindj.ui import main_window
    restarted = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.Yes)
    monkeypatch.setattr(main_window, "restart", lambda win: restarted.append(win))
    dlg = window._settings_dialog()
    combo = next(c for c in dlg.findChildren(QComboBox) if c.findData("en") >= 0)
    combo.setCurrentIndex(combo.findData("en"))
    combo.activated.emit(combo.currentIndex())
    QApplication.processEvents()
    assert window.ctl.session.language == "en" and restarted == [window]



def test_editor_rebuild_and_wizard_build_rows(window):
    """Paths that build widgets while the app runs: the no_stray_windows check watches them."""
    from braindj.ui.wizard import SetupWizard
    window.ctl.play_setlist(1, from_song_start=True)  # the editor rebuilds its block rows
    window.refresh()
    assert len(window.editor.entry.transition.blocks) > 1
    SetupWizard(window).deleteLater()


def test_deck_borders_follow_the_mix(window, monkeypatch):
    from braindj.engine import State
    from braindj.ui import main_window
    e, cards = window.ctl.engine, window.decks
    now = time.monotonic()
    for k in range(3):  # deck A plays (it moved in two samples in a row), deck B is stopped
        e.on_sample(now + k * 0.2, 1, "elapsed_ms", 20000 + k * 200)
        e.on_sample(now + k * 0.2, 2, "elapsed_ms", 0)
    window.refresh()
    assert (cards[1].property("glow"), cards[2].property("glow")) == ("ok", "off")
    seen = set()
    for k in range(4):  # in a transition the outgoing deck blinks, the incoming one keeps its status color
        monkeypatch.setattr(main_window.time, "monotonic", lambda k=k: now + k * main_window.BLINK_S)
        e.state, e.cur_deck = State.TRANSITION, 1
        window.refresh()
        seen.add(cards[1].property("glow"))
        assert cards[2].property("glow") == "off"  # stopped, like its STOP badge
    assert seen == {"ok", "off"}


def test_cards_fold_and_the_window_gets_shorter(window, monkeypatch):
    from PySide6.QtCore import QRect
    from braindj.ui.fold import DURATION_MS

    class Screen:  # the offscreen screen is 800x600: room for the window to grow back
        def availableGeometry(self):
            return QRect(0, 0, 3000, 3000)

    monkeypatch.setattr(window, "screen", lambda: Screen())
    window.show()
    QApplication.processEvents()
    window._restore_layout()
    QApplication.processEvents()
    rows, folds = window.splitters["rows"], window.folds

    def toggle(card, animate=True):
        folds.toggle(card, animate)
        if animate:
            folds._anim.setCurrentTime(DURATION_MS)
        QApplication.processEvents()

    before, height, deck = rows.sizes(), window.height(), window.decks[1].height()
    toggle(window.editor)  # its open neighbour keeps the whole row
    assert window.editor.height() < 80 and rows.sizes() == before and window.height() == height
    assert window.setlist.height() >= before[1] - 2
    toggle(window.setlist)  # the whole row folded: the window gets shorter, the decks do not move
    folded = rows.sizes()
    assert folded[1] < 80 and window.height() == height - (before[1] - folded[1])
    assert window.ctl.session.layout["folded"] == "editor,setlist"
    assert not window.editor.list.isVisible() and window.decks[1].height() == deck
    toggle(window.editor)  # it opens back to its height, the window grows again
    assert abs(rows.sizes()[1] - before[1]) <= 2 and abs(window.height() - height) <= 2
    assert window.editor.list.isVisible() and not window.setlist.table.isVisible()
    window.reset_layout()
    assert not folds.folded and window.setlist.table.isVisible() and window.decks[1].height() == deck


def test_a_maximized_window_keeps_the_decks_height_when_everything_folds(window):
    window.showMaximized()
    QApplication.processEvents()
    window._restore_layout()
    QApplication.processEvents()
    deck = window.decks[1].height()
    window.folds.set_folded(["editor", "setlist"])
    QApplication.processEvents()
    assert window.decks[1].height() == deck and window.splitters["rows"].sizes()[0] == deck
    window.folds.set_folded(["editor"])  # the setlist opens into the empty space
    QApplication.processEvents()
    assert window._tail.geometry().height() == 0 and window.decks[1].height() == deck


def test_folded_cards_are_all_the_same_height(window):
    window.show()
    window.folds.set_folded(["editor", "setlist"])
    QApplication.processEvents()
    assert window.editor.height() == window.setlist.height()


def test_bundled_font_loads():
    QApplication.instance() or QApplication([])
    fonts = sorted(config.FONTS_DIR.glob("*.otf"))
    assert len(fonts) == 4  # the weights the style sheet uses: 400, 600, 700, 800
    for f in fonts:
        assert QFontDatabase.applicationFontFamilies(QFontDatabase.addApplicationFont(str(f))) == ["Montserrat"]


def test_editor_warns_when_sync_will_be_skipped(window):
    from dataclasses import replace
    from braindj.profiles import STARTER
    ed = window.editor
    a, b = list(window.ctl.engine.library.values())[:2]
    profiles = {"classic_mix": STARTER["classic_mix"]}  # its play_incoming asks for sync
    ed.show_entry(Entry(a.path), replace(a, bpm=130.0), replace(b, bpm=90.0), 1, profiles)
    assert not ed.sync_warn.isHidden() and "130 → 90" in ed.sync_warn.text()
    ed.show_entry(Entry(a.path), replace(a, bpm=100.0), replace(b, bpm=110.0), 1, profiles)
    assert ed.sync_warn.isHidden()


def test_played_rows_are_darkened_and_play_starts_after_them(window):
    from braindj.ui import setlist as S
    entries = window.ctl.session.setlist
    assert len(entries) >= 2
    entries[0].played = True
    window.refresh()
    assert window.setlist.model.item(0, S.TITLE).data(S.PLAYED_ROLE)
    assert not window.setlist.model.item(1, S.TITLE).data(S.PLAYED_ROLE)
    window.ctl.play_setlist()
    assert window.ctl.engine.index == 1
    window.ctl.play_setlist(0, from_song_start=True)  # "Riproduci playlist da qui": that row, even if played
    assert window.ctl.engine.index == 0


def test_removing_the_incoming_song_during_a_mix_keeps_it_playing(window):
    from braindj.engine import State
    e, ctl = window.ctl.engine, window.ctl
    e.state, e.index, e.cur_deck, e._to = State.TRANSITION, 0, 1, 1
    e._to_track = e._track(1)
    ctl.remove_rows([1])
    assert e._to is None
    e._sched, e._end = [], 0.0
    e._run_transition(1.0, [])
    assert e.state is State.PLAYING and e.cur_deck == 2 and e.foreign is not None


def test_play_from_here_with_a_song_on_air_queues_it(window):
    e = window.ctl.engine
    e.decks[1].playing = True
    window.ctl.play_setlist(1, from_song_start=True)
    assert e.auto and not e._restart and e._next() == 1  # nothing is paused: row 2 comes after the song on air
    e.decks[1].playing = False
    window.ctl.play_setlist(1, from_song_start=True)
    assert e._restart and e.index == 1  # nothing plays: it starts now


def test_profiles_are_the_users_to_rename_update_and_delete(window):
    from braindj.blocks import Block
    ctl, s = window.ctl, window.ctl.session
    assert s.starter_profiles and set(ctl.user_profiles) >= {"classic_mix", "quick_mix", "echo_out"}
    s.setlist[0].transition = ctl.engine.transition(0)
    assert s.setlist[0].transition.profile == "classic_mix"
    ctl.rename_profile("classic_mix", "Il mio classico")
    assert ctl.user_profiles["classic_mix"].label == "Il mio classico"
    ctl.update_profile("classic_mix", [Block("play_incoming", {"sync": False})])
    assert [b.type for b in s.setlist[0].transition.blocks] == ["play_incoming"]  # who uses it follows
    s.default_profile = "classic_mix"
    s.setlist[1].transition = None  # a row without a transition gets the default profile
    s.setlist[0].transition.custom = [Block("pause_outgoing", {})]  # its own transition, not in use
    ctl.delete_profile("classic_mix")
    tr = s.setlist[0].transition
    assert "classic_mix" not in ctl.user_profiles and tr.profile == s.default_profile  # moved to the default one
    assert tr.blocks == list(ctl.user_profiles[s.default_profile].blocks) and tr.custom == [Block("pause_outgoing", {})]
    assert s.default_profile in ctl.user_profiles and ctl.engine.transition(1).profile == s.default_profile
    for pid in list(ctl.user_profiles):
        ctl.delete_profile(pid)
    assert ctl.engine.transition(1).profile == "custom" and ctl.engine.transition(1).blocks  # a plain quick mix
    assert tr.profile == "custom" and tr.blocks == tr.custom == [Block("pause_outgoing", {})]  # its own one is kept
    window._force_refresh()  # the editor and the setlist cope with no profiles at all


def test_editing_a_profile_or_custom_transition_needs_save(window, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    from braindj.ui import theme
    ctl, s = window.ctl, window.ctl.session
    ed = window.editor
    window.refresh()
    tr, pid = ed.entry.transition, ed.entry.transition.profile
    assert pid in ctl.user_profiles and tr.custom is None and ed.save.isHidden()
    ed._add("wait")  # an edit keeps the profile and shows the Save buttons
    assert tr.profile == pid and not ed.save.isHidden() and not ed.save_song.isHidden()
    ed.discard.click()  # back to the saved profile, the buttons go away
    assert tr.blocks == list(ctl.user_profiles[pid].blocks) and ed.list.count() == len(tr.blocks)
    assert ed.save.isHidden() and ed.save_song.isHidden() and ed.discard.isHidden()
    ed._add("wait")
    assert not ed.discard.isHidden()
    answers = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: answers.pop(0))
    monkeypatch.setattr(theme, "confirm", lambda *a, **k: answers.pop(0) == QMessageBox.Yes)
    answers.append(QMessageBox.No)  # another pill while dirty: asked, No = stay
    other = next(p for p in ctl.user_profiles if p != pid)
    ed._pick_profile(other)
    assert tr.profile == pid and tr.blocks[-1].type == "wait"
    ed._save_for_song()  # only this song: a custom pill, the profile untouched
    assert tr.profile == "custom" and tr.custom[-1].type == "wait" and "custom" in ed._chips
    assert "wait" not in [b.type for b in ctl.user_profiles[pid].blocks] and ed.save.isHidden()
    ed._pick_profile(other)  # clean: no question; the custom one stays
    assert tr.profile == other and tr.custom[-1].type == "wait"
    ed._pick_profile("custom")
    assert tr.blocks == tr.custom
    tr.blocks[0].seconds += 1  # a custom edit: one Save, for this song only
    ed._edited()
    assert not ed.save.isHidden() and ed.save_song.isHidden()
    ed._save()
    assert tr.custom[0].seconds == tr.blocks[0].seconds and not tr.dirty(ctl.user_profiles)
    ed._pick_profile(pid)
    ed._add("wait")
    ed._save()  # Save profile: every song on it follows
    assert ctl.user_profiles[pid].blocks[-1].type == "wait"
    ed.show_entry(ed.entry, ed._track, ed._next, 1, ctl.user_profiles, s.default_profile)
    ed._add("wait")
    ed.revert()  # leaving without saving drops the edit
    assert tr.blocks == list(ctl.user_profiles[pid].blocks)
    tr.custom_name = "Mia"
    s.default_profile = pid
    tr.profile, tr.blocks = "custom", [b.copy() for b in tr.custom]
    answers.append(QMessageBox.Yes)
    ed._fill_chips()
    rename, delete = object(), object()  # the menu's actions
    ed._custom_menu(delete, rename, delete)  # deleting the custom in use: the default profile takes over
    assert tr.custom is None and tr.profile == pid and "custom" not in ed._chips


def test_another_setlist_row_asks_before_dropping_unsaved_edits(window, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    from braindj.ui import theme
    table, ed = window.setlist.table, window.editor
    table.selectRow(0)
    window.refresh()
    tr = ed.entry.transition
    ed._add("wait")
    answers = [QMessageBox.No]
    monkeypatch.setattr(theme, "confirm", lambda *a, **k: answers.pop(0) == QMessageBox.Yes)
    table.selectRow(2)  # the edited transition (row 1's) would go out of sight
    QApplication.processEvents()
    assert window.setlist.selected_row() == 0 and tr.blocks[-1].type == "wait" and not answers
    answers.append(QMessageBox.Yes)
    table.selectRow(2)
    assert window.setlist.selected_row() == 2 and not tr.dirty(window.ctl.user_profiles) and not answers


def test_old_custom_transitions_keep_their_blocks_as_the_custom_one():
    from braindj.blocks import Block
    from braindj.model import Transition
    d = Transition(blocks=[Block("pause_outgoing", {})]).to_dict()
    del d["custom"], d["custom_name"]  # a file from before custom transitions were kept apart
    tr = Transition.from_dict(d)
    assert tr.profile == "custom" and tr.custom == tr.blocks and tr.custom is not tr.blocks
    tr.custom_name, tr.profile = "Mia", "quick_mix"
    back = Transition.from_dict(tr.to_dict())
    assert back.custom == tr.custom and back.custom_name == "Mia" and back.profile == "quick_mix"


def test_add_tracks_dialog_ticks_once_per_click_on_the_box_or_the_row(window):
    from PySide6.QtCore import QPoint
    from PySide6.QtTest import QTest
    from braindj.ui.search import AddTracksDialog
    dlg = AddTracksDialog(window, window.ctl.engine.library, set(), [])
    dlg.show()
    dlg.box.setText("anna")
    dlg._refresh()
    QApplication.processEvents()
    rect = dlg.list.visualItemRect(dlg.list.item(0))
    for x in (rect.left() + 12, rect.center().x()):  # the check box, then the text
        QTest.mouseClick(dlg.list.viewport(), Qt.LeftButton, pos=QPoint(x, rect.center().y()))
        QApplication.processEvents()
        assert len(dlg.paths()) == 1, x
        dlg.list.item(0).setCheckState(Qt.Unchecked)
        QApplication.processEvents()
    dlg.deleteLater()


def test_staying_on_unsaved_edits_goes_back_to_the_shown_row_even_with_none_selected(window, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    from braindj.ui import theme
    table, ed = window.setlist.table, window.editor
    table.clearSelection()
    table.setCurrentIndex(table.model().index(-1, 0))
    window.refresh()
    assert window.setlist.selected_row() is None and ed.entry is window.ctl.session.setlist[0]
    ed._add("wait")
    monkeypatch.setattr(theme, "confirm", lambda *a, **k: False)
    table.selectRow(2)
    QApplication.processEvents()
    assert window.setlist.selected_row() == 0 and ed.entry.transition.blocks[-1].type == "wait"


def test_a_new_profile_never_replaces_one_with_the_same_name(window, monkeypatch):
    from PySide6.QtWidgets import QInputDialog
    ed, saved = window.editor, []
    window.refresh()
    ed.profile_saved.disconnect()
    ed.profile_saved.connect(saved.append)
    ed._profiles = {**ed._profiles, "user_mio": None}
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("Mio", True))
    ed._save_profile()
    assert saved[0].id == "user_mio_2" and saved[0].label == "Mio"


def test_next_song_start_sits_on_the_right_of_the_transition_card(window):
    window.show()
    window.refresh()
    ed = window.editor
    for width in (1400, 420):  # side by side, then wrapped to its own row
        ed.setFixedWidth(width)
        QApplication.processEvents()
        box = ed.in_cue.parentWidget()
        cues = box.parentWidget()
        right = box.mapTo(cues, ed.in_cue.geometry().topRight()).x()
        assert abs(right - cues.width() + 1) <= 2, width


def test_loop_block_offers_every_size_and_off(window):
    from PySide6.QtWidgets import QComboBox
    window.refresh()
    ed = window.editor
    ed._add("loop")
    block = ed.entry.transition.blocks[-1]
    size = ed.list.itemWidget(ed.list.item(ed.list.count() - 1)).findChildren(QComboBox)[1]
    labels = [size.itemText(i) for i in range(size.count())]
    assert labels == ["1/32", "1/16", "1/8", "1/4", "1/2", "1", "2", "4", "8", "16", "disattiva"]
    for label, value in (("1/16", "1/16"), ("2", 2), ("disattiva", "exit")):
        size.setCurrentText(label)
        assert block.params == {"deck": "outgoing", "size": value}
        assert Block(**json.loads(json.dumps({"type": "loop", "params": block.params}))) == block  # as saved


def test_transition_buttons_sit_top_right_above_the_song_names(window):
    window.show()
    window.refresh()
    ed = window.editor
    clean = ed.minimumSizeHint().width()
    ed._add("wait")  # every button shown
    QApplication.processEvents()
    assert ed.minimumSizeHint().width() == clean  # the save buttons do not widen the card
    buttons = (ed.save, ed.save_song, ed.discard, ed.record, ed.preview)
    box = ed.preview.parentWidget()
    for width, one_row in ((1400, True), (420, False)):
        ed.setFixedWidth(width)
        QApplication.processEvents()
        assert ed.preview.geometry().right() == box.width() - 1, width
        assert all(box.rect().contains(b.geometry()) for b in buttons), width
        assert (len({b.geometry().center().y() for b in (ed.save, ed.save_song, ed.discard)}) == 1) == one_row
        assert box.geometry().bottom() < ed.title.y() < ed.total.y() and ed.title.width() == box.width()


def test_a_cue_removed_in_virtualdj_is_forgotten(window, monkeypatch):
    from dataclasses import replace
    from PySide6.QtWidgets import QMessageBox
    from braindj.engine import transition_start
    from braindj.library import Cue
    ctl, ed, shown = window.ctl, window.editor, []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: shown.append(a[2]))
    first, second, third = (e.path for e in ctl.session.setlist)
    lib = {p: replace(t, cues=(Cue(1, 5.0), Cue(3, 60.0), Cue(2, 90.0))) for p, t in ctl.engine.library.items()}

    def without(num, *paths):
        return {p: replace(t, cues=tuple(c for c in t.cues if c.num != num)) if p in paths else t for p, t in lib.items()}

    ctl._set_library(lib)
    tr = ctl.session.setlist[0].transition
    tr.start.cue_num, tr.start.offset_s, tr.incoming_cue.cue_num = 3, 4.0, 3
    ctl._set_library(dict(lib))
    assert (tr.start.cue_num, tr.incoming_cue.cue_num) == (3, 3) and not shown  # still there: kept
    ctl._set_library(without(3, first, second))
    assert (tr.start.cue_num, tr.start.offset_s, tr.incoming_cue.cue_num) == (None, 0.0, None)
    assert ed.start_cue.currentIndex() == 0 and ed.in_cue.currentIndex() == 0 and ed.offset.value() == 0
    assert not any("3" in ed.start_cue.itemText(i).split("(")[0] for i in range(ed.start_cue.count()))
    assert transition_start(ctl.engine.library[first], tr) == 90.0  # the last cue
    assert len(shown) == 1 and "cue di uscita 3" in shown[0] and "cue d'ingresso 3" in shown[0]
    ctl._set_library(lib)  # a new cue 3 later: the old choice does not come back
    assert tr.start.cue_num is None and tr.incoming_cue.cue_num is None and len(shown) == 1
    ctl.session.setlist[1].played = True  # row 2 is skipped: the choice is for row 3, which has the cue
    tr.incoming_cue.cue_num = 3
    ctl._set_library(without(3, second))
    assert tr.incoming_cue.cue_num == 3 and len(shown) == 1


def test_a_second_braindj_does_not_start(tmp_path, monkeypatch):
    from braindj import app
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    first = app.single_instance()
    assert first is not None and app.single_instance(wait_ms=0) is None
    first.unlock()  # closed (or restarting): the next one starts
    assert app.single_instance(wait_ms=0) is not None


def test_an_engine_error_is_logged_once_and_shown(window, monkeypatch, caplog):
    import logging
    ctl = window.ctl

    def broken(now):
        raise RuntimeError("bug")

    monkeypatch.setattr(ctl.engine, "tick", broken)
    with caplog.at_level(logging.ERROR, logger="braindj"):
        for _ in range(3):
            ctl._on_tick()
    assert ctl.engine.alarm and "braindj.log" in ctl.engine.alarm
    assert [r.message for r in caplog.records].count("Errore non gestito") == 1


def test_start_playlist_ends_a_recording(window):
    from braindj.recorder import Recorder
    ctl = window.ctl
    ctl.recorder = Recorder(1, 0.0)
    ctl.play_setlist()
    assert ctl.recorder is None and ctl.engine.auto and ctl.session.auto_mode


def test_a_backup_from_another_pc_follows_the_songs_and_reports_what_to_fix(window, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    from braindj import app
    from braindj.model import CueRef, Transition
    ctl, shown = window.ctl, []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: shown.append(a[2]))
    here = ctl.session.setlist[0].path
    ctl.session.setlist[0].path = "D:\\Old PC\\Music\\" + Path(here).name
    ctl.session.setlist[0].transition = Transition(start=CueRef(cue_num=7, start_at_s=90.0))
    ctl.session.setlist[1].path = "D:\\Old PC\\Music\\Nowhere.mp3"
    ctl._set_library(*app.scan_library([e.path for e in ctl.session.setlist], exists=lambda p: True))
    assert ctl.session.setlist[0].path == here
    assert "Nowhere" in shown[0] and "cue di uscita 7" in shown[0]
    assert ctl.session.setlist[0].transition.start.cue_num is None
    ctl._set_library(*app.scan_library([e.path for e in ctl.session.setlist], exists=lambda p: True))
    assert len(shown) == 1  # the same problems are not shown again


def test_editor_warns_when_no_block_starts_the_incoming_song(window):
    from braindj.blocks import Block
    from braindj.model import Transition
    ed = window.editor
    a, b = list(window.ctl.engine.library.values())[:2]
    fade = Block("crossfader", {"to": "incoming"}, timing="over", seconds=4.0)
    ed.show_entry(Entry(a.path, transition=Transition(blocks=[fade])), a, b, 1, {})
    assert not ed.sync_warn.isHidden() and "Avvia entrante" in ed.sync_warn.text()
    brake = Block("effect", {"deck": "incoming", "effect": "brakestart", "on": True})
    ed.show_entry(Entry(a.path, transition=Transition(blocks=[brake, fade])), a, b, 1, {})
    assert ed.sync_warn.isHidden()


def test_preview_asks_before_it_interrupts_a_song_on_air(window, monkeypatch):
    from braindj.ui import theme
    ctl, ed, asked = window.ctl, window.editor, []
    monkeypatch.setattr(theme, "confirm", lambda *a: asked.append(a) or False)
    ed.show_entry(ctl.session.setlist[0], *[ctl.engine.library[e.path] for e in ctl.session.setlist[:2]], 1, {})
    ed.preview.click()
    assert not asked and ctl.engine.preview  # nothing on air: no question
    ed.preview.click()
    ctl.engine.decks[1].playing = True
    ed.preview.click()
    assert asked and not ctl.engine.preview and not ed.preview.isChecked()
    asked.clear()
    form = window._settings_dialog().layout()
    switch = next(form.itemAt(r, QFormLayout.FieldRole).widget() for r in range(form.rowCount())
                  if (label := form.itemAt(r, QFormLayout.LabelRole)) and "conferma" in label.widget().text())
    assert switch.isChecked()  # on by default
    switch.setChecked(False)
    ed.preview.click()
    assert not asked and ctl.engine.preview  # turned off in the settings: no question
    assert Session.from_dict(ctl.session.to_dict()).preview_confirm is False


def test_stopping_a_preview_mid_transition_drops_its_pending_actions(window, monkeypatch):
    ctl, e, sent, cleared = window.ctl, window.ctl.engine, [], []
    ctl._tick.stop()  # ticked by hand
    monkeypatch.setattr(ctl, "_send", sent.append)
    ctl.bridge = SimpleNamespace(clear=lambda: cleared.append(True))
    ctl.set_preview(ctl.session.setlist[0])
    now = time.monotonic()
    e._last_fast = e._last_slow = ctl._last_msg = now
    e._begin_transition(now, [], [Block("crossfader", {"to": "incoming"}, "over", 60.0)], 1)
    assert e.state is State.TRANSITION and e._sched
    ctl.set_preview(None)
    monkeypatch.setattr(time, "monotonic", lambda: now + 1.0)
    e.tick(now + 120)
    ctl._on_tick()
    assert sent == [] and cleared and not e._sched
    assert not e.preview and not e.auto and e.index == 0
    window.refresh()
    assert not window.auto.isChecked() and not window.editor.preview.isChecked()


def test_stopping_a_preview_between_transitions_keeps_automatic(window):
    ctl = window.ctl
    ctl.set_preview(ctl.session.setlist[0])
    ctl.set_preview(None)
    assert ctl.engine.auto and not ctl.engine.preview


def test_manual_restarts_a_silent_slow_loop_but_not_while_recording(window, monkeypatch):
    ctl, sent = window.ctl, []
    monkeypatch.setattr(ctl, "_send", sent.append)
    now = time.monotonic()
    ctl._last_msg, ctl.engine._last_slow = now, now - 60  # positions arrive, lengths do not
    ctl.recorder = Recorder(1, now)
    ctl._on_tick()
    assert sent == []
    ctl.recorder = None
    ctl._on_tick()
    ctl._on_tick()
    assert sent == ["telemetry.slow"]
