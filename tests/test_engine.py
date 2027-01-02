"""Engine simulation: a fake VirtualDJ (virtual clock, positions, loads) drives the engine through tick()."""
import itertools
import math
from dataclasses import replace

import pytest

from braindj.blocks import Block, pitch_step
from braindj.engine import Engine, Load, State, seek_commands
from braindj.library import Cue, Track
from braindj.model import CueRef, Entry, Session, Transition
from braindj.profiles import STARTER
from braindj.vdj.shortcuts import LOOPS

TICK = 0.025


_LENGTHS = itertools.count()


def track(name, length=None, bpm=120.0, cues=((1, 2.0), (2, 30.0))):
    if length is None:  # about 40 s, a little different for each song: the engine tells songs apart by their length
        length = 40.0 + 0.1 * (next(_LENGTHS) % 10)
    return Track(f"C:\\{name}.mp3", name, "artist", length, bpm, None, tuple(Cue(n, p) for n, p in cues), None)


def entry(t, profile="quick_mix", **start):
    tr = Transition(CueRef("end_cue", **start), CueRef("start_cue"), profile, STARTER[profile].copy_blocks())
    return Entry(t.path, tr)


class Sim:
    """Minimal VirtualDJ: executes the command names the engine returns and reports telemetry back."""

    def __init__(self, tracks, entries, wrong_load=None, load_delay=1.5, key_lag=0.0, quantize=False, late=0.0,
                 stop_at_end=False):
        self.stop_at_end = stop_at_end  # VirtualDJ stops a deck at the end of its song
        self.tracks = {**{t.plain_search_text: t for t in tracks}, **{t.search_text: t for t in tracks}}
        self.results: dict[str, list] = {}  # typed search -> what VirtualDJ lists (default: the song alone)
        self._listed, self._row = [], 0
        self.library = {t.path: t for t in tracks}
        self.logs, self.sent, self.now, self.xf = [], [], 0.0, 50.0
        self.engine = Engine(Session(setlist=entries), self.library, log=self.logs.append)
        self.pos, self.playing, self.loaded = {1: 0.0, 2: 0.0}, {1: False, 2: False}, {1: None, 2: None}
        self.pending, self.wrong_load, self.load_delay = [], wrong_load, load_delay
        self.telemetry_on = True
        self.key_lag, self.keys, self._key_free = key_lag, [], 0.0  # AutoHotkey sends one key at a time
        self._fast = self._slow = 0.0
        self.quantize, self.sync_at, self.started_at = quantize, {}, {}  # play_sync: deck -> other deck's beat to start on
        self.late, self._samples = late, 0  # every other position sample arrives `late` s old (OS2L queue)
        self.mid, self._mid_sent = {1: 50.0, 2: 50.0}, {}  # MEL/VOX knob %, sent when it changes
        self.loop = {}  # deck -> (start, length) in seconds

    def apply(self, cmd):
        if self.key_lag and isinstance(cmd, str):
            self._key_free = max(self.now, self._key_free) + self.key_lag
            self.keys.append((self._key_free, cmd))
            return
        self._apply(cmd)

    def _apply(self, cmd):
        self.sent.append((round(self.now, 3), cmd))
        if isinstance(cmd, Load):
            assert not self.playing[cmd.deck], "load onto a playing deck"
            self._listed = self.results.get(cmd.search_text) or [self.wrong_load or self.tracks[cmd.search_text]]
            self._row = 0
            self.pending.append((self.now + self.load_delay, cmd.deck, self._listed[0]))
            return
        if cmd.endswith(".load_next"):
            assert not self.playing[int(cmd[1])], "load onto a playing deck"
            self._row = min(self._row + 1, len(self._listed) - 1)
            self.pending.append((self.now + 0.3, int(cmd[1]), self._listed[self._row]))
            return
        if cmd.startswith("telemetry."):
            self.telemetry_on = True
            return
        if cmd.startswith("xf."):
            self.xf = {"left": 0, "center": 50, "right": 100}.get(cmd[3:], self.xf)
            self.xf = min(100, max(0, self.xf + {"up": 5, "down": -5}.get(cmd[3:], 0)))
            return
        if cmd.startswith("sweep."):  # the sampler: on no deck
            return
        deck, verb = int(cmd[1]), cmd[3:]
        if verb.startswith("eq_mid_"):
            step = {"up": 5, "down": -5}.get(verb[7:])
            self.mid[deck] = min(100.0, max(0.0, self.mid[deck] + step)) if step else float(verb[7:])
        elif verb == "stems_vocal":  # VirtualDJ turns the MEL/VOX knob with the stems
            self.mid[deck] = 100.0
        elif verb == "reset":
            self.mid[deck] = 50.0
            self.loop.pop(deck, None)
        elif verb == "loop_exit":
            self.loop.pop(deck, None)
        elif verb.startswith("loop"):
            size = verb[4:]
            self.loop[deck] = self.pos[deck], LOOPS[int(size) if size.isdigit() else size] * 60 / self.loaded[deck].bpm
        if verb == "play_sync" and self.quantize:  # VirtualDJ starts on the other deck's next beat
            beat = 60 / self.loaded[3 - deck].bpm
            self.sync_at[deck] = math.ceil(self.pos[3 - deck] / beat - 1e-9) * beat
        elif verb in ("play", "play_sync"):
            self.playing[deck] = True
        elif verb == "pause":
            self.playing[deck] = False
        elif verb.startswith("seek_"):
            self.pos[deck] = max(0.0, self.pos[deck] + (1 if "fwd" in verb else -1) * int(verb.split("_")[1].strip("fwdback")))
        elif verb == "goto_start":
            self.pos[deck] = 0.0
        elif verb.startswith("goto_cue"):
            self.pos[deck] = dict(self.loaded[deck].cues and [(c.num, c.pos) for c in self.loaded[deck].cues])[int(verb[8:])]

    def step(self):
        self.now += TICK
        for n in (1, 2):
            if self.playing[n]:
                self.pos[n] += TICK
                if n in self.loop:
                    start, length = self.loop[n]
                    self.pos[n] = start + (self.pos[n] - start) % length
                if self.stop_at_end and self.loaded[n] and self.pos[n] >= self.loaded[n].length:
                    self.playing[n], self.pos[n] = False, self.loaded[n].length
        while self.keys and self.keys[0][0] <= self.now:
            self._apply(self.keys.pop(0)[1])
        for n, beat_pos in list(self.sync_at.items()):
            if self.pos[3 - n] >= beat_pos - 1e-9:
                del self.sync_at[n]
                self.playing[n], self.started_at[n] = True, self.pos[3 - n]
        for item in [p for p in self.pending if p[0] <= self.now]:
            self.pending.remove(item)
            _, deck, t = item
            self.loaded[deck], self.pos[deck] = t, 0.0
        e = self.engine
        if self.telemetry_on and self.now >= self._fast:
            self._fast += 0.2
            self._samples += 1
            lag = self.late if self._samples % 2 else 0.0
            for n in (1, 2):
                e.on_sample(self.now, n, "elapsed_ms", (self.pos[n] - (lag if self.playing[n] else 0)) * 1000)
                if self._mid_sent.get(n) != self.mid[n]:
                    self._mid_sent[n] = self.mid[n]
                    e.on_sample(self.now, n, "eq_mid", self.mid[n] / 100)
        if self.telemetry_on and self.now >= self._slow:
            self._slow += 1.5
            for n in (1, 2):
                t = self.loaded[n]
                e.on_sample(self.now, n, "length_ms", round(t.length * 1000) if t else 0)
                e.on_sample(self.now, n, "bpm", t.bpm if t else 120.0)
                e.on_sample(self.now, n, "base_bpm", t.bpm if t else 120.0)
            e.on_sample(self.now, 0, "crossfader", self.xf / 100)
        for cmd in e.tick(self.now):
            self.apply(cmd)

    def run(self, seconds=None, until=None, limit=300.0):
        end = self.now + (seconds if seconds is not None else limit)
        while self.now < end and not (until and until()):
            self.step()
        if until:
            assert until(), f"condition not reached; state={self.engine.state}, logs={self.logs[-5:]}"


