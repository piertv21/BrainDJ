"""Smoke tests for the Qt UI (offscreen): the window builds, follows telemetry and edits the session."""
import os
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication

from braindj import config, storage
from braindj.app import Controller
from braindj.library import load_library
from braindj.model import Entry, Session
from braindj.ui.main_window import MainWindow

FIXTURE = Path(__file__).parent / "fixtures" / "database_sample.xml"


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
    assert window.editors[1].list.count() > 0  # default Classic Mix blocks for the selected pair


def test_follows_telemetry(window):
    e, lib = window.ctl.engine, window.ctl.engine.library
    t = lib[window.ctl.session.setlist[0].path]
    now = time.monotonic()
    for k in range(2):
        e.on_sample(now + k * 0.2, 1, "elapsed_ms", 20000 + k * 200)
        e.on_sample(now + k * 0.2, 2, "elapsed_ms", 0)
    e.on_sample(now, 1, "length", int(t.length))
    window.refresh()
    assert window.decks[1].title.text() == t.title
    assert window.decks[1].live.text() == "IN ONDA"


def test_reorder_by_drop_follows_the_playing_entry(window):
    from PySide6.QtCore import Qt
    ctl, view = window.ctl, window.setlist
    before = list(ctl.session.setlist)
    window.refresh()
    m = view.model
    data = m.mimeData([m.index(0, 0)])  # drag row 0 below row 2
    m.dropMimeData(data, Qt.MoveAction, 3, 0, m.index(-1, -1))
    m.removeRow(0)
    from PySide6.QtTest import QTest
    QTest.qWait(50)
    assert ctl.session.setlist == before[1:] + before[:1] and ctl.session.setlist[-1] is before[0]
    assert ctl.engine.index == 2  # entry 0 was current and moved to the end


def test_add_and_remove(window):
    ctl = window.ctl
    ctl.add_track(ctl.session.setlist[0].path, 0)
    assert len(ctl.session.setlist) == 4
    ctl.remove_rows([1])
    assert len(ctl.session.setlist) == 3


def test_manual_by_default_and_toggle(window):
    assert not window.ctl.engine.auto
    window.auto.setChecked(True)
    assert window.ctl.engine.auto and window.ctl.session.auto_mode


def test_play_button_starts_the_setlist_from_the_selected_row(window):
    window.setlist.table.selectRow(2)
    window.setlist.play_requested.emit(window.setlist.selected_row())
    e = window.ctl.engine
    assert e.auto and e.index == 2 and window.ctl.session.auto_mode
    window.refresh()
    assert window.auto.isChecked()


def test_deck_buttons_send_play_and_pause(window):
    sent = []
    window.ctl._send = sent.append
    window.decks[1].play_btn.click()
    window.decks[2].pause_btn.click()
    assert sent == ["d1.play", "d2.pause"]


def test_trash_button_removes_that_song(window):
    from PySide6.QtWidgets import QToolButton
    window.refresh()
    before = list(window.ctl.session.setlist)
    window.setlist.table.indexWidget(window.setlist.model.index(1, 7)).click()
    assert window.ctl.session.setlist == [before[0], before[2]]
    assert not hasattr(window, "log")
