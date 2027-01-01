"""Recorder: hand-made mix traces (as telemetry.rec sends them) -> transition blocks."""
from types import SimpleNamespace

import pytest

from braindj.blocks import Block, duration
from braindj.library import Cue, Track
from braindj.recorder import Recorder, _Event, layout
from braindj.vdj.shortcuts import REC_FX

OUT = Track("C:\\out.mp3", "out", "a", 200.0, 120.0, None, (Cue(1, 2.0), Cue(2, 120.0)), None)
IN = Track("C:\\in.mp3", "in", "a", 200.0, 120.0, None, (Cue(1, 4.0), Cue(2, 150.0)), None)


class Mix:
    """Deck 1 plays the outgoing track from 100 s at t=0; deck 2 is parked on its cue 1 (4 s)."""

    def __init__(self, start=None):
        self.rec = Recorder(1, 0.0)
        self.decks = {1: SimpleNamespace(pos=100.0, t=0.0, playing=True, moved=True),
                      2: SimpleNamespace(pos=4.0, t=0.0, playing=False, moved=False)}
        self.in_from = None
        base = {(0, "xf"): 0.0}
        for n in (1, 2):
            base.update({(n, f): 0.5 for f in ("filter", "eq_mid", "stem_Vocal", "stem_Instru", "stem_Bass")})
            base.update({(n, "pitch"): 0.0, (n, "bpm"): 120.0, (n, "loop"): 0.0, (n, "key"): 0.0})
            base.update({(n, f"fx_{s}"): 0.0 for s, _ in REC_FX})
        base.update(start or {})
        for (n, f), v in base.items():
            self.rec.sample(0.0, n, f"rec_{f}", v)
        self.rec.tick(self.decks)

    def at(self, t, deck, field, value):
        self.rec.sample(t, deck, f"rec_{field}", value)

    def ramp(self, deck, field, t0, t1, a, b):
        """The knob moves from a to b between t0 and t1: readings every 0.2 s, the first one 0.2 s after it starts."""
        n = round((t1 - t0) / 0.2)
        for k in range(1, n + 1):
            self.at(t0 + 0.2 * k, deck, field, a + (b - a) * k / n)

    def run_to(self, t, play_in_at=None, stop_out_at=None):
        """Advance the decks to time t in 0.2 s telemetry samples."""
        d1, d2 = self.decks[1], self.decks[2]
        now = d1.t
        while now < t - 1e-9:
            now = round(now + 0.2, 3)
            if stop_out_at is not None and now >= stop_out_at:
                d1.playing = d1.moved = False
            else:
                d1.pos += 0.2
            d1.t = now
            if play_in_at is not None and now >= play_in_at + 0.4:  # the engine sees two moving samples
                d2.playing = d2.moved = True
            if play_in_at is not None and now > play_in_at:
                d2.pos = 4.0 + now - play_in_at
            d2.t = now
            self.rec.tick(self.decks)

    def result(self):
        return self.rec.result(OUT, IN)


def kinds(blocks):
    return [(b.type, b.timing, b.seconds, b.with_prev) for b in blocks]


def test_classic_hand_mix():
    m = Mix()
    m.ramp(0, "xf", 10.0, 14.0, 0.0, 1.0)
    m.ramp(1, "filter", 10.0, 14.0, 0.5, 0.75)
    m.at(12.0, 1, "fx_echo", 1.0)
    m.run_to(20.0, play_in_at=10.0, stop_out_at=16.0)
    tr, notes = m.result()
    assert notes == []
    b = tr.blocks
    assert [x.type for x in b] == ["crossfader", "filter", "play_incoming", "effect", "pause_outgoing"]
    assert b[0].params == {"to": "incoming"} and (b[0].timing, b[0].seconds, b[0].with_prev) == ("over", 4.0, False)
    assert b[1].params == {"deck": "outgoing", "pct": 75.0} and (b[1].timing, b[1].with_prev) == ("over", True)
    assert b[2].params == {"sync": True} and b[2].with_prev and b[2].seconds == pytest.approx(0.0, abs=0.2)
    assert b[3].params == {"deck": "outgoing", "effect": "echo", "on": True} and b[3].seconds == pytest.approx(2.0, abs=0.2)
    assert not b[4].with_prev and b[4].seconds == pytest.approx(2.0, abs=0.3)  # stopped 2 s after the fade ended
    assert duration(b) == pytest.approx(6.0, abs=0.3)
    # it began 10 s before the outgoing end cue (cue 2 at 120 s) and the incoming one left from its start cue
    assert (tr.start.cue_num, tr.start.offset_s) == (None, pytest.approx(-10.0, abs=0.3))
    assert tr.incoming_cue.cue_num is None and tr.incoming_cue.start_at_s == 4.0