def three_songs(**kw):
    a, b, c = track("alpha one"), track("bravo two"), track("charlie three")
    return Sim([a, b, c], [entry(a), entry(b), Entry(c.path)], **kw), (a, b, c)


def names(sim):
    return [c for _, c in sim.sent if isinstance(c, str)]


def test_auto_plays_the_whole_setlist():
    sim, _ = three_songs()
    sim.engine.set_auto(True)
    sim.run(until=lambda: sim.engine.index == 2 and sim.engine.state is State.PLAYING)
    cmds = names(sim)
    assert cmds[:8] == ["d1.reset", "d1.pitch_reset", "d1.goto_cue1", "xf.left", "d1.play",
                        "d2.reset", "d2.pitch_reset", "d2.goto_cue1"]
    assert "d2.play_sync" in cmds and "d1.pause" in cmds and "d2.pause" not in cmds[:cmds.index("d1.pause")]
    assert sim.engine.cur_deck == 1 and sim.xf == 0  # two swaps: back on deck 1, crossfader on its side
    loads = [c for _, c in sim.sent if isinstance(c, Load)]
    assert [(l.deck, l.search_text) for l in loads] == [(1, "alpha one artist"), (2, "bravo two artist"),
                                                         (2, "charlie three artist")][:1] + [
        (2, "bravo two artist"), (1, "charlie three artist")]


def test_transition_starts_at_the_end_cue():
    sim, _ = three_songs()
    sim.engine.set_auto(True)
    sim.run(until=lambda: sim.engine.state is State.TRANSITION)
    # first track starts at its cue 1 (2 s) and the end cue is at 30 s
    assert sim.pos[1] == pytest.approx(30.0, abs=0.3)


def test_ramp_is_spread_over_time():
    sim, _ = three_songs()
    e = sim.engine
    e.set_auto(True)
    sim.run(until=lambda: e.state is State.TRANSITION)
    t0 = sim.now + 0.25  # the transition starts half a beat (120 BPM) early for play_sync; the ramp keeps the chosen point
    sim.run(until=lambda: e.state is State.PLAYING and e.index == 1)
    ups = [t - t0 for t, c in sim.sent if c == "xf.up" and t >= t0 - 0.1]
    assert len(ups) == 20 and ups[0] < 0.2 and ups[-1] == pytest.approx(2.0, abs=0.1)


def test_manual_sends_nothing_even_mid_ramp():
    sim, _ = three_songs()
    e = sim.engine
    e.set_auto(True)
    sim.run(until=lambda: e.state is State.TRANSITION)
    sim.run(0.5)
    e.set_auto(False)
    n = len(sim.sent)
    sim.run(5)
    assert len(sim.sent) == n


def test_manual_from_the_start_sends_nothing():
    sim, _ = three_songs()
    sim.run(5)
    assert sim.sent == []


def test_seek_is_logged_and_countdown_follows():
    sim, _ = three_songs()
    e = sim.engine
    e.set_auto(True)
    sim.run(until=lambda: e.state is State.READY)
    before = e.countdown(sim.now)
    sim.pos[1] += 10
    sim.run(0.5)
    assert any("Seek rilevato su Deck A (+10.0s)" in m for m in sim.logs)
    assert e.countdown(sim.now) == pytest.approx(before - 10.5, abs=0.5)


def test_seek_past_the_start_fires_immediately():
    sim, _ = three_songs()
    e = sim.engine
    e.set_auto(True)
    sim.run(until=lambda: e.state is State.READY)
    sim.pos[1] = 31.0
    sim.run(until=lambda: e.state is State.TRANSITION, limit=1)


def test_setlist_edit_reloads_the_next_song_only_when_it_changed():
    sim, (a, b, c) = three_songs()
    e = sim.engine
    e.set_auto(True)
    sim.run(until=lambda: e.state is State.READY)
    loads = lambda: [cmd.search_text for _, cmd in sim.sent if isinstance(cmd, Load)]
    before = loads()
    e.session.setlist.append(Entry(track("delta four").path))  # a song added at the end
    e.on_setlist_changed()
    sim.run(1)
    assert loads() == before and e.state is State.READY
    e.session.setlist[1], e.session.setlist[2] = e.session.setlist[2], e.session.setlist[1]  # a new next song
    e.on_setlist_changed()
    sim.run(until=lambda: e.state is State.READY)
    assert loads() == before + [c.search_text]


def test_late_next_song_mixes_as_soon_as_it_is_ready():
    sim, _ = three_songs()
    e = sim.engine
    e.set_auto(True)
    sim.run(until=lambda: e.state is State.PRELOADING)
    sim.pending[:] = [(sim.now + 3, 2, sim.pending[0][2])]  # a slow load
    sim.pos[1] = 29.0  # one second before the mix point
    sim.run(until=lambda: e.state is State.TRANSITION, limit=5)
    assert sim.pos[1] > 31 and sum("Mix non avviato" in m for m in sim.logs) == 1


def test_a_song_that_cannot_be_loaded_is_skipped():
    sim, (a, b, c) = three_songs()
    e = sim.engine
    sim.results[b.search_text] = [track("other", length=99.0)]  # VirtualDJ never finds bravo two
    e.set_auto(True)
    sim.run(until=lambda: e.alarm is not None)
    loads_of = lambda t: sum(isinstance(cmd, Load) and cmd.search_text in (t.search_text, t.plain_search_text)
                             for _, cmd in sim.sent)
    assert loads_of(b) == 2 and "successivo" in e.alarm  # one retry, then bravo two is skipped
    sim.run(until=lambda: e.index == 2 and e.state is State.PLAYING, limit=60)  # alpha one mixes into charlie three
    assert loads_of(b) == 2 and loads_of(c) == 1
    e.start(0)  # "Avvia playlist" tries every song again
    assert e.following(0) == 1


def test_returning_to_auto_finds_the_current_track():
    a, b, c = track("alpha one"), track("bravo two", length=50.0), track("charlie three", length=60.0)
    sim = Sim([a, b, c], [entry(a), entry(b), Entry(c.path)])
    e = sim.engine
    # by hand: track b plays on deck 2, crossfader on the right
    sim.loaded[2], sim.xf, sim.playing[2], sim.pos[2] = b, 100.0, True, 10.0
    e.session.index = 0
    e.set_auto(True)
    sim.run(until=lambda: e.state is not State.IDLE)
    assert (e.index, e.cur_deck) == (1, 2)
    assert any("Ripresa" in m and "«bravo two»" in m for m in sim.logs)


def test_syncs_distant_bpm_anyway_with_a_warning():
    a, b = track("alpha one", bpm=130.0), track("bravo two", bpm=90.0)
    sim = Sim([a, b], [entry(a), Entry(b.path)])
    sim.engine.set_auto(True)
    sim.run(until=lambda: sim.engine.index == 1)
    assert "d2.play_sync" in names(sim)
    assert any("sync comunque" in m for m in sim.logs)


def test_silent_telemetry_is_restarted():
    sim, _ = three_songs()
    sim.telemetry_on = False
    sim.engine.set_auto(True)
    sim.run(3)
    assert names(sim)[:2] == ["telemetry.fast", "telemetry.slow"]
    sim.run(2)  # VirtualDJ answered the restart: telemetry flows, the deck loads
    assert any(isinstance(c, Load) for _, c in sim.sent)
    sim.telemetry_on = False  # a second outage is logged too, its retries are not
    sim.run(20)
    assert sum("Telemetria assente" in m for m in sim.logs) == 2


def test_song_end_choice_starts_before_the_end_even_with_an_end_cue():
    a, b = track("alpha one", length=40.0), track("bravo two")  # end cue at 30 s of 40
    e = Engine(Session(setlist=[entry(a, start_at_s=30.0), Entry(b.path)]), {a.path: a, b.path: b})
    e.session.setlist[0].transition.start.cue_num = 0
    assert e._start_at(0) == pytest.approx(38.0)  # length 40 minus the 2 s quick mix, not the saved 30 s


