import logging

import pytest

from braindj import config
from braindj.vdj.bridge import AhkBridge

pytestmark = pytest.mark.skipif(not config.AHK_EXE.exists(), reason="AutoHotkey v2 not installed")


def test_reports_missing_window_and_keeps_working(caplog):
    bridge = AhkBridge(target="ahk_exe braindj-no-such-window.exe")
    with caplog.at_level(logging.ERROR, logger="braindj.vdj"):
        bridge.send("d1.play")
        bridge.send("d2.pitch_up")  # non-ASCII key (è) must survive the pipe
        bridge.wait_idle()
    bridge.close()
    errors = [r.getMessage() for r in caplog.records]
    assert len(errors) == 2
    assert all("err" in e for e in errors), errors


def test_clear_drops_the_commands_not_sent_yet(caplog):
    bridge = AhkBridge(target="ahk_exe braindj-no-such-window.exe")
    with caplog.at_level(logging.ERROR, logger="braindj.vdj"):
        bridge.load_track(1, "abc")  # the typed search waits SEARCH_SETTLE_S before the load
        for _ in range(20):
            bridge.send("d1.play")
        bridge.clear()
        bridge.wait_idle()
    bridge.close()
    assert len(caplog.records) < 5, [r.getMessage() for r in caplog.records]


def test_rejects_unknown_command():
    bridge = AhkBridge(target="ahk_exe braindj-no-such-window.exe")
    with pytest.raises(KeyError):
        bridge.send("d3.play")
    bridge.close()


def test_two_bridges_run_side_by_side_without_dialog(caplog):
    # A second instance of the same script must not raise AutoHotkey's "replace running script?" dialog,
    # which would block both bridges.
    import threading

    first = AhkBridge(target="ahk_exe braindj-no-such-window.exe")
    second = AhkBridge(target="ahk_exe braindj-no-such-window.exe")
    with caplog.at_level(logging.ERROR, logger="braindj.vdj"):
        for b in (first, second, first):
            b.send("d1.play")
            waiter = threading.Thread(target=b.wait_idle, daemon=True)
            waiter.start()
            waiter.join(5)
            assert not waiter.is_alive(), "bridge blocked (AutoHotkey dialog?)"
    first.close()
    second.close()
    assert [r.getMessage().endswith("Target window not found.") for r in caplog.records] == [True] * 3

def test_search_escapes_autohotkey_modifiers():
    from braindj.vdj.bridge import AhkBridge
    b, typed = AhkBridge.__new__(AhkBridge), []
    b._put = lambda name, keys, pause: typed.append(keys)
    b.send = lambda name: None
    b.load_track(1, "p!nk a+b s&m")
    assert typed[-1] == "p{!}nk a{+}b s&m"
