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


def test_rejects_unknown_command():
    bridge = AhkBridge(target="ahk_exe braindj-no-such-window.exe")
    with pytest.raises(KeyError):
        bridge.send("d3.play")
    bridge.close()
