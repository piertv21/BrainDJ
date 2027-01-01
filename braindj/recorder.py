"""Records a mix made by hand in VirtualDJ and turns it into the blocks of a transition (no Qt).

While recording, `telemetry.rec` sends each knob only when it changes (fields "rec_*", values already divided by
TELEMETRY_SCALE): the first reading of each is the state the mix started from. `tick` follows play and pause from
the engine's decks. `result` lays the moves out as blocks: a move that lasts becomes a ramp, a quick one an instant
action, and moves that overlap start together ("insieme").
"""
import math
from collections import defaultdict
from dataclasses import dataclass

from .blocks import BASS_CUT_FILTER, Block, duration
from .i18n import tr
from .library import Track
from .model import CueRef, Transition
from .profiles import CUSTOM
from .vdj.shortcuts import LOOPS, REC_FX, TELEMETRY_REC_MS

GAP_S = 0.6  # changes of one knob closer than this are one move
RAMP_MIN_S = 0.4  # a move at least this long becomes a ramp ("in X s")
POLL_S = TELEMETRY_REC_MS / 1000  # a move's first change happened during the poll before it arrived
GROUP_TOL_S = 0.25  # an action this close to the end of the running group starts the next group
SYNC_TOL = 0.002  # tempo ratio this close to 1: synced
CUE_NEAR_S = 1.0  # the incoming track started this close to a cue: it started from that cue
STEM_PRESETS = {"reset": (50, 50, 50), "vocal_only": (50, 0, 0), "instrumental": (0, 50, 50)}
STEM_NEAR = 15  # sum of the stem gaps (%) still taken as that preset


@dataclass
class _Event:
    t: float
    dur: float  # > 0: a ramp (rampable blocks only)
    block: Block


def _q(v: float, step: float) -> float:
    return round(round(v / step) * step, 1)


def _at(trace: list, base, t: float):
    """Value of a (t, value) trace at time t; `base` before its first change."""
    v = base
    for tt, x in trace:
        if tt > t:
            break
        v = x
    return v


def _dir(a, b) -> tuple:
    """Direction of each component from a to b (numbers or tuples of numbers): 1, 0 or -1."""
    a, b = (a, b) if isinstance(a, tuple) else ((a,), (b,))
    return tuple((y > x) - (y < x) for x, y in zip(a, b))


def _moves(trace: list, start, same) -> list[tuple[float, float, object]]:
    """(first change, last change, final value) of each move: changes closer than GAP_S, split where the knob turns
    back (a sweep up and down is two moves). A move that ends where it began is dropped. Values must be quantized."""
    out, group, sign = [], [], ()
    for t, v in trace + [(math.inf, None)]:
        d = _dir(group[-1][1], v) if group and v is not None else ()
        if group and (t - group[-1][0] > GAP_S or any(a * b < 0 for a, b in zip(sign, d))):
            if not same(group[-1][1], start):
                out.append((group[0][0], group[-1][0], group[-1][1]))
            start, group, sign = group[-1][1], [], ()
        group.append((t, v))
        sign = tuple(b or a for a, b in zip(sign, d)) if sign else d
    return out