def test_missing_end_cue_starts_before_the_end():
    a, b = track("alpha one", length=40.0, cues=()), track("bravo two")
    e = Engine(Session(setlist=[entry(a), Entry(b.path)]), {a.path: a, b.path: b})
    assert e._start_at(0) == pytest.approx(38.0)  # length 40 minus the 2 s quick mix


def test_every_profile_runs_to_the_end():
    for pid in STARTER:
        a, b, c = track("alpha one"), track("bravo two"), track("charlie three")
        sim = Sim([a, b, c], [entry(a, pid), entry(b, pid), Entry(c.path)])
        sim.engine.set_auto(True)
        sim.run(until=lambda: sim.engine.index == 2 and sim.engine.state is State.PLAYING)


def custom_entry(t, blocks):
    return Entry(t.path, Transition(CueRef("end_cue"), CueRef("start_cue"), "custom", blocks))


def test_outgoing_song_keeps_playing_when_still_audible():
    from braindj.blocks import Block
    a, b, c = track("alpha one"), track("bravo two"), track("charlie three")
    blocks = [Block("crossfader", {"to": "outgoing"}), Block("play_incoming", {"sync": True}),
              Block("crossfader", {"to": "center"}, "over", 1)]  # ends with both songs audible
    sim = Sim([a, b, c], [custom_entry(a, blocks), entry(b), Entry(c.path)])
    sim.engine.set_auto(True)
    sim.run(until=lambda: sim.engine.index == 1 and sim.engine.state is State.PLAYING)
    sim.run(5)
    assert sim.playing[1] and "d1.pause" not in names(sim)  # not stopped by the transition
    assert not any(isinstance(c, Load) and c.deck == 1 and t > 20 for t, c in sim.sent)  # and nothing loads onto it


def test_silenced_outgoing_song_is_paused_before_the_next_load():
    sim, _ = three_songs()  # quick mix ends with the crossfader fully on the incoming side
    sim.engine.set_auto(True)
    sim.run(until=lambda: sim.engine.index == 1 and sim.engine.state is State.PLAYING)
    sim.run(3)
    cmds = names(sim)
    assert "d1.pause" in cmds and any("fuori dal mix" in m for m in sim.logs)
    assert cmds.index("d1.pause") < max(i for i, c in enumerate(cmds) if c == "d1.reset")


def test_pause_outgoing_block_stops_it_and_frees_the_deck():
    from braindj.blocks import Block
    a, b, c = track("alpha one"), track("bravo two"), track("charlie three")
    blocks = [Block("crossfader", {"to": "outgoing"}), Block("play_incoming", {"sync": True}),
              Block("crossfader", {"to": "incoming"}, "over", 1), Block("pause_outgoing", {}, "after", 1)]
    sim = Sim([a, b, c], [custom_entry(a, blocks), entry(b), Entry(c.path)])
    sim.engine.set_auto(True)
    sim.run(until=lambda: sim.engine.index == 1 and sim.engine.state is State.READY)
    assert not any("fuori dal mix" in m for m in sim.logs)  # the block did it, not the engine's fallback


def test_start_plays_from_the_given_entry():
    sim, (a, b, c) = three_songs()
    sim.engine.start(1)
    sim.run(until=lambda: sim.engine.state is State.PLAYING)
    assert sim.engine.auto and sim.engine.index == 1 and sim.loaded[1] is b


def test_start_pauses_what_plays_and_begins_with_the_first_song():
    a, b, c = track("alpha one"), track("bravo two"), track("charlie three", length=50.0)  # lengths tell them apart
    sim = Sim([a, b, c], [entry(a), entry(b), Entry(c.path)])
    sim.loaded[2], sim.pos[2], sim.playing[2] = c, 10.0, True  # somebody is playing the third song on deck B
    sim.engine.set_auto(True)
    sim.run(until=lambda: sim.engine.state is State.PLAYING)
    assert sim.engine.index == 2
    sim.engine.start(0)
    sim.run(until=lambda: sim.engine.state is State.PLAYING and sim.loaded[1] is a and sim.playing[1])
    assert sim.engine.index == 0 and not sim.playing[2] and "d2.pause" in names(sim)


def test_parallel_blocks_run_at_the_same_time():
    from braindj.blocks import Block
    a, b = track("alpha one"), track("bravo two")
    blocks = [Block("play_incoming", {"sync": False}), Block("crossfader", {"to": "incoming"}, "over", 2),
              Block("filter", {"deck": "outgoing", "pct": 0}, "over", 2, with_prev=True)]
    sim = Sim([a, b], [Entry(a.path, Transition(CueRef("end_cue"), CueRef("start_cue"), "custom", blocks)), Entry(b.path)])
    e = sim.engine
    e.set_auto(True)
    sim.run(until=lambda: e.state is State.TRANSITION)
    t0 = sim.now
    sim.run(until=lambda: e.state is State.PLAYING and e.index == 1)
    xf = [t - t0 for t, c in sim.sent if c == "xf.up"]
    filt = [t - t0 for t, c in sim.sent if c == "d1.filter_down"]
    assert len(xf) == 20 and len(filt) == 10
    assert filt[0] < 0.3 and filt[-1] == pytest.approx(2.0, abs=0.1) and xf[-1] == pytest.approx(2.0, abs=0.1)
    assert sim.now - t0 == pytest.approx(2.0, abs=0.1)


def test_sweeps_that_start_together_keep_their_own_key_pairs():
    a, b = track("alpha one"), track("bravo two")
    blocks = [Block("play_incoming", {"sync": False}), Block("crossfader", {"to": "incoming"}, "over", 2),
              Block("sweep", {"fx": 7, "on": True}, seconds=1, with_prev=True),
              Block("sweep", {"fx": 64, "on": True}, seconds=1, with_prev=True), Block("sweep", {"fx": 64, "on": False})]
    sim = Sim([a, b], [Entry(a.path, Transition(CueRef("end_cue"), CueRef("start_cue"), "custom", blocks)), Entry(b.path)])
    sim.engine.set_auto(True)
    sim.run(until=lambda: sim.engine.state is State.TRANSITION)
    t0 = sim.now
    sim.run(until=lambda: sim.engine.state is State.PLAYING and sim.engine.index == 1)
    sweeps = [(t - t0, c) for t, c in sim.sent if isinstance(c, str) and c.startswith("sweep.")]
    assert [c for _, c in sweeps] == ["sweep.group0", "sweep.play6", "sweep.group7", "sweep.play7", "sweep.stop"]
    assert [t for t, _ in sweeps] == pytest.approx([1, 1, 1, 1, 2], abs=0.1)


def _on_deck(e, n, length, bpm, base=None):
    e.decks[n].length, e.decks[n].length_t, e.decks[n].bpm = length, 0.0, bpm
    e.decks[n].base_bpm = base or bpm


def test_songs_a_tenth_of_a_second_apart_are_told_apart():
    worth, limbo = track("worth it", length=224.566, bpm=100.0), track("limbo", length=224.697, bpm=125.01)
    e = Engine(Session(setlist=[Entry(limbo.path), Entry(worth.path)]), {t.path: t for t in (worth, limbo)})
    _on_deck(e, 1, 224.566, 100.0)
    assert e.identify(1) == (1, worth)
    _on_deck(e, 1, 224.697, 125.01)
    assert e.identify(1) == (0, limbo)


def test_songs_of_the_same_length_are_told_apart_by_tempo():
    a, b = track("fireball", length=146.7501, bpm=126.01), track("noventa", length=146.7501, bpm=100.0)
    e = Engine(Session(setlist=[Entry(a.path), Entry(b.path)]), {t.path: t for t in (a, b)})
    _on_deck(e, 1, 146.750, 104.0, base=100.0)  # pitched up 4%
    assert e.identify(1) == (1, b)


