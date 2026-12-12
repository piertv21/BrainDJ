"""Key-delay calibration against a fake VirtualDJ that drops keys when they are too fast."""
from braindj.vdj.calibrate import PRESETS, calibrate


class FakeBridge:
    def __init__(self, reliable):
        self.key_delays, self.reliable, self.sent = (10, 10), reliable, []
        self.xf, self.pos, self._n = 50.0, {1: 5.0, 2: 5.0}, 0

    def send(self, cmd):
        self.sent.append((self.key_delays, cmd))
        self._n += 1
        if self.key_delays not in self.reliable and self._n % 5 == 0:  # too fast: VirtualDJ misses a key now and then
            return
        if cmd.startswith("xf."):
            self.xf = {"xf.left": 0.0, "xf.center": 50.0}.get(cmd, self.xf + 5)
        elif cmd.endswith("goto_start"):
            self.pos[int(cmd[1])] = 0.0
        else:
            self.pos[int(cmd[1])] += 10 if cmd.endswith("10") else 1

    def wait_idle(self):
        pass

    def read(self, what):
        return self.xf if what == "xf" else self.pos[what]


def test_keeps_the_fastest_reliable_preset_and_restores_the_decks():
    b = FakeBridge(reliable={PRESETS[1], PRESETS[2]})
    assert calibrate(b, b.read, sleep=lambda s: None) == PRESETS[1]
    assert b.key_delays == PRESETS[1] and b.xf == 50 and b.pos == {1: 0.0, 2: 0.0}


def test_nothing_reliable_keeps_the_old_delays():
    b = FakeBridge(reliable=set())
    b.key_delays = (7, 7)
    assert calibrate(b, b.read, sleep=lambda s: None) is None
    assert b.key_delays == (7, 7)