class Recorder:
    def __init__(self, out_deck: int, t0: float):
        self.out, self.t0 = out_deck, t0
        self.first: dict[tuple[int, str], float] = {}  # (deck, field) -> reading when the recording started
        self.changes: dict[tuple[int, str], list] = defaultdict(list)  # (deck, field) -> [(t, value)]
        self.out_pos: list[tuple[float, float]] = []  # (sample time, position) of the outgoing deck
        self.flips: list[tuple[float, int, bool]] = []  # (t, deck, now playing)
        self.in_start: float | None = None  # where the incoming track was parked before it started (s)
        self._was: dict[int, bool] = {}
        self._still: dict[int, float] = {}

    def sample(self, t: float, deck: int, field: str, value: float) -> None:
        key = (deck, field.removeprefix("rec_"))
        if key in self.first:
            self.changes[key].append((t, value))
        else:
            self.first[key] = value

    def tick(self, decks: dict) -> None:
        """`decks`: the engine's decks (pos, t, playing, moved)."""
        for n, d in decks.items():
            if d.pos is None:
                continue
            if n == self.out and (not self.out_pos or self.out_pos[-1][0] != d.t):
                self.out_pos.append((d.t, d.pos))
            was = self._was.setdefault(n, d.playing)
            if d.playing != was:
                self._was[n] = d.playing
                still = self._still.get(n)
                t = d.t - max(d.pos - still, 0.0) if d.playing and still is not None else d.t
                self.flips.append((t, n, d.playing))
                if d.playing and n != self.out and self.in_start is None:
                    self.in_start = still
            if not d.playing and not d.moved:
                self._still[n] = d.pos

    # ---- blocks ----
    def _spec(self, n: int) -> str:
        return "outgoing" if n == self.out else "incoming"

    def _trace(self, n: int, field: str, scale: float = 1.0) -> tuple[float | None, list]:
        base = self.first.get((n, field))
        return (None if base is None else base * scale), [(t, v * scale) for t, v in self.changes.get((n, field), [])]

    def _knob(self, n, field, step, make, events, sync=None, scale=100) -> None:
        base, trace = self._trace(n, field, scale)
        if base is None:
            return
        trace = [(t, _q(v, step)) for t, v in trace]
        for t0, t1, v in _moves(trace, _q(base, step), lambda a, b: a == b):
            ramp = t1 - t0 >= RAMP_MIN_S
            t = t0 - POLL_S if ramp else t0
            block = sync(n, t0, t1) if sync else None
            if block:
                events.append(_Event(t, 0.0, block))
            else:
                events.append(_Event(t, t1 - t0 + POLL_S if ramp else 0.0, make(n, _q(v, step))))

    def _xf_block(self, _n, pct) -> Block:
        to = {0: "outgoing", 100: "incoming"} if self.out == 1 else {0: "incoming", 100: "outgoing"}
        return Block("crossfader", {"to": {**to, 50: "center"}.get(pct, pct)})

    def _melvox_block(self, n, pct) -> Block:
        """The MEL/VOX knob (eq_mid) at pct: 50 = normal, 100 = vocals, 0 = melody."""
        return Block("melvox", {"deck": self._spec(n), "pct": pct})

    def _pitch_block(self, n, pct) -> Block:
        if not pct:
            return Block("pitch", {"deck": self._spec(n), "reset": True})
        return Block("pitch", {"deck": self._spec(n), "reset": False, "pct": pct})

    def _bpm(self, n: int, t: float) -> float | None:
        base, trace = self._trace(n, "bpm")
        return _at(trace, base, t)

    def _synced(self, t: float) -> bool:
        a, b = self._bpm(1, t), self._bpm(2, t)
        return bool(a and b and abs(a / b - 1) <= SYNC_TOL)

    def _sync(self, n, t0, t1) -> Block | None:
        """A pitch move that lands the deck on the other one's tempo: the sync button (it moves the pitch)."""
        if not self._synced(t0 - POLL_S) and self._synced(t1 + POLL_S):
            return Block("sync", {"deck": self._spec(n)})
        return None

    def _stems(self, n, events, notes) -> None:
        names = ("stem_Vocal", "stem_Instru", "stem_Bass")
        bases = [self._trace(n, f)[0] for f in names]
        if all(b is None for b in bases):
            return
        cur = [50.0 if b is None else _q(b * 100, 5) for b in bases]
        base, trace = tuple(cur), []
        for t, k, v in sorted((t, k, v) for k, f in enumerate(names) for t, v in self.changes.get((n, f), [])):
            cur[k] = _q(v * 100, 5)
            trace.append((t, tuple(cur)))
        cut = self._stem_block(n, base, []).type == "filter"  # bass stem alone off: replayed as the filter cutting the bass
        for t0, t1, v in _moves(trace, base, lambda a, b: a == b):
            even = _knob_moved(v)
            block = self._stem_block(n, v, [] if even else notes)
            if cut and v[2] > 25:  # the bass is back: the filter that replayed its cut opens again
                cut = False
                events.append((_Event(t0, 0.0, Block("filter", {"deck": self._spec(n), "pct": 50})), even))
                if block.type == "stems" and block.params["mode"] == "reset":
                    continue
            cut = cut or block.type == "filter"
            events.append((_Event(t0, 0.0, block), even))  # presets and the filter cut are instant

    def _stem_block(self, n, levels, notes) -> Block:
        vocal, instru, bass = levels
        if abs(vocal - 50) + abs(instru - 50) <= 10 and bass <= 25:
            return Block("filter", {"deck": self._spec(n), "pct": BASS_CUT_FILTER})
        gap = {m: sum(abs(a - b) for a, b in zip(levels, p)) for m, p in STEM_PRESETS.items()}
        mode = min(gap, key=gap.get)
        if gap[mode] > STEM_NEAR:
            notes.append(tr("Stem del deck {deck} (voce {v:.0f}%, melodia {i:.0f}%, bassi {b:.0f}%): uso il preset più vicino.",
                            deck="AB"[n - 1], v=vocal, i=instru, b=bass))
        return Block("stems", {"deck": self._spec(n), "mode": mode})

    def _discrete(self, n, events, notes) -> None:
        spec = self._spec(n)
        base, trace = self._trace(n, "loop")
        for t, v in trace:
            if v < 0.01:
                events.append(_Event(t, 0.0, Block("loop", {"deck": spec, "size": "exit"})))
            else:
                size = min(LOOPS, key=lambda s: abs(math.log(v / LOOPS[s])))
                if abs(v - LOOPS[size]) > 0.01:
                    notes.append(tr("Loop di {beats:g} battiti sul deck {deck}: diventa {size}.", beats=v, deck="AB"[n - 1], size=size))
                events.append(_Event(t, 0.0, Block("loop", {"deck": spec, "size": size})))
        prev, trace = self._trace(n, "key")
        for t, v in trace:
            v, prev = round(v), round(prev or 0)
            if v == 0:
                events.append(_Event(t, 0.0, Block("key", {"deck": spec, "action": "reset"})))
            else:
                events += [_Event(t, 0.0, Block("key", {"deck": spec, "action": "up" if v > prev else "down"}))
                           for _ in range(abs(v - prev))]
            prev = v
        for suffix, _ in REC_FX:
            prev, trace = self._trace(n, f"fx_{suffix}")
            for t, v in trace:
                on = v >= 0.5
                if on != (prev is not None and prev >= 0.5):
                    events.append(_Event(t, 0.0, Block("effect", {"deck": spec, "effect": suffix, "on": on})))
                prev = v

    def _short_loop(self, t: float) -> bool:
        """The outgoing deck only looks stopped at t: in a loop of a fraction of a beat the position hardly moves, while
        a paused deck stays on the very same spot."""
        base, trace = self._trace(self.out, "loop")
        after = [p for tt, p in self.out_pos if t <= tt <= t + 1.0]
        return bool(_at(trace, base, t)) and max(after, default=0.0) - min(after, default=0.0) > 0.001

    def _baseline(self, t: float) -> list[_Event]:
        """Knobs not at their neutral level when the mix began: set first, since the engine starts from neutral."""
        out = []
        for n in (1, 2):
            spec = self._spec(n)
            base = self._trace(n, "filter", 100)[0]
            if base is not None and _q(base, 5) != 50:
                out.append(_Event(t, 0.0, Block("filter", {"deck": spec, "pct": _q(base, 5)})))
            mid = self._trace(n, "eq_mid", 100)[0]
            stems = [self._trace(n, f, 100)[0] for f in ("stem_Vocal", "stem_Instru", "stem_Bass")]
            if None not in stems and sum(abs(s - 50) for s in stems) >= 5:
                if mid is not None and _knob_moved(stems):
                    out.append(_Event(t, 0.0, self._melvox_block(n, _q(mid, 5))))
                else:
                    out.append(_Event(t, 0.0, self._stem_block(n, stems, [])))
            elif mid is not None and _q(mid, 5) != 50:
                out.append(_Event(t, 0.0, self._melvox_block(n, _q(mid, 5))))
            pitch = self._trace(n, "pitch")[0]
            if n != self.out and pitch is not None and _q(pitch, 0.2):  # the incoming track beat-matched by hand
                out.append(_Event(t, 0.0, self._pitch_block(n, _q(pitch, 0.2))))
        return out

    def events(self, notes: list[str]) -> list[_Event]:
        ev: list[_Event] = []
        self._knob(0, "xf", 5.0, self._xf_block, ev)
        for n in (1, 2):
            self._knob(n, "filter", 5.0, lambda n, p: Block("filter", {"deck": self._spec(n), "pct": p}), ev)
            self._knob(n, "pitch", 0.2, self._pitch_block, ev, sync=self._sync, scale=1)  # get_pitch is in %
            mids, stems = [], []
            self._knob(n, "eq_mid", 5.0, self._melvox_block, mids)
            self._stems(n, stems, notes)
            ev += _untangle(mids, stems)
            self._discrete(n, ev, notes)
        started = False
        for t, n, playing in self.flips:
            if n != self.out and playing and not started:
                started = True
                ev.append(_Event(t, 0.0, Block("play_incoming", {"sync": self._synced(t)})))
            elif n == self.out and not playing and not self._short_loop(t):
                ev.append(_Event(t, 0.0, Block("pause_outgoing")))
        return ev

    def result(self, out_track: Track, in_track: Track | None) -> tuple[Transition | None, list[str]]:
        """The recorded transition (None: nothing happened) and notes on what could only be approximated."""
        notes: list[str] = []
        ev = sorted(self.events(notes), key=lambda e: e.t)
        if not ev:
            return None, [tr("Nessuna azione registrata.")]
        blocks = layout(self._baseline(ev[0].t) + ev)
        return Transition(self._start_ref(out_track, ev[0].t, duration(blocks), notes),
                          self._incoming_ref(in_track, notes), CUSTOM, blocks), notes

    def _start_ref(self, track: Track, t: float, dur: float, notes) -> CueRef:
        before = [(tt, p) for tt, p in self.out_pos if tt <= t] or self.out_pos[:1]
        if not before:
            notes.append(tr("Posizione del brano uscente sconosciuta: la transizione parte dal punto automatico."))
            return CueRef("end_cue")
        tt, p = before[-1]
        pos = p + max(t - tt, 0.0)
        song_end = (track.real_end or track.length) - dur  # "Fine brano": the transition ends with the song
        anchors = [(c.pos, c.num) for c in track.cues] + [(song_end, 0)]
        at, num = min(anchors, key=lambda a: abs(pos - a[0]))
        end = track.end_cue
        if end and num == end.num:
            num = None  # the automatic end cue
        return CueRef("end_cue", num, round(pos - at, 1), round(pos, 1))

    def _incoming_ref(self, track: Track | None, notes) -> CueRef:
        if self.in_start is None:
            notes.append(tr("Il brano entrante non è partito durante la registrazione: aggiungi il blocco «Avvia entrante»."))
            return CueRef("start_cue")
        if track is None:
            notes.append(tr("Brano entrante non riconosciuto: parte dal suo punto automatico."))
            return CueRef("start_cue")
        anchors = [(0.0, 0)] + [(c.pos, c.num) for c in track.cues]
        at, num = min(anchors, key=lambda a: abs(self.in_start - a[0]))
        if abs(self.in_start - at) > CUE_NEAR_S:
            notes.append(tr("Il brano entrante è partito da {time:.1f} s, lontano dalle sue cue: parte dalla più vicina.",
                            time=self.in_start))
        start = track.start_cue
        if start and num == start.num:
            num = None  # the automatic start cue
        return CueRef("start_cue", num, 0.0, round(at, 1))