def test_pitch_does_not_turn_a_song_into_another_of_the_same_length():
    calma, ladies = track("con calma", length=193.2, bpm=94.0), track("single ladies", length=193.21, bpm=97.0)
    e = Engine(Session(setlist=[Entry(calma.path), Entry(ladies.path)]), {t.path: t for t in (calma, ladies)})
    _on_deck(e, 1, 193.2, 98.7, base=94.0)  # pitched up 5%: it now plays faster than the other song
    assert e.identify(1) == (0, calma)
    assert e._ratio(1) == pytest.approx(1.05)


def test_a_variable_beat_grid_does_not_turn_a_song_into_another():
    live = replace(track("live", length=222.54, bpm=123.0), tempos=(120.97, 123.08))
    other, copy = track("other", length=222.54, bpm=120.5), replace(live, path="C:\\old\\live.mp3", bpm=None, tempos=(), cues=())
    e = Engine(Session(setlist=[Entry(other.path), Entry(live.path)]), {t.path: t for t in (copy, other, live)})
    for bpm in (123.0, 120.97):  # VirtualDJ reports the tempo of the grid under the playhead
        _on_deck(e, 1, 222.54, bpm)
        assert e.identify(1) == (1, live)
        e.session.setlist, kept = [], e.session.setlist
        assert e.identify(1) == (None, live)  # not the copy VirtualDJ never analysed: it has no cues
        e.session.setlist = kept
        assert copy in e._matches(1)  # but still accepted: a setlist song may not be analysed yet


def test_the_speed_comes_from_the_deck_even_if_it_holds_another_song():
    a, b = track("alpha one", bpm=120.0), track("bravo two", bpm=90.0)
    e = Engine(Session(setlist=[Entry(a.path), Entry(b.path)]), {t.path: t for t in (a, b)})
    _on_deck(e, 1, b.length, 94.5, base=90.0)  # the setlist expects alpha on deck 1, bravo plays +5%
    assert e._ratio(1) == pytest.approx(1.05)


def test_a_song_outside_the_setlist_is_not_taken_for_one_in_it():
    worth, limbo = track("worth it", length=224.566, bpm=100.0), track("limbo", length=224.697, bpm=125.01)
    e = Engine(Session(setlist=[Entry(limbo.path)]), {t.path: t for t in (worth, limbo)})
    _on_deck(e, 1, 224.566, 100.0)
    assert e.identify(1) == (None, worth)
    _on_deck(e, 1, 180.0, 100.0)  # not in the library either (streaming)
    assert e.identify(1) == (None, None)


def test_a_song_put_on_by_hand_plays_to_its_end_then_the_setlist_resumes():
    a, b, c, x = track("alpha one"), track("bravo two", length=50.0), track("charlie three", length=60.0), \
        track("xray hand", length=45.0, cues=())
    sim = Sim([a, b, c, x], [entry(a), entry(b), Entry(c.path)])
    e = sim.engine
    sim.loaded[1], sim.xf, sim.playing[1], sim.pos[1] = x, 0.0, True, 5.0  # by hand, after song 1 (index 0)
    e.set_auto(True)
    sim.run(until=lambda: e.state is not State.IDLE)
    assert e.foreign == x and e.index == 0
    assert any("fuori scaletta" in m and "brano n. 2" in m for m in sim.logs)
    sim.run(until=lambda: e.state is State.TRANSITION)
    assert sim.loaded[2] == b and sim.pos[1] > 30  # the hand-played song mixed out near its end, into entry 2
    sim.run(until=lambda: e.state is State.PLAYING)
    assert (e.index, e.cur_deck, e.foreign) == (1, 2, None)


def test_seek_commands_anchor_on_the_nearest_cue():
    t = track("x", length=200.0, cues=((3, 10.0), (1, 150.0)))
    assert seek_commands(1, t, 143.0) == ["d1.goto_cue1"] + ["d1.seek_back1"] * 7
    assert seek_commands(2, t, 34.4) == ["d2.goto_cue3"] + ["d2.seek_fwd10"] * 2 + ["d2.seek_fwd1"] * 4
    assert seek_commands(1, t, 2.0) == ["d1.goto_start", "d1.seek_fwd1", "d1.seek_fwd1"]


def test_incoming_can_start_at_the_song_start():
    sim, (a, b, c) = three_songs()
    sim.engine.session.setlist[0].transition.incoming_cue.cue_num = 0
    sim.engine.set_auto(True)
    sim.run(until=lambda: sim.engine.state is State.READY)
    assert "d2.goto_start" in names(sim) and "d2.goto_cue1" not in names(sim)


def loop_mix(*blocks):
    """a mixes into b with these blocks, then b into c."""
    a, b, c = (track(n, length=k, bpm=128.0) for n, k in (("alpha one", 40.0), ("bravo two", 40.3), ("charlie three", 40.6)))
    first = Entry(a.path, Transition(CueRef("end_cue"), CueRef("start_cue"), "custom", list(blocks)))
    sim = Sim([a, b, c], [first, entry(b), Entry(c.path)])
    sim.engine.set_auto(True)
    return sim


def test_a_loop_left_on_ends_with_the_transition():
    # 1/32 of a beat on the outgoing deck looks like a stopped one: Sim fails if the next song is loaded onto it
    sim = loop_mix(Block("loop", {"deck": "outgoing", "size": "1/32"}), Block("play_incoming", {"sync": False}, seconds=2.0),
                   Block("loop", {"deck": "incoming", "size": 2}), Block("crossfader", {"to": "incoming"}, "over", 2.0))
    sim.run(until=lambda: sim.engine.state is State.TRANSITION and 2 in sim.loop)
    assert 1 in sim.loop and not {"d1.loop_exit", "d2.loop_exit"} & set(names(sim))  # both hold during the mix
    sim.run(until=lambda: sim.engine.index == 2 and sim.engine.state is State.PLAYING)  # b is free to reach its own mix
    assert names(sim).count("d1.loop_exit") == names(sim).count("d2.loop_exit") == 1 and not sim.loop


def test_a_loop_block_turns_off_the_loop_by_itself():
    sim = loop_mix(Block("loop", {"deck": "outgoing", "size": "1/4"}), Block("loop", {"deck": "outgoing", "size": "exit"}, seconds=2.0),
                   Block("play_incoming", {"sync": False}), Block("crossfader", {"to": "incoming"}, "over", 2.0))
    sim.run(until=lambda: sim.engine.index == 1 and sim.engine.state is State.PLAYING)
    assert [c for c in names(sim) if ".loop" in c] == ["d1.loop1/4", "d1.loop_exit"]  # nothing left to turn off
    t = {c: at for at, c in sim.sent if isinstance(c, str) and ".loop" in c}
    assert t["d1.loop_exit"] - t["d1.loop1/4"] == pytest.approx(2.0, abs=0.06)


def test_preview_loops_the_transition():
    sim, _ = three_songs()
    e = sim.engine
    e.session.preview_preroll_s = 8.0
    e.set_auto(True)
    e.set_preview(0)
    sim.run(until=lambda: e.state is State.TRANSITION)
    assert sim.pos[1] == pytest.approx(30.0, abs=0.3)  # end cue at 30 s
    for _ in range(2):
        sim.run(until=lambda: e.state is State.READY)  # transition, 3 s on the incoming track, then rewind
        assert e.index == 0 and e.cur_deck == 1
        assert not sim.playing[2] and sim.pos[2] == 2.0  # incoming back on its start cue, paused
        assert sim.playing[1] and sim.pos[1] == pytest.approx(22.0, abs=0.1) and sim.xf == 0
        sim.run(until=lambda: e.state is State.TRANSITION)
        assert sim.pos[1] == pytest.approx(30.0, abs=0.3)
    e.set_preview(None)
    sim.run(until=lambda: e.index == 1 and e.state is not State.TRANSITION)