def test_nothing_recorded():
    m = Mix()
    m.run_to(5.0)
    assert m.result()[0] is None


def test_quick_move_is_instant_and_wiggle_back_is_dropped():
    m = Mix()
    m.at(3.0, 0, "xf", 0.5)  # one jump to the centre
    m.at(6.0, 2, "filter", 0.6)
    m.at(6.2, 2, "filter", 0.5)  # touched and put back
    m.run_to(8.0)
    b = m.result()[0].blocks
    assert kinds(b) == [("crossfader", "after", 0.0, False)] and b[0].params == {"to": "center"}


def test_ramp_after_a_pause_gets_a_wait_block():
    m = Mix()
    m.at(1.0, 2, "eq_mid", 0.0)  # instant
    m.ramp(0, "xf", 4.0, 6.0, 0.0, 1.0)  # starts 3 s later
    m.run_to(8.0)
    assert kinds(m.result()[0].blocks) == [("melvox", "after", 0.0, False), ("wait", "after", 3.0, False),
                                           ("crossfader", "over", 2.0, False)]


def test_layout_instant_after_gap_and_inside_a_group():
    ev = [_Event(0.0, 4.0, Block("crossfader", {"to": "incoming"})),
          _Event(1.5, 0.0, Block("loop", {"deck": "outgoing", "size": 4})),
          _Event(3.0, 2.0, Block("filter", {"deck": "incoming", "pct": 50})),
          _Event(7.0, 0.0, Block("pause_outgoing"))]
    assert kinds(layout(ev)) == [("crossfader", "over", 4.0, False), ("loop", "after", 1.5, True),
                                 ("filter", "over", 5.0, True), ("pause_outgoing", "after", 2.0, False)]


def test_stems_become_presets():
    m = Mix()
    m.at(1.0, 2, "stem_Vocal", 0.0)  # vocal removed: instrumental
    m.at(3.0, 1, "stem_Bass", 0.0)  # bass removed: the filter cuts it
    m.at(5.0, 1, "stem_Vocal", 0.0)  # then vocal removed and bass back: the filter opens, instrumental
    m.at(5.0, 1, "stem_Bass", 0.5)
    m.run_to(7.0)
    b = m.result()[0].blocks
    assert [(x.type, x.params) for x in b] == [
        ("stems", {"deck": "incoming", "mode": "instrumental"}), ("filter", {"deck": "outgoing", "pct": 75.0}),
        ("filter", {"deck": "outgoing", "pct": 50}), ("stems", {"deck": "outgoing", "mode": "instrumental"})]


def test_sync_absorbs_its_pitch_move_and_plain_pitch_stays():
    m = Mix({(2, "bpm"): 118.0})
    m.at(2.0, 2, "pitch", 1.7)  # the sync button: pitch and tempo jump to the outgoing one
    m.at(2.0, 2, "bpm", 120.0)
    m.ramp(2, "pitch", 4.0, 5.0, 1.7, 3.0)  # then a hand nudge
    m.at(5.0, 2, "bpm", 121.6)
    m.run_to(7.0)
    b = m.result()[0].blocks
    assert [(x.type, x.params) for x in b] == [
        ("sync", {"deck": "incoming"}), ("wait", {}), ("pitch", {"deck": "incoming", "reset": False, "pct": 3.0})]


def test_start_state_away_from_neutral_is_set_first():
    m = Mix({(2, "filter"): 0.3, (2, "pitch"): 1.2, (1, "pitch"): 5.0})
    m.at(2.0, 0, "xf", 0.5)
    m.run_to(3.0)
    b = m.result()[0].blocks
    assert [(x.type, x.params, x.with_prev) for x in b] == [
        ("filter", {"deck": "incoming", "pct": 30.0}, False),
        ("pitch", {"deck": "incoming", "reset": False, "pct": 1.2}, False),  # only the incoming deck's pitch
        ("crossfader", {"to": "center"}, False)]
    assert [x.seconds for x in b] == [0.0, 0.0, 0.0]  # all at once, when the first move happened


def test_key_loop_and_effect_off():
    m = Mix({(1, "fx_echo_out"): 1.0})
    m.at(1.0, 2, "key", 2.0)
    m.at(2.0, 1, "loop", 8.0)
    m.at(3.0, 1, "loop", 0.0)
    m.at(4.0, 1, "fx_echo_out", 0.0)
    m.at(5.0, 1, "loop", 6.0)
    m.run_to(6.0)
    tr, notes = m.result()
    assert [(x.type, x.params) for x in tr.blocks] == [
        ("key", {"deck": "incoming", "action": "up"}), ("key", {"deck": "incoming", "action": "up"}),
        ("loop", {"deck": "outgoing", "size": 8}), ("loop", {"deck": "outgoing", "size": "exit"}),
        ("effect", {"deck": "outgoing", "effect": "echo_out", "on": False}), ("loop", {"deck": "outgoing", "size": 8})]
    assert len(notes) == 2  # the 6-beat loop, and the incoming track never started