def _knob_moved(stems) -> bool:
    """The MEL/VOX knob (eq_mid) moves the three stem pads together; a stem moved alone moves the knob too."""
    return max(stems) - min(stems) < 5


def _untangle(mids: list[_Event], stems: list[tuple[_Event, bool]]) -> list[_Event]:
    """One deck's eq_mid and stem moves at the same moment are one action seen twice: keep its cause.
    `stems`: (event, the three stems ended level, i.e. the knob moved them)."""
    def near(a: _Event, b: _Event) -> bool:
        return a.t - GAP_S <= b.t + b.dur and b.t - GAP_S <= a.t + a.dur
    keep_mid = [m for m in mids if not any(near(m, e) for e, even in stems if not even)]
    keep_stems = [e for e, even in stems if not (even and any(near(m, e) for m in mids))]
    return keep_mid + keep_stems


def layout(events: list[_Event]) -> list[Block]:
    """Timed actions -> blocks. One that starts at or after the running group's end opens the next group ("dopo X";
    a ramp after a pause gets a wait block first); one inside the group starts with it and waits its own offset (a ramp
    there stretches to end on time)."""
    blocks: list[Block] = []
    start = end = events[0].t
    for e in events:
        b = e.block
        if not blocks or e.t >= end - GROUP_TOL_S:
            gap = round(max(e.t - end, 0.0), 1)
            if e.dur and gap:
                blocks.append(Block("wait", seconds=gap))
                end += gap
                gap = 0.0
            start = end
            b.with_prev = False
            b.timing, b.seconds = ("over", round(e.dur, 1)) if e.dur else ("after", gap)
        else:
            b.with_prev = True
            off = max(e.t - start, 0.0)
            b.timing, b.seconds = ("over", round(off + e.dur, 1)) if e.dur else ("after", round(off, 1))
        blocks.append(b)
        end = max(end, start + b.seconds)
    return blocks