def test_preview_waits_for_slow_seek_keys():
    """Seek keys arrive one by one: the transition must wait until the deck has landed before it."""
    a, b, c = track("alpha one", length=200.0, cues=((1, 2.0), (2, 150.0))), track("bravo two"), track("charlie three")
    sim = Sim([a, b, c], [entry(a), entry(b), Entry(c.path)], key_lag=0.25)
    e = sim.engine
    e.session.preview_preroll_s = 12.0  # Impostazioni
    e.set_auto(True)
    e.set_preview(0)
    sim.run(until=lambda: e.state is State.TRANSITION)
    sim.run(until=lambda: e.state is State.READY)
    sim.run(until=lambda: e.state is State.TRANSITION)
    assert sim.pos[1] == pytest.approx(150.0, abs=0.5)
    assert sim.now - max(t for t, c in sim.sent if c == "d1.play") > 10  # it played the run-up first


def test_preview_of_another_entry_restarts_from_it():
    sim, _ = three_songs()
    e = sim.engine
    e.set_auto(True)
    sim.run(until=lambda: e.state is State.READY)
    e.set_preview(1)
    sim.run(until=lambda: e.state is State.TRANSITION)
    assert e.index == 1 and sim.pos[e.cur_deck] == pytest.approx(30.0, abs=0.3)


def test_preview_alarm_when_seek_keys_do_nothing():
    sim, _ = three_songs()
    e = sim.engine
    apply = sim._apply
    sim._apply = lambda cmd: None if isinstance(cmd, str) and "seek_" in cmd else apply(cmd)  # shortcuts missing
    e.set_auto(True)
    e.set_preview(0)
    sim.run(until=lambda: e.alarm is not None)
    assert e.alarm.startswith("Preview: il cursore non è arrivato")


def test_sync_kept_for_a_ten_percent_gap():
    a, b, c = track("alpha one", bpm=108.0), track("bravo two", bpm=98.0), track("charlie three")
    sim = Sim([a, b, c], [entry(a, "classic_mix"), entry(b), Entry(c.path)])
    sim.engine.set_auto(True)
    sim.run(until=lambda: sim.engine.index == 1)
    cmds = names(sim)
    assert cmds.index("d2.sync") == cmds.index("d2.play_sync") - 1
    assert not any("sync comunque" in l for l in sim.logs)


def test_filter_left_on_the_incoming_track_is_reset_at_the_end():
    from braindj.blocks import Block
    a, b, c = track("alpha one"), track("bravo two"), track("charlie three")
    tr = Transition(CueRef("end_cue"), CueRef("start_cue"), "custom", [
        Block("crossfader", {"to": "outgoing"}), Block("filter", {"deck": "incoming", "pct": 75.0}),
        Block("play_incoming", {"sync": True}), Block("crossfader", {"to": "incoming"}, "over", 2)])
    sim = Sim([a, b, c], [Entry(a.path, tr), entry(b), Entry(c.path)])
    sim.engine.set_auto(True)
    sim.run(until=lambda: sim.engine.index == 1)
    cmds = names(sim)
    assert cmds[-1] == "d2.filter_50" and cmds.count("d1.filter_50") == 0


def test_mel_vox_ramp_starts_where_a_stem_block_turned_the_knob():
    from braindj.blocks import Block
    a, b, c = track("alpha one"), track("bravo two"), track("charlie three")
    tr = Transition(CueRef("end_cue"), CueRef("start_cue"), "custom", [
        Block("play_incoming", {"sync": True}), Block("stems", {"deck": "incoming", "mode": "vocal_only"}),
        Block("crossfader", {"to": "center"}, seconds=2), Block("melvox", {"deck": "incoming", "pct": 50}, "over", 1.5)])
    sim = Sim([a, b, c], [Entry(a.path, tr), entry(b), Entry(c.path)])
    sim.engine.set_auto(True)
    sim.run(until=lambda: sim.engine.index == 1)
    steps = [(t, c) for t, c in sim.sent if isinstance(c, str) and c.startswith("d2.eq_mid")]
    # solo voce left the knob at +50: back to normal in 10 steps spread over 1.5 s, no jump
    assert [c for _, c in steps] == ["d2.eq_mid_down"] * 10
    assert steps[-1][0] - steps[0][0] == pytest.approx(1.35, abs=0.1)
    assert sim.mid[2] == 50


def test_mel_vox_left_by_the_user_is_kept():
    from braindj.blocks import Block
    a, b, c = track("alpha one"), track("bravo two"), track("charlie three")
    tr = Transition(CueRef("end_cue"), CueRef("start_cue"), "custom", [
        Block("play_incoming", {"sync": True}), Block("melvox", {"deck": "outgoing", "pct": 0}, "over", 1),
        Block("crossfader", {"to": "incoming"})])
    sim = Sim([a, b, c], [Entry(a.path, tr), entry(b), Entry(c.path)])
    sim.mid[2] = 70.0  # turned by hand on the incoming deck before the mix
    sim.engine.set_auto(True)
    sim.run(until=lambda: sim.engine.index == 1)
    assert names(sim).count("d1.eq_mid_down") == 10 and "d2.eq_mid_50" not in names(sim)


def test_start_from_here_begins_at_the_song_start():
    sim, _ = three_songs()
    sim.engine.start(1, from_song_start=True)
    sim.run(until=lambda: sim.engine.state is State.READY)
    cmds = names(sim)
    assert cmds[:5] == ["d1.reset", "d1.pitch_reset", "d1.goto_start", "xf.left", "d1.play"]
    assert "d2.goto_cue1" in cmds  # the next song still starts from its own start cue


def test_a_load_nudging_the_position_once_is_not_play():
    # VirtualDJ moves a freshly loaded, stopped deck from 0.0 to 0.1 s once: that must not cancel the load.
    e = Engine(Session(), {})
    for k, pos in enumerate((0.0, 0.0, 0.1, 0.1, 0.1)):
        e.on_sample(k * 0.2, 1, "elapsed_ms", pos * 1000)
        assert not e.decks[1].playing
    for k, pos in enumerate((0.3, 0.5, 0.7)):
        e.on_sample(1.0 + k * 0.2, 1, "elapsed_ms", pos * 1000)
    assert e.decks[1].playing


def test_returning_to_auto_mid_mix_closes_the_transition():
    # Manual was switched on in the middle of a mix: both songs play, the crossfader is halfway.
    a, b, c = track("alpha one"), track("bravo two", length=50.0), track("charlie three", length=60.0)
    sim = Sim([a, b, c], [entry(a), entry(b), Entry(c.path)])
    e = sim.engine
    sim.loaded[1], sim.pos[1], sim.playing[1] = a, 32.0, True
    sim.loaded[2], sim.pos[2], sim.playing[2] = b, 4.0, True
    sim.xf = 30.0
    e.set_auto(True)
    sim.run(until=lambda: e.state is State.TRANSITION)
    sim.run(until=lambda: e.state is not State.TRANSITION)
    assert (e.index, e.cur_deck, sim.xf) == (1, 2, 100.0)
    assert "d2.reset" in names(sim) and sim.playing[2]
    assert any("metà mix" in m for m in sim.logs)


def test_play_sync_reaches_virtualdj_before_the_chosen_beat():
    # play_sync waits for the next beat: sent late, the incoming song started one beat late (0.7 s on a 90 BPM song)
    sim, _ = three_songs(key_lag=0.1, quantize=True)
    sim.engine.set_auto(True)
    sim.run(until=lambda: 2 in sim.started_at)
    assert sim.started_at[2] == pytest.approx(30.0, abs=0.03)  # the end cue, on a beat of the 120 BPM grid


def test_late_telemetry_samples_do_not_delay_the_mix():
    sim, _ = three_songs(late=0.3)
    sim.engine.set_auto(True)
    sim.run(until=lambda: "d2.play_sync" in names(sim))
    sent = next(t for t, c in sim.sent if c == "d2.play_sync")
    pos = sim.pos[1] - (sim.now - sent)  # outgoing position when play_sync went out
    assert pos == pytest.approx(30.0 - 0.25 - 0.05, abs=0.05)  # half a beat + latency lead before the end cue