def test_short_loops_are_recorded_without_a_false_pause():
    m = Mix()
    m.at(2.0, 1, "loop", 0.03125)
    m.at(4.0, 1, "loop", 0.25)
    m.run_to(2.0)
    d = m.decks[1]
    for k in range(10):  # the position wobbles inside the loop: now and then the deck looks stopped
        d.t, d.pos, d.playing = round(d.t + 0.2, 3), 102.0 + 0.004 * (k % 3), k % 4 == 3
        m.rec.tick(m.decks)
    d.playing = True
    m.run_to(8.0, stop_out_at=6.0)  # a real pause, still in the loop: the position does not change at all
    tr, _ = m.result()
    assert [(x.type, x.params) for x in tr.blocks] == [
        ("loop", {"deck": "outgoing", "size": "1/32"}), ("loop", {"deck": "outgoing", "size": "1/4"}), ("pause_outgoing", {})]


def test_start_far_from_a_cue_uses_the_nearest_with_an_offset():
    m = Mix()
    m.run_to(40.0)  # the outgoing deck is at 140 s: 20 s after cue 2
    m.at(40.0, 0, "xf", 1.0)
    m.run_to(41.0)
    tr = m.result()[0]
    assert (tr.start.cue_num, tr.start.offset_s) == (None, pytest.approx(20.0, abs=0.3))


def test_mel_vox_knob_and_stems_seen_twice_keep_the_cause():
    m = Mix()
    m.at(1.0, 1, "eq_mid", 0.0)  # the MEL/VOX knob to 0: VirtualDJ also mutes the three stem pads
    for f in ("stem_Vocal", "stem_Instru", "stem_Bass"):
        m.at(1.0, 1, f, 0.0)
    m.at(4.0, 2, "stem_Vocal", 0.0)  # the vocal pad alone: VirtualDJ also turns the knob to 30%
    m.at(4.0, 2, "eq_mid", 0.3)
    m.run_to(6.0)
    tr, notes = m.result()
    assert [(x.type, x.params) for x in tr.blocks] == [
        ("melvox", {"deck": "outgoing", "pct": 0.0}),  # the knob all left
        ("stems", {"deck": "incoming", "mode": "instrumental"})]


def test_bass_stem_off_and_back_is_the_filter():
    m = Mix()
    m.at(1.0, 2, "stem_Bass", 0.0)
    m.at(3.0, 2, "stem_Bass", 0.5)
    m.run_to(4.0)
    assert [(x.type, x.params) for x in m.result()[0].blocks] == [
        ("filter", {"deck": "incoming", "pct": 75.0}), ("filter", {"deck": "incoming", "pct": 50})]


def test_bass_stem_off_from_the_start_comes_back_through_the_filter():
    m = Mix({(2, "stem_Bass"): 0.0})
    m.at(2.0, 2, "stem_Bass", 0.5)
    m.run_to(3.0)
    assert [(x.type, x.params) for x in m.result()[0].blocks] == [
        ("filter", {"deck": "incoming", "pct": 75.0}), ("filter", {"deck": "incoming", "pct": 50})]

def test_sweep_up_and_back_is_two_moves():
    m = Mix()
    m.ramp(2, "filter", 1.0, 3.0, 0.5, 0.8)  # no pause at the top: it used to be one move ending where it began
    m.ramp(2, "filter", 3.0, 5.0, 0.8, 0.5)
    m.run_to(6.0)
    b = m.result()[0].blocks
    assert [(x.type, x.params["pct"], x.timing) for x in b] == [("filter", 80.0, "over"), ("filter", 50.0, "over")]
    assert duration(b) == pytest.approx(4.0, abs=0.3)


def test_fx_fade_pads_are_recorded():
    m = Mix()
    m.at(1.0, 1, "fx_hp8", 1.0)
    m.at(3.0, 1, "fx_hp8", 0.0)
    m.at(4.0, 2, "fx_loop_out", 1.0)
    m.run_to(5.0)
    assert [(x.type, x.params) for x in m.result()[0].blocks] == [
        ("effect", {"deck": "outgoing", "effect": "hp8", "on": True}),
        ("effect", {"deck": "outgoing", "effect": "hp8", "on": False}),
        ("effect", {"deck": "incoming", "effect": "loop_out", "on": True})]
