"""Key-delay calibration: finds the fastest AutoHotkey delays this PC's VirtualDJ still reads correctly (no Qt).

VirtualDJ misses keys that are too short (with no delay at all, some crossfader steps and seeks were
lost). Each preset is checked twice through telemetry: crossfader steps and relative seeks on the paused decks.
"""
import time
from collections.abc import Callable

# (SetKeyDelay, PressDuration) in ms, fastest first. Typical: -1/10 = ~50 ms a command, 10/10 = ~65 ms.
PRESETS = ((-1, 10), (-1, 20), (10, 10), (20, 20))
PASSES = 2
TELEMETRY_WAIT_S = 1.8  # the crossfader is in the slow telemetry loop (1.5 s)
POSITION_WAIT_S = 0.6  # positions are in the fast loop (0.2 s)


def check(send: Callable[[str], None], wait: Callable[[], None], read: Callable[[str | int], float | None],
          sleep=time.sleep) -> bool:
    """One pass. `read("xf")` = crossfader %, `read(n)` = deck n position in s (None = unknown)."""
    for steps in (3, 7, 12):
        send("xf.left")
        for _ in range(steps):
            send("xf.up")
        wait()
        sleep(TELEMETRY_WAIT_S)
        xf = read("xf")
        if xf is None or abs(xf - 5 * steps) >= 1:
            return False
    for d in (1, 2):
        send(f"d{d}.goto_start")
        wait()
        sleep(POSITION_WAIT_S)
        start = read(d)
        for cmd in ("seek_fwd10", "seek_fwd10", "seek_fwd1"):
            send(f"d{d}.{cmd}")
        wait()
        sleep(POSITION_WAIT_S)
        pos = read(d)
        if start is None or pos is None or abs(pos - start - 21) > 0.5:
            return False
    return True


def calibrate(bridge, read, sleep=time.sleep, log=lambda msg: None) -> tuple[int, int] | None:
    """Tries the presets on `bridge` (an AhkBridge) and keeps the first that passes every check, or restores the old
    delays and returns None. Leaves the crossfader in the center and both decks at the start."""
    old = bridge.key_delays
    found = None
    try:
        for preset in PRESETS:
            bridge.key_delays = preset
            ok = all(check(bridge.send, bridge.wait_idle, read, sleep) for _ in range(PASSES))
            log(f"Taratura: ritardi {preset} {'ok' if ok else 'non affidabili'}")
            if ok:
                found = preset
                break
    finally:
        bridge.key_delays = found or old
        for cmd in ("xf.center", "d1.goto_start", "d2.goto_start"):
            bridge.send(cmd)
        bridge.wait_idle()
    return found