def test_block_activity_follows_the_running_transition():
    sim, _ = three_songs()
    e = sim.engine
    e.set_auto(True)
    assert e.block_activity(sim.now) == {}
    sim.run(until=lambda: e.state is State.TRANSITION)
    blocks = e.session.setlist[0].transition.blocks  # quick_mix: xf outgoing, play, xf incoming over 2 s
    act = lambda: [e.block_activity(sim.now)[id(b)] for b in blocks]
    assert act()[2] is None  # before the chosen point (the transition starts half a beat early for play_sync)
    sim.run(seconds=0.25 + 1.0)
    assert act()[:2] == [1.0, 1.0] and act()[2] == pytest.approx(0.5, abs=0.05)
    sim.run(until=lambda: e.state is State.PLAYING)
    assert e.block_activity(sim.now) == {}


def played(sim):
    return [x.played for x in sim.engine.session.setlist]


def test_songs_that_went_on_air_are_marked_played():
    sim, _ = three_songs()
    sim.engine.set_auto(True)
    sim.run(until=lambda: sim.engine.index == 0 and sim.engine.state is State.TRANSITION)
    sim.run(1.5)
    assert played(sim) == [True, True, False]  # the incoming song counts as soon as it is heard
    sim.run(until=lambda: sim.engine.index == 2 and sim.engine.state is State.PLAYING)
    sim.run(2)
    assert played(sim) == [True, True, True]


def test_a_played_song_is_skipped():
    sim, (a, b, c) = three_songs()
    sim.engine.session.setlist[1].played = True
    sim.engine.set_auto(True)
    sim.run(until=lambda: sim.engine.state is State.TRANSITION)
    assert sim.loaded[2] == c
    sim.run(until=lambda: sim.engine.state is State.PLAYING and sim.engine.index == 2)


def test_a_setlist_song_played_by_hand_is_skipped_afterwards():
    sim, (a, b, c) = three_songs()
    e = sim.engine
    sim.loaded[1], sim.xf, sim.playing[1], sim.pos[1] = b, 0.0, True, 5.0  # Manual: song 2 by hand
    sim.run(3)
    assert played(sim) == [False, True, False]
    e.set_auto(True)
    sim.run(until=lambda: e.state is State.TRANSITION)
    assert e.index == 1 and sim.loaded[2] == c


def test_preview_marks_nothing():
    sim, _ = three_songs()
    sim.engine.set_auto(True)
    sim.engine.set_preview(0)
    sim.run(until=lambda: sim.engine.state is State.TRANSITION)
    sim.run(until=lambda: sim.engine.state is State.READY)
    assert played(sim) == [False, False, False]


def test_back_to_automatic_after_the_last_played_song_does_not_replay_it():
    sim, (a, b, c) = three_songs()
    e = sim.engine
    e.session.setlist[0].played = True  # it played, then stopped: nothing on the decks plays now
    e.set_auto(True)
    sim.run(until=lambda: any(isinstance(x, Load) for _, x in sim.sent))
    assert next(x for _, x in sim.sent if isinstance(x, Load)).search_text == b.search_text


def test_played_is_not_saved():
    assert "played" not in Entry("x", None, True).to_dict()


def four_songs():
    a, b, c, d = track("alpha one"), track("bravo two"), track("charlie three"), track("delta four")
    return Sim([a, b, c, d], [entry(a), entry(b), entry(c), Entry(d.path)]), (a, b, c, d)


def test_play_next_with_a_song_on_air_mixes_the_chosen_one_at_the_mix_point():
    sim, (a, b, c, d) = four_songs()
    e = sim.engine
    sim.loaded[1], sim.xf, sim.playing[1], sim.pos[1] = a, 0.0, True, 5.0  # Manual: song 1 on air
    sim.run(1)
    e.play_next(e.session.setlist[2])
    assert e.auto
    sim.run(until=lambda: e.state is State.TRANSITION)
    assert sim.loaded[2] == c and not any(x == "d1.pause" for _, x in sim.sent)
    assert sim.pos[1] == pytest.approx(30.0, abs=0.3)  # song 1's own mix point (end cue)
    sim.run(until=lambda: e.state is State.PLAYING)
    assert e.index == 2 and e._next() == 3  # the setlist goes on after the chosen song


def test_play_next_replaces_the_preloaded_song():
    sim, (a, b, c, d) = four_songs()
    e = sim.engine
    e.set_auto(True)
    sim.run(until=lambda: e.state is State.READY)
    assert sim.loaded[2] == b
    e.play_next(e.session.setlist[2])
    sim.run(until=lambda: e.state is State.READY and sim.loaded[2] == c)
    sim.run(until=lambda: e.state is State.PLAYING and e.index == 2)


def test_the_chosen_next_song_follows_moves_and_removals():
    sim, (a, b, c, d) = four_songs()
    e = sim.engine
    sl = e.session.setlist
    e.play_next(sl[3])
    assert e._next() == 3
    sl.insert(1, sl.pop(3))  # moved right after the current song
    assert e._next() == 1
    del sl[1]  # removed: back to the setlist order
    assert e._next() == 1 and sl[1].path == b.path


def test_play_next_on_the_song_on_air_continues_from_it():
    sim, (a, b, c, d) = four_songs()
    e = sim.engine
    sim.loaded[1], sim.xf, sim.playing[1], sim.pos[1] = c, 0.0, True, 5.0  # Manual: song 3 on air
    sim.run(2)
    e.play_next(e.session.setlist[2])
    sim.run(until=lambda: e.state is State.READY)
    assert e.index == 2 and sim.loaded[2] == d  # not song 3 again on the other deck
    e._queued = e.session.setlist[2]
    assert e._next() == 3  # a queued song that is the current one is ignored


def test_a_wrong_first_search_result_steps_to_the_next_ones():
    sim, (a, b, c) = three_songs()
    other = track("bravo two remix")  # holds every word of "bravo two artist": listed first
    sim.library[other.path] = other
    sim.results[b.search_text] = [other, b]
    sim.engine.set_auto(True)
    sim.run(until=lambda: sim.engine.state is State.READY)
    assert sim.loaded[2] == b and not sim.engine.alarm
    assert names(sim).count("d2.load_next") == 1  # only two library songs hold the words: one step
    load = next(t for t, c in sim.sent if isinstance(c, Load) and c.deck == 2)
    step = next(t for t, c in sim.sent if c == "d2.load_next")
    assert step - load < 4  # the wrong song's length is enough: no LOAD_TIMEOUT_S wait


def test_a_song_listed_twice_on_the_free_deck_is_the_chosen_first_row():
    a, b = track("alpha one"), track("bravo two")
    e = Engine(Session(setlist=[Entry(a.path), Entry(b.path), Entry(a.path)], index=1), {t.path: t for t in (a, b)})
    e.cur_deck, e._queued = 1, e.session.setlist[0]
    _on_deck(e, 2, a.length, a.bpm)
    assert e.identify(2) == (0, a)


def test_a_song_found_only_without_symbols_loads_on_the_second_search():
    a, b = track("alpha one"), Track("C:\\S&M.mp3", "S&M", "Rihanna", 41.0, 120.0, None, (), None)
    sim = Sim([a, b], [entry(a), Entry(b.path)])
    sim.results[b.search_text] = [a]  # VirtualDJ found nothing useful for "s&m rihanna"
    sim.engine.set_auto(True)
    sim.run(until=lambda: sim.engine.state is State.READY)
    loads = [x.search_text for _, x in sim.sent if isinstance(x, Load) and x.deck == 2]
    assert loads == ["s&m rihanna", "s m rihanna"] and sim.loaded[2] == b


def test_wait_block_delays_the_ramp_after_it():
    from braindj.blocks import Block
    a, b = track("alpha one"), track("bravo two")
    blocks = [Block("play_incoming", {"sync": False}), Block("wait", seconds=2),
              Block("crossfader", {"to": "incoming"}, "over", 1)]
    sim = Sim([a, b], [custom_entry(a, blocks), Entry(b.path)])
    e = sim.engine
    e.set_auto(True)
    sim.run(until=lambda: e.state is State.TRANSITION)
    t0 = sim.now
    sim.run(until=lambda: e.state is State.PLAYING and e.index == 1)
    xf = [t - t0 for t, c in sim.sent if c == "xf.up"]
    assert len(xf) == 20 and xf[0] == pytest.approx(2.05, abs=0.1) and xf[-1] == pytest.approx(3.0, abs=0.1)


def test_marking_played_songs_can_be_turned_off():
    sim, _ = three_songs()
    sim.engine.session.mark_played = False
    sim.engine.set_auto(True)
    sim.run(until=lambda: sim.engine.index == 2 and sim.engine.state is State.PLAYING)
    sim.run(2)
    assert played(sim) == [False, False, False]
    assert Session.from_dict(Session(mark_played=False).to_dict()).mark_played is False


def test_manual_drops_a_start_that_never_began():
    sim, (a, b, c) = three_songs()
    e = sim.engine
    sim.telemetry_on = False  # VirtualDJ not connected yet: "Avvia playlist" waits
    e.start(0)
    for _ in range(10):
        e.tick(sim.now)
        sim.now += TICK
    e.set_auto(False)
    sim.telemetry_on = True
    sim.loaded[1], sim.playing[1], sim.xf = b, True, 0.0  # the DJ plays a song by hand
    sim.run(3)
    sent = len(sim.sent)
    e.set_auto(True)
    sim.run(3)
    assert "d1.pause" not in names(sim)[sent:] and sim.playing[1]
    assert e.index == 1 and e.cur_deck == 1 and e.state is not State.IDLE  # it follows the song on air


def test_next_song_starts_when_the_one_on_air_ends_before_it_is_ready():
    sim, (a, b, c) = three_songs(load_delay=3.0, stop_at_end=True)
    e = sim.engine
    e.set_auto(True)
    sim.run(until=lambda: e.state is State.PRELOADING)
    sim.pos[1] = a.length - 1.0  # a seek near the end while the next song is still loading
    sim.run(until=lambda: e.index == 1 and e.state is State.PLAYING, limit=15)
    assert sim.playing[2] and not sim.playing[1]
    assert any("finito prima del mix" in m for m in sim.logs)


def test_a_cue_removed_in_virtualdj_gives_way_to_the_automatic_point():
    from braindj.engine import transition_start
    t = track("alpha one", length=200.0, cues=((1, 10.0), (3, 150.0), (2, 180.0)))
    tr = entry(t, cue_num=3, offset_s=-2.0).transition
    tr.start.start_at_s = transition_start(t, tr)
    assert tr.start.start_at_s == 148.0
    gone = track("alpha one", length=200.0, cues=((1, 10.0), (2, 180.0)))  # cue 3 deleted in VirtualDJ
    assert transition_start(gone, tr) == 178.0  # the last cue
    bare = track("alpha one", length=200.0, cues=((1, 10.0),))  # only a start cue left: the end of the song
    assert transition_start(bare, tr) == 200.0 - tr.duration_s - 2.0


def test_the_song_on_air_leaving_the_library_does_not_stop_the_engine():
    sim, (a, b, c) = three_songs(stop_at_end=True)
    e = sim.engine
    e.set_auto(True)
    sim.run(until=lambda: e.state is State.READY)
    e.library = {k: v for k, v in e.library.items() if k != a.path}  # database.xml re-read: its file was moved
    sim.run(1)
    assert e.countdown(sim.now) is None
    sim.run(until=lambda: e.index == 1 and sim.playing[2], limit=60)  # it plays to its end, then the next one


def test_a_new_start_cue_for_the_song_already_loaded_only_moves_it():
    sim, (a, b, c) = three_songs()
    e = sim.engine
    e.set_auto(True)
    sim.run(until=lambda: e.state is State.READY)
    loads = sum(isinstance(cmd, Load) for _, cmd in sim.sent)
    e.session.setlist[0].transition.incoming_cue.cue_num = 2  # the user picks another start cue for bravo two
    e.on_setlist_changed()
    sim.run(until=lambda: e.state is State.READY, limit=2)
    assert sum(isinstance(cmd, Load) for _, cmd in sim.sent) == loads  # no search typed again
    assert names(sim)[-1] == "d2.goto_cue2" and sim.pos[2] == 30.0


def test_clearing_the_setlist_during_a_mix_to_a_chosen_song_does_not_crash():
    sim, (a, b, c) = three_songs()
    e = sim.engine
    e.set_auto(True)
    sim.run(until=lambda: e.state is State.PLAYING)
    e.play_next(e.session.setlist[2])  # "Riproduci playlist da qui" on charlie three
    sim.run(until=lambda: e.state is State.TRANSITION)
    e.session.setlist, e._to = [], None  # what Controller.set_setlist does for "Svuota scaletta"
    sim.run(until=lambda: e.state is State.PLAYING, limit=10)
    assert e.foreign is not None  # the song coming in plays on


def test_a_song_missing_from_the_library_is_skipped():
    s, (a, b, c) = three_songs(stop_at_end=True)
    del s.library[b.path]
    s.engine.set_auto(True)
    s.run(until=lambda: s.engine.index == 2)
    assert s.loaded[2] is c and s.playing[2]


def test_a_preloaded_song_that_leaves_the_library_is_replaced():
    s, (a, b, c) = three_songs()
    s.engine.set_auto(True)
    s.run(until=lambda: s.engine.state is State.READY)
    del s.library[b.path]
    s.engine.on_setlist_changed()  # what the controller does after re-reading the library
    s.run(until=lambda: s.engine.index == 2)
    assert s.loaded[2] is c


def test_a_chosen_next_song_missing_from_the_library_does_not_stop_the_setlist():
    s, (a, b, c) = three_songs()
    s.engine.set_auto(True)
    s.run(until=lambda: s.engine.state is State.READY)
    del s.library[c.path]
    s.engine.play_next(s.engine.session.setlist[2])
    s.run(until=lambda: s.engine.index == 1)
    assert s.playing[2]


@pytest.mark.parametrize("cause", ["lost key", "no start block"])
def test_an_incoming_deck_that_never_started_is_played_after_the_mix(cause):
    s, _ = three_songs(stop_at_end=True)
    if cause == "lost key":
        apply, lost = s._apply, []

        def drop_first_play(cmd):
            if cmd == "d2.play_sync" and not lost:
                lost.append(cmd)
            else:
                apply(cmd)
        s._apply = drop_first_play
    else:
        s.engine.session.setlist[0].transition.blocks = [Block("crossfader", {"to": "incoming"}, "over", 2)]
    s.engine.set_auto(True)
    s.run(until=lambda: s.engine.index == 1)
    assert not s.playing[2]
    s.run(3)
    assert s.playing[2]
    assert names(s).count("d2.play") == 1


def test_a_pause_by_hand_right_after_the_mix_is_respected():
    s, _ = three_songs()
    s.engine.set_auto(True)
    s.run(until=lambda: s.engine.index == 1)
    s.playing[2] = False
    s.run(5)
    assert not s.playing[2] and "d2.play" not in names(s)


def test_a_slow_loop_that_never_started_is_restarted():
    s, _ = three_songs()
    s._slow = float("inf")  # its shortcut got lost: only the positions arrive
    apply = s._apply

    def restart(cmd):
        apply(cmd)
        if cmd == "telemetry.slow":
            s._slow = s.now
    s._apply = restart
    s.engine.set_auto(True)
    s.run(until=lambda: s.playing[1], limit=15)
    assert [c for c in names(s) if c.startswith("telemetry.")] == ["telemetry.slow"]
    assert s.engine.alarm is None


def test_start_with_the_song_already_on_the_deck_does_not_search_again():
    s, (a, b, c) = three_songs()
    s.loaded[1] = a
    s.results = {a.search_text: [c, a]}  # a new search would put another song on the deck
    s.run(2)
    s.engine.start(0)
    s.run(1)
    assert s.playing[1] and s.loaded[1] is a
    assert not any(isinstance(x, Load) and x.deck == 1 for _, x in s.sent)
    assert names(s)[:5] == ["d1.reset", "d1.pitch_reset", "d1.goto_cue1", "xf.left", "d1.play"]


def test_pitch_ramp_starts_from_the_tempo_the_sync_left():
    s, _ = three_songs()
    s.engine.session.setlist[0].transition.blocks = [
        Block("play_incoming", {"sync": True}), Block("pitch", {"deck": "incoming", "reset": True}, "over", 4)]
    s.engine.set_auto(True)
    s.run(until=lambda: s.engine.state is State.READY)
    s._slow = float("inf")  # keep the tempo below as the last one VirtualDJ reported
    s.engine.decks[1].bpm = s.engine.decks[1].base_bpm * 1.02  # the sync takes this tempo, not seen on deck 2 yet
    before = len(s.sent)
    s.run(until=lambda: s.engine.index == 1)
    ramp = [c for _, c in s.sent[before:] if isinstance(c, str) and c.startswith("d2.pitch")]
    assert ramp == ["d2.pitch_down"] * 10 + ["d2.pitch_reset"]


def test_start_loads_the_song_when_the_deck_may_hold_its_twin():
    a, twin = track("alpha", length=41.0), track("twin", length=41.0)  # telemetry cannot tell them apart
    s = Sim([a, twin], [Entry(a.path)])
    s.loaded[1] = twin
    s.run(2)
    s.engine.start(0)
    s.run(8)
    assert s.loaded[1] is a and s.playing[1]


def _lose_next(s, lost_cmd):
    """The next `lost_cmd` never reaches VirtualDJ."""
    apply, lost = s._apply, []

    def lossy(cmd):
        if cmd == lost_cmd and not lost:
            lost.append(cmd)
        else:
            apply(cmd)
    s._apply = lossy
    return lost


def test_the_first_song_starts_even_if_its_play_is_lost():
    s, _ = three_songs()
    lost = _lose_next(s, "d1.play")
    s.engine.start(0)
    s.run(until=lambda: s.playing[1], limit=8)
    assert lost


def test_a_first_song_paused_by_hand_stays_paused():
    s, _ = three_songs()
    s.engine.start(0)
    s.run(until=lambda: s.engine.decks[1].playing, limit=8)
    s.playing[1] = False
    s.run(6)
    assert not s.playing[1]


@pytest.mark.parametrize("key_lag", [0.0, 0.06])
def test_a_preview_round_starts_even_if_its_play_is_lost(key_lag):
    s, _ = three_songs(key_lag=key_lag)
    s.engine.start(0)
    s.run(until=lambda: s.engine.state is State.READY and s.engine.decks[1].playing)
    lost = _lose_next(s, "d1.play")
    s.engine.set_preview(0)
    s.run(until=lambda: lost, limit=10)
    s.engine.set_preview(None)
    s.run(until=lambda: s.playing[1], limit=5)


def test_start_from_a_song_missing_from_the_library_plays_the_next_one():
    s, (a, b, c) = three_songs()
    del s.library[a.path]
    s.engine.start(0)
    s.run(until=lambda: s.playing[1], limit=8)
    assert s.loaded[1] is b and s.engine.index == 1
    assert a.path in s.engine.alarm  # the user still learns about it


def test_start_with_no_song_in_the_library_only_raises_the_alarm():
    s, _ = three_songs()
    s.library.clear()
    s.engine.start(0)
    s.run(5)
    assert s.engine.alarm and not any(isinstance(x, Load) for _, x in s.sent)


@pytest.mark.parametrize("last, want", [
    (Block("pitch", {"deck": "incoming", "reset": True}), 0.0),
    (Block("pitch", {"deck": "incoming", "reset": True}, seconds=1), 0.0),
    (Block("sync", {"deck": "incoming"}), 44.0),
    (Block("pitch", {"deck": "incoming", "reset": True}, "over", 1), 0.0),
    (Block("pitch", {"deck": "incoming", "pct": -5.0}, "over", 1), -5.0),
])
@pytest.mark.parametrize("target", [0.0, 3.0])
def test_a_new_pitch_or_sync_block_stops_a_ramp_still_running(last, want, target):
    a, b = track("aa", bpm=144.0), track("bb", bpm=100.0)
    s = Sim([a, b], [entry(a), Entry(b.path)])
    s.engine.session.setlist[0].transition.blocks = [
        Block("pitch", {"deck": "incoming", "pct": target}, "over", 1), last]  # 44% in 1 s: it needs over 4 s
    s.engine.set_auto(True)
    s.run(until=lambda: s.engine.state is State.READY)
    s._slow = float("inf")  # keep the tempo below as the last one VirtualDJ reported
    s.engine.decks[2].bpm = 144.0
    before = len(s.sent)
    s.run(until=lambda: s.engine.index == 1)
    pitch = 44.0
    for _, cmd in s.sent[before:]:
        if cmd in ("d2.sync", "d2.pitch_reset"):
            pitch = 44.0 if cmd == "d2.sync" else 0.0
        elif isinstance(cmd, str) and cmd.startswith("d2.pitch"):
            pitch += pitch_step(cmd)
    assert pitch == pytest.approx(want, abs=0.11)


def test_a_pitch_ramp_after_a_sync_trusts_a_newer_tempo_sample():
    s, _ = three_songs()
    s.engine.session.setlist[0].transition.blocks = [
        Block("sync", {"deck": "incoming"}), Block("wait", seconds=2),
        Block("pitch", {"deck": "incoming", "pct": 3.0}, "over", 2), Block("play_incoming", {})]
    s.engine.set_auto(True)
    s.run(until=lambda: s.engine.state is State.READY)
    s._slow = float("inf")
    s.run(until=lambda: s.engine.state is State.TRANSITION)
    s.run(1)
    s.engine.on_sample(s.now, 2, "bpm", s.engine.decks[2].base_bpm * 1.05)  # VirtualDJ says where the sync left it
    before = len(s.sent)
    s.run(until=lambda: s.engine.index == 1)
    ramp = [c for _, c in s.sent[before:] if isinstance(c, str) and c.startswith("d2.pitch")]
    assert ramp == ["d2.pitch_down"] * 10


def test_a_pitch_ramp_after_a_sync_reaches_a_target_that_is_not_zero():
    a, b = track("aa", bpm=120.0), track("bb", bpm=100.0)
    s = Sim([a, b], [entry(a), Entry(b.path)])
    s.engine.session.setlist[0].transition.blocks = [
        Block("play_incoming", {"sync": True}), Block("pitch", {"deck": "incoming", "pct": -5.0}, "over", 3)]
    s.engine.set_auto(True)
    s.run(until=lambda: s.engine.index == 1)
    ramp = [c for _, c in s.sent if isinstance(c, str) and c.startswith("d2.pitch_down")]
    assert sum(pitch_step(c) for c in ramp) == pytest.approx(-25.0, abs=0.11)  # from the +20% of the sync


@pytest.mark.parametrize("restart", ["another preview", "manual and back"])
def test_a_preview_stopped_while_seeking_leaves_no_alarm_behind(restart):
    s, _ = three_songs()
    e = s.engine
    e.set_preview(0)
    s.run(until=lambda: e.state is State.TRANSITION)
    s.run(until=lambda: e.state is State.READY and e._landing is not None)
    s.run(0.1)
    e.set_preview(None)
    if restart == "another preview":
        e.set_preview(1)
    else:
        e.set_auto(False)
        s.pos[1] = 15.0  # the DJ moves on by hand
        s.run(6)
        e.set_auto(True)
    s.run(10)
    assert e.alarm is None
