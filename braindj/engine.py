"""TransitionEngine: plays the setlist and runs the transitions (pure logic, no Qt, no I/O).

The caller feeds telemetry with `on_sample` and calls `tick(now)` every ~25 ms. `tick` returns what to send
to VirtualDJ: command names (str, see vdj/shortcuts.py) and `Load` requests (for AhkBridge.load_track).
In Manual mode nothing is returned, but telemetry keeps updating the state.
"""
import bisect
import math
from collections import deque
from dataclasses import dataclass, field
from enum import Enum

from . import config, i18n
from .blocks import Block, deck_of, expand, pitch_step, timeline
from .library import Cue, Track, search_results
from .model import CueRef, Entry, Session, Transition
from .profiles import STARTER, Profile, default_profile

LENGTH_TOLERANCE_S = 0.05  # telemetry song length (ms) vs database.xml's SongLength
TEMPO_STEP = 0.03  # identify: a 3% gap between the song's own tempo and the library's weighs like a length 50 ms off
SAME_SONG_MISS = 0.1  # identify: matches this close to the best are copies of one song (another folder)
SYNC_MAX_RATIO = 1.25  # beyond this BPM ratio VirtualDJ's sync may pick a tempo multiple (130 vs 90 went to 180): the editor warns
PRELOAD_HOLD_S = 0.6  # after pausing a deck, wait for telemetry to see it stopped before loading onto it
SILENT_XF_PCT = 5.0  # crossfader this close to the far end: the deck on the other side is inaudible
RESTART_TELEMETRY_EVERY_S = 5.0
SLOW_STALE_S = 5.0  # no song length for this long (its loop runs every 1.5 s): the slow telemetry loop is not running
RESTART_HOLD_S = 1.0  # after "start": time for the paused decks to stop reporting motion
PREVIEW_LAND_TOL_S = 1.5  # preview: the seek is done when the position is this close to the target...
PREVIEW_LAND_TIMEOUT_S = 5.0  # ...or after this long (the seek keys go out one at a time through AutoHotkey)
FINISH_MIX_S = 2.0  # back to Automatic in the middle of a mix: crossfade to the incoming track this fast
PREVIEW_WAIT_S = 3.0  # preview: after the transition, let the incoming track play this long, then rewind
SYNC_LEAD_BEATS = 0.5  # play_sync waits for the next beat: send it this early, so any latency under half a beat lands on the chosen one
NEXT_RESULT_TIMEOUT_S = 3.5  # after load_next (no typing): two slow telemetry samples to see the song
MAX_RESULTS = 10  # search results tried before typing the search again
SAMPLE_WINDOW = 8  # positions kept for the estimate (~1.6 s): a sample stuck in VirtualDJ's OS2L queue arrives late
REVIVE_S = (1.0, 2.0, 3.0)  # if a deck that should be on air never started (a lost key), press play at these times
SYNC_SEEN_S = 0.5  # a tempo sampled this long after a sync shows it (the key takes a moment to reach VirtualDJ)
SONG_END_S = 1.0  # a deck stopped this close to its song's end has finished (VirtualDJ stops it there)


class State(Enum):
    IDLE = "idle"
    PLAYING = "playing"
    PRELOADING = "preloading"
    READY = "ready"
    TRANSITION = "transition"


@dataclass(frozen=True)
class Load:
    deck: int
    search_text: str


@dataclass
class _Deck:
    pos: float | None = None  # seconds, last sample
    t: float = 0.0  # when that sample arrived
    playing: bool = False  # derived: the position moved in two samples in a row
    moved: bool = False  # the last sample moved (a load nudges a stopped deck from 0.0 to 0.1 s once)
    length: float = 0.0
    length_t: float = -1.0
    bpm: float | None = None  # tempo it plays at (pitch and sync included)
    bpm_t: float = float("-inf")  # when that sample arrived
    base_bpm: float | None = None  # the song's own tempo (pitch does not move it)
    eq_mid: float | None = None  # MEL/VOX knob %, sent by VirtualDJ when it changes
    seen: bool = False
    since: float = 0.0  # when it last started playing
    recent: deque = field(default_factory=lambda: deque(maxlen=SAMPLE_WINDOW))  # (pos, t) since it last started or seeked

    def est(self, now: float, ratio: float) -> float | None:
        if self.pos is None:
            return None
        if not self.playing:
            return self.pos
        # The least delayed sample gives the furthest estimate: a late one must not pull the position back.
        return max(p + (now - t) * ratio for p, t in self.recent or [(self.pos, self.t)])


@dataclass
class _Job:
    deck: int
    track: Track
    cue: CueRef
    purpose: str  # "start" | "preload"
    sent_t: float
    attempt: int = 1  # 1: search_text, 2: plain_search_text
    step: int = 0  # search results tried after the first one
    before: float = 0.0  # the deck's song length before the last load: a new length is the song that load put there


def sync_ok(bpm_a: float | None, bpm_b: float | None) -> bool:
    """Whether two tempos are close enough for VirtualDJ's sync."""
    return bool(bpm_a and bpm_b and max(bpm_a, bpm_b) / min(bpm_a, bpm_b) <= SYNC_MAX_RATIO)


def wants_sync(blocks: list[Block]) -> bool:
    return any(x.type == "sync" or x.params.get("sync") for x in blocks)


def transition_start(track: Track, tr: Transition) -> float:
    """Seconds into `track` where its outgoing transition `tr` starts."""
    cue = Engine._cue(track, tr.start)
    if cue:
        pos = cue.pos + tr.start.offset_s
    else:
        pos = (track.real_end or track.length) - tr.duration_s + tr.start.offset_s  # also "Fine brano" (cue_num 0)
    return max(pos, 0.0)


def seek_commands(deck: int, track: Track, target: float) -> list[str]:
    """Commands that move deck `deck` to about `target` s: jump to the nearest cue (or the start), then 10 s / 1 s steps."""
    anchors = [(0.0, f"d{deck}.goto_start")] + [(c.pos, f"d{deck}.goto_cue{c.num}") for c in track.cues]
    pos, cmd = min(anchors, key=lambda a: abs(target - a[0]))
    delta = round(target - pos)  # whole seconds are enough for a preview
    tens, ones = divmod(abs(delta), 10)
    way = "fwd" if delta > 0 else "back"
    return [cmd] + [f"d{deck}.seek_{way}10"] * tens + [f"d{deck}.seek_{way}1"] * ones


class Engine:
    def __init__(self, session: Session, library: dict[str, Track], log=None, profiles: dict[str, Profile] | None = None):
        self.session, self.library = session, library
        self.profiles = dict(STARTER) if profiles is None else profiles  # the user's: the default transition comes from them
        self.log = log or (lambda msg: None)
        self.auto = False
        self.preview = False  # loop the current transition: restart PREVIEW_PREROLL_S before it, again and again
        self._preview_armed = False
        self._landing: tuple[int, float, float] | None = None  # preview seek in flight: (deck, target s, deadline)
        self.state = State.IDLE
        self.index = session.index
        self.cur_deck = session.deck
        self.alarm: str | None = None
        self.xf: float | None = None  # crossfader %, 0 = left
        self.decks = {1: _Deck(), 2: _Deck()}
        self._job: _Job | None = None
        self._preloaded: tuple | None = None  # _next_key() when the preload began
        self._sched: list[tuple[float, str | Block]] = []  # (when, command), or (block start, block to expand then)
        self._levels: dict[str, float] = {}  # knob levels the running transition left (blocks.expand)
        self._seeded: dict[str, float] = {}  # the levels VirtualDJ reported when the transition began
        self._synced: dict[int, float] = {}  # deck -> when the running transition syncs it
        self._loops: set[str] = set()  # decks ("d1") the running transition left in a loop
        self._end = 0.0
        self._spans: list[tuple[Block, float, float]] = []  # running transition: (editor's block, start time, seconds)
        self._began = 0.0  # when the last transition, first song or preview round started
        self._revive: list[float] = []  # when to press play on the current deck, if it is still
        self._missed: int | None = None
        self._pause_t = float("-inf")
        self._t0: float | None = None
        self._last_fast: float | None = None
        self._last_slow: float | None = None
        self._last_restart = float("-inf")
        self._restart = False  # start() asked to begin the setlist: stop what plays, then load the entry
        self._first_cue = CueRef("start_cue")  # where the first song of start() begins
        self._hold_until = float("-inf")  # after those pauses, ignore the last samples that still show motion
        self.foreign: Track | None = None  # the current deck plays a song not in the setlist: after it, after(index)
        self._to: int | None = None  # running transition: the entry coming in
        self._to_track: Track | None = None
        self._chosen = False  # start() picked the entry: play it even if it was played already
        self._queued: Entry | None = None  # "Riproduci playlist da qui" with a song on air: the next one, chosen by hand
        self._failed: set[int] = set()  # id() of the entries that could not be loaded: skipped until start()

    # ---- control ----
    def set_auto(self, auto: bool) -> None:
        """Manual stops every send at once, ramps included. Back to Automatic re-discovers what is playing."""
        if auto == self.auto:
            return
        self.auto = auto
        self._sched, self._job, self.state, self._preview_armed = [], None, State.IDLE, False
        self._revive, self._landing = [], None
        self.foreign = None
        if not auto:
            self._queued = None  # the DJ took over: the song chosen as next is forgotten
            # a start() not begun yet (VirtualDJ silent) must not pause the DJ's music when Automatic comes back
            self._restart, self._chosen, self._first_cue = False, False, CueRef("start_cue")
        self.log("Modalità automatica" if auto else "Modalità manuale: BrainDJ non invia più nulla")

    def set_preview(self, index: int | None) -> None:
        """Loop the transition of setlist entry `index` (None = stop). Another entry restarts the setlist from it."""
        self.preview, self._preview_armed = index is not None, False
        if index is None:
            self.log("Preview disattivata: la scaletta prosegue")
            return
        self.log(f"Preview della transizione del brano n. {index + 1}")
        if index != self.index or self.state is State.IDLE:
            self.start(index)

    def start(self, index: int, from_song_start: bool = False) -> None:
        """Play button: go Automatic and start the setlist at `index`; whatever is playing is paused first.
        `from_song_start`: that first song begins at 0:00 instead of its start cue."""
        self._first_cue = CueRef("start_cue", 0 if from_song_start else None)
        self.auto = True
        self._restart = True
        self._sched, self._job, self.alarm, self.state, self.foreign = [], None, None, State.IDLE, None
        self._chosen, self._queued, self._failed, self._revive = True, None, set(), []
        self._landing = None  # a preview just stopped was still seeking: its target means nothing for this song
        self.index = min(max(index, 0), max(len(self.session.setlist) - 1, 0))
        self.log(f"Avvio della scaletta dal brano n. {self.index + 1}")

    def play_next(self, entry: Entry) -> None:
        """A song is on air: `entry` comes after it, mixed at its usual mix point; then the setlist goes on from it."""
        row = next(i for i, x in enumerate(self.session.setlist) if x is entry)
        on_air = [n for n, d in self.decks.items() if d.playing and self.identify(n, row)[0] == row]
        if on_air:  # the chosen song is the one playing: it is not its own next song, the setlist goes on from it
            self.index, self.cur_deck, self.foreign, self._queued = row, on_air[0], None, None
            self.log(f"Il brano scelto (n. {row + 1}) è già in onda: la scaletta prosegue da qui")
        else:
            self._queued = entry
            self.log(f"Prossimo brano scelto: n. {row + 1}")
        if self.auto:
            self.on_setlist_changed()  # a different song preloaded: drop it, the free deck gets the chosen one
        else:
            self.set_auto(True)

    @property
    def starting(self) -> bool:
        """Automatic is beginning the setlist: pausing what plays or loading the first song."""
        return self.auto and self.state is State.IDLE and (self._restart or self._job is not None)

    @property
    def late(self) -> bool:
        """The transition should have started, but the next song is not ready yet."""
        return self.state is not State.TRANSITION and self._missed is not None and self._missed == self.index

    def _inaudible(self, n: int) -> bool:
        return self.xf is not None and (self.xf >= 100 - SILENT_XF_PCT if n == 1 else self.xf <= SILENT_XF_PCT)

    def clear_alarm(self) -> None:
        self.alarm = None

    def on_setlist_changed(self) -> None:
        """If the next track or its start cue changed, drop the preloaded/loading one (its deck is not playing).
        An unrelated edit (a song added at the end) must not type the search and load it again."""
        if self.state in (State.PRELOADING, State.READY) and self._preloaded != self._next_key():
            self._job, self.state, self._preview_armed = None, State.PLAYING, False

    def _next_key(self) -> tuple[str, int | None] | None:
        """What the preload puts on the free deck: the next song and the cue it starts from."""
        if (k := self._next()) is None:
            return None
        return self.session.setlist[k].path, self.transition(self.index).incoming_cue.cue_num

    def countdown(self, now: float) -> float | None:
        """Seconds until the next transition starts, or None."""
        if self.state in (State.IDLE, State.TRANSITION) or self._track(self._next()) is None:
            return None
        d = self.decks[self.cur_deck]
        est, start = d.est(now, self._ratio(self.cur_deck)), self._start_at(self.index)
        return None if est is None or start is None else max((start - est) / self._ratio(self.cur_deck), 0.0)

    # ---- telemetry (values already divided by TELEMETRY_SCALE) ----
    def on_sample(self, now: float, deck: int, field: str, value: float) -> None:
        d = self.decks.get(deck)
        if field == "crossfader":
            self.xf = value * 100
        elif field == "length_ms":
            d.length, d.length_t = value / 1000, now
            self._last_slow = now
        elif field == "bpm":
            d.bpm, d.bpm_t = value, now
        elif field == "base_bpm":
            d.base_bpm = value
        elif field == "eq_mid":
            d.eq_mid = value * 100
        elif field == "elapsed_ms":
            self._position(now, deck, d, value / 1000)

    def _position(self, now: float, n: int, d: _Deck, pos: float) -> None:
        self._last_fast = now
        if d.pos is not None:
            est = d.est(now, self._ratio(n))
            if abs(pos - d.pos) < 0.01:
                d.playing = d.moved = False
                d.recent.clear()
            elif abs(pos - est) > config.SEEK_THRESHOLD_S:
                self.log(f"Seek rilevato su Deck {'AB'[n - 1]} ({pos - est:+.1f}s)")
                d.recent.clear()
            else:
                if d.moved and not d.playing:
                    d.since = now
                d.playing, d.moved = d.moved, True
        d.recent.append((pos, now))
        d.seen = d.seen or d.playing or (d.pos is not None and not d.moved)  # play state known: still, or moved twice
        d.pos, d.t = pos, now

    # ---- main loop ----
    def tick(self, now: float) -> list:
        out: list = []
        if self._t0 is None:
            self._t0 = now
        self._mark_played()
        if not self.auto:
            return out
        self._watch_telemetry(now, out)
        if self.state is State.IDLE:
            self._idle(now, out)
        elif self.state is State.TRANSITION:
            self._run_transition(now, out)
        else:
            self._service_job(now, out)
            self._playing(now, out)
        return out

    def _watch_telemetry(self, now, out) -> None:
        last = self._last_fast if self._last_fast is not None else self._t0
        if now - last > config.TELEMETRY_STALE_S and now - self._last_restart > RESTART_TELEMETRY_EVERY_S:
            if self._last_restart < last:  # a new outage, not the next retry of the same one
                self.log("Telemetria assente: la riavvio")
            self._last_restart = now
            out += ["telemetry.fast", "telemetry.slow"]
        elif self.slow_stale(now) and now - self._last_restart > RESTART_TELEMETRY_EVERY_S:
            self.log("Telemetria lenta assente (durata, BPM, crossfader): la riavvio")
            self._last_restart = now
            out.append("telemetry.slow")

    def slow_stale(self, now: float) -> bool:
        """The slow loop is silent: its shortcut got lost, even if the positions still arrive."""
        last = self._last_slow if self._last_slow is not None else self._t0
        return last is not None and now - last > SLOW_STALE_S

    def _idle(self, now, out) -> None:
        if not (self.decks[1].seen and self.decks[2].seen):
            return
        if self._restart:
            self._restart = False
            stop = [f"d{n}.pause" for n in (1, 2) if self.decks[n].playing]
            if stop:
                for n in (1, 2):
                    self.decks[n].playing = False
                out += stop
                self._hold_until = now + RESTART_HOLD_S
                self.log("Avvio della scaletta: metto in pausa i deck in play")
                return
        if now < self._hold_until:
            return
        if self._job:
            self._service_job(now, out)
            return
        playing = [n for n in (1, 2) if self.decks[n].playing]
        if playing:
            self._resync(now, playing, out)
        elif self.session.setlist and not self.alarm:
            self.index = min(max(self.index, 0), len(self.session.setlist) - 1)
            if self.session.setlist[self.index].played and not self._chosen:  # back to Automatic after the last song
                if (k := self.after(self.index)) is None:
                    return
                self.index = k
            self._chosen = False
            self.cur_deck = 1
            track = self._track(self.index)
            if track is None and not self.preview and (k := self.after(self.index)) is not None:
                # at a party a missing song must not mean silence: the next one takes its place
                self._raise(i18n.tr("Brano non trovato nella libreria: {path}. Passo al brano successivo.",
                                    path=self.session.setlist[self.index].path))
                self.index, track = k, self._track(k)
            if track is None:
                self._raise(i18n.tr("Brano non trovato nella libreria: {path}", path=self.session.setlist[self.index].path))
                return
            cue, self._first_cue = self._first_cue, CueRef("start_cue")
            d = self.decks[1]
            out += ["d1.reset", "d1.pitch_reset"]
            fits = {(t.artist, t.title) for t in self._matches(1)}  # another song with the same length and tempo: load
            if now - d.length_t < SLOW_STALE_S and fits == {(track.artist, track.title)}:
                # already there: a load could not be checked, the old copy's length would confirm any song
                self.log(f"Avvio: «{track.title}» è già sul Deck A")
                self._play_first(now, out, 1, track, cue)
                return
            self.log(f"Avvio: carico «{track.title}» sul Deck A")
            out.append(Load(1, track.search_text))
            self._job = _Job(1, track, cue, "start", now, before=d.length)

    def _play_first(self, now, out, deck: int, track: Track, cue: CueRef) -> None:
        out += [self._goto(deck, track, cue), "xf.left" if deck == 1 else "xf.right", f"d{deck}.play"]
        self.state, self._began, self._revive = State.PLAYING, now, [now + s for s in REVIVE_S]

    def _resync(self, now, playing: list[int], out) -> None:
        if any(self.decks[n].length_t < 0 or self.decks[n].bpm is None for n in playing):
            return  # identify needs the slow telemetry (length, tempo)
        if len(playing) == 2:  # two consecutive songs playing: a mix was left half-done, close it
            for o in (1, 2):
                k = self.identify(o, self.index)[0]
                if k is not None and self.identify(3 - o, k + 1)[0] == k + 1:
                    self.index, self.cur_deck, self.foreign = k, o, None
                    self.log(f"Ripresa a metà mix: chiudo la transizione verso il Deck {'AB'[2 - o]}")
                    out.append(f"d{3 - o}.reset")  # filter/EQ/stems the interrupted blocks left on the incoming track
                    self._begin_transition(now, out, [Block("crossfader", {"to": "incoming"}, "over", FINISH_MIX_S)], k + 1)
                    return
        if len(playing) == 2:  # both playing: the deck the crossfader opens toward is the current one
            xf = 50.0 if self.xf is None else self.xf
            deck = 1 if 100 - xf >= xf else 2
        else:
            deck = playing[0]
        self.cur_deck, d = deck, self.decks[deck]
        k, track = self.identify(deck, self.index)
        if k is not None:
            self.index, self.foreign = k, None
            self.log(f"Ripresa: Deck {'AB'[deck - 1]} in onda, brano n. {k + 1} «{track.title}»")
        else:
            # not in the setlist (put on by hand): let it play, then mix into the entry after the last one played
            self.foreign = track or Track("", i18n.tr("Brano fuori libreria"), "", d.length, d.base_bpm or d.bpm, None, (), None)
            k = self._next()
            after = "nessun brano dopo" if k is None else f"alla fine mixo nel brano n. {k + 1}"
            self.log(f"Ripresa: Deck {'AB'[deck - 1]} in onda «{self.foreign.title}», fuori scaletta: {after}")
        self.state = State.PLAYING

    def _service_job(self, now, out) -> None:
        j = self._job
        if j is None:
            return
        d = self.decks[j.deck]
        if d.playing:  # never touch a playing deck: somebody started it by hand
            self._job, self.state = None, (State.PLAYING if j.purpose == "preload" else State.IDLE)
            self.log(f"Deck {'AB'[j.deck - 1]} è in play: caricamento annullato")
        elif d.length_t > j.sent_t and any(t.path == j.track.path for t in self._matches(j.deck)):
            self._job = None
            if j.purpose == "start":
                self._play_first(now, out, j.deck, j.track, j.cue)
            else:
                out.append(self._goto(j.deck, j.track, j.cue))
                self.state = State.READY
            self.log(f"Caricato «{j.track.title}» sul Deck {'AB'[j.deck - 1]}")
        elif (now - j.sent_t > (config.LOAD_TIMEOUT_S if j.step == 0 else NEXT_RESULT_TIMEOUT_S)
              or (d.length_t > j.sent_t and abs(d.length - j.before) > LENGTH_TOLERANCE_S)):  # another song came: no wait
            text = j.track.search_text if j.attempt == 1 else j.track.plain_search_text
            j.before = d.length
            if j.step < min(search_results(text, self.library), MAX_RESULTS) - 1:
                j.step, j.sent_t = j.step + 1, now
                out.append(f"d{j.deck}.load_next")
                self.log(f"Non è «{j.track.title}»: provo il risultato n. {j.step + 1} della ricerca")
            elif j.attempt == 1:
                self.log(f"Brano non confermato dalla telemetria: riprovo «{j.track.title}»")
                out.append(Load(j.deck, j.track.plain_search_text))
                j.sent_t, j.attempt, j.step = now, 2, 0
            else:
                self._job = None
                if j.purpose == "start":
                    self.state = State.IDLE
                    self._raise(i18n.tr("Caricamento fallito: «{title}» sul Deck {deck}", title=j.track.title,
                                        deck="AB"[j.deck - 1]))
                    return
                # at a party a song that cannot be loaded must not end in silence: the next one takes its place
                if (k := self._next()) is not None:
                    self._failed.add(id(self.session.setlist[k]))
                self.state = State.PLAYING
                self._raise(i18n.tr("Caricamento fallito: «{title}» sul Deck {deck}. Passo al brano successivo.",
                                    title=j.track.title, deck="AB"[j.deck - 1]))

    def _raise(self, msg: str) -> None:
        self.alarm = msg
        self.log("ALLARME: " + msg)

    def _playing(self, now, out) -> None:
        nxt = self._track(self._next())
        other = 3 - self.cur_deck
        od = self.decks[other]
        if (self.state is State.PLAYING and nxt and not self._job and od.seen
                and now - self._pause_t > PRELOAD_HOLD_S):
            if not od.playing:
                tr = self.transition(self.index)
                # reset: the new song must not inherit EQ/fx, nor the tempo an earlier sync left on the deck
                out += [f"d{other}.reset", f"d{other}.pitch_reset"]
                self._preloaded = self._next_key()
                if any(t.path == nxt.path for t in self._matches(other)):
                    # already there (a new start cue, a load by hand): typing the search again would only lose time
                    out.append(self._goto(other, nxt, tr.incoming_cue))
                    self.state = State.READY
                    self.log(f"«{nxt.title}» è già sul Deck {'AB'[other - 1]}: lo porto al punto di partenza")
                else:
                    out.append(Load(other, nxt.search_text))
                    self._job = _Job(other, nxt, tr.incoming_cue, "preload", now, before=od.length)
                    self.state = State.PRELOADING
                    self.log(f"Precarico «{nxt.title}» sul Deck {'AB'[other - 1]}")
            elif self._inaudible(other):
                # The old song was left playing by the transition; it is silent now, and VirtualDJ cannot load onto it.
                out.append(f"d{other}.pause")
                self._pause_t = now
                self.log(f"Deck {'AB'[other - 1]} è fuori dal mix: lo fermo per caricare il brano successivo")
        d = self.decks[self.cur_deck]
        if self._revive and now >= self._revive[0]:
            self._revive.pop(0)
            if d.since > self._began:  # it started (and maybe the DJ paused it since): leave it alone
                self._revive = []
            elif not d.playing:  # playing since before: a preview round whose pause has not arrived yet, look again later
                out.append(f"d{self.cur_deck}.play")
                self.log(f"Deck {'AB'[self.cur_deck - 1]} è fermo: lo faccio partire")
        if nxt and self.preview and self.state is State.READY and not self._preview_armed:
            out += self._preview_rewind(now)
            return
        if (nxt and self.state is State.READY and not self.preview and not d.playing and d.length
                and d.pos is not None and d.pos >= d.length - SONG_END_S):
            self.log("Il brano in onda è finito prima del mix: parte subito il prossimo")  # else silence
            self._begin_transition(now, out)
            return
        if not nxt or not d.playing or now < self._hold_until or self._landing_pending(now):
            return
        ratio = self._ratio(self.cur_deck)
        start = self._start_at(self.index)
        if start is None:  # the song on air left the library (a moved file): no mix point, it plays to its end
            return
        est = d.est(now, ratio)
        if est < start - 1:
            self._missed = None
        lead = config.LATENCY_LEAD_S + self._sync_lead(self.transition(self.index).blocks)
        if (start - est) / ratio > lead:
            return
        if self.state is not State.READY:
            if self._missed != self.index:
                self._missed = self.index
                self.log("Mix non avviato: il prossimo brano non è pronto, parte appena è caricato")
            return
        if self._missed == self.index:  # late, like a seek past the start: better than silence at the end of the song
            self.log("Prossimo brano pronto: il mix parte ora, in ritardo")
        self._begin_transition(now, out)

    def _begin_transition(self, now, out, blocks: list[Block] | None = None, to: int | None = None) -> None:
        tr, o = self.transition(self.index), self.cur_deck
        self._to = to if to is not None else self._next()
        self._to_track = self._track(self._to)
        if blocks is None:
            blocks = shown = tr.blocks  # the blocks the editor shows
            a, b = self._bpm_now(), self._to_track and self._to_track.bpm
            if a and b and wants_sync(blocks) and not sync_ok(a, b):  # the user was warned in the editor: sync anyway
                self.log("BPM molto distanti: sync comunque")
        else:
            shown = [None] * len(blocks)  # built here (finishing a mix): nothing in the editor to light up
        # The knobs where VirtualDJ says they are: a ramp starts from there.
        self._levels = {} if self.xf is None else {"xf": self.xf}
        self._levels |= {f"d{n}.eq_mid": d.eq_mid for n, d in self.decks.items() if d.eq_mid is not None}
        self._seeded, self._synced = dict(self._levels), {}
        self._loops = set()
        starts, total = timeline(blocks)
        lead = self._sync_lead(blocks)  # started this early: only play_sync goes now, the rest keeps the chosen point
        # Each block is expanded when it starts, with the levels left by the blocks before it.
        self._sched = sorted(((now + s + (0 if self._is_sync_start(b) else lead), b) for b, s in zip(blocks, starts)),
                             key=lambda x: x[0])  # stable: blocks that start together keep their order
        self._end = t = now + lead + total
        self._spans = [(b, now + s + (0 if self._is_sync_start(u) else lead), u.seconds)
                       for b, u, s in zip(shown, blocks, starts) if b is not None]
        self.state, self._began, self._revive = State.TRANSITION, now, []
        self.log(f"Transizione da Deck {'AB'[o - 1]} ({tr.profile}, {t - now:.1f}s)")
        self._run_transition(now, out)

    def block_activity(self, now: float) -> dict[int, float | None]:
        """Running transition: id(block of the setlist entry) -> progress 0..1 while it acts, 1.0 once done,
        None before it starts. Empty when no transition runs. For the editor's highlight (preview included)."""
        if self.state is not State.TRANSITION:
            return {}
        return {id(b): None if now < t0 else (1.0 if now >= t0 + sec else (now - t0) / sec)
                for b, t0, sec in self._spans}

    def _run_transition(self, now, out) -> None:
        while self._sched and self._sched[0][0] <= now:
            at, item = self._sched.pop(0)
            if not isinstance(item, Block):
                out.append(item)
                if ".loop" in item:
                    (self._loops.discard if item.endswith("_exit") else self._loops.add)(item[:2])
                continue
            if item.type == "melvox":
                n = deck_of(item.params["deck"], self.cur_deck)
                if f"d{n}.eq_mid" not in self._levels and self.decks[n].eq_mid is not None:
                    # a Stem block turned the knob: start where VirtualDJ says it is now
                    # shortcut: read within ~0.2 s of the change; a Mel/Vox ramp right after a Stem block may start from a stale value
                    self._levels[f"d{n}.eq_mid"] = self.decks[n].eq_mid
            if item.type == "pitch":
                n = deck_of(item.params["deck"], self.cur_deck)
                if f"d{n}.pitch" not in self._levels and (pct := self._pitch_now(n, at)) is not None:
                    self._levels[f"d{n}.pitch"] = pct
            self._cut_pitch_ramp(at, item)
            for off, cmd in expand(item, self.cur_deck, self._levels):
                bisect.insort_right(self._sched, (at + off, cmd), key=lambda x: x[0])
        if self._sched or now < self._end:
            return
        if self.preview:
            if now >= self._end + PREVIEW_WAIT_S:
                out += self._preview_rewind(now)
            return
        o = self.cur_deck  # the outgoing deck keeps playing unless the transition has a "pause outgoing" block
        # The incoming track now plays alone: a filter or EQ the blocks left on it would stay for the whole song.
        left = [k for k, v in self._levels.items() if k.startswith(f"d{3 - o}.") and k[3:] != "pitch" and v != 50
                and v != self._seeded.get(k)]  # a knob the blocks did not move stays where the user put it
        out += [f"{k}_50" for k in left]
        if left:
            self.log(f"Fine transizione: filtro/EQ del Deck {'AB'[2 - o]} tornano neutri")
        # A loop left on would hold the incoming song there for good. On the outgoing deck a very short one hardly moves
        # the position: the deck would look stopped, free for the next song.
        out += [f"{d}.loop_exit" for d in sorted(self._loops)]
        self._pause_t = now
        if self._to is None:  # the incoming entry was removed from the setlist during the mix: it plays on anyway
            self.foreign = self._to_track
        else:
            self.foreign, self.index = None, self._to
        if any(x is self._queued for x in self.session.setlist[self.index:self.index + 1]):  # the setlist may be empty now
            self._queued = None
        self.cur_deck = 3 - o
        # not at once: play_sync may still be waiting for its beat
        self._revive = [] if self.decks[self.cur_deck].playing else [now + s for s in REVIVE_S]
        self.state = State.PLAYING
        self.log(f"Transizione finita: ora in onda il brano n. {self.index + 1} sul Deck {'AB'[self.cur_deck - 1]}")

    def _cut_pitch_ramp(self, at: float, b: Block) -> None:
        """Before a pitch or sync block. A steep pitch ramp may outlast its block: its late steps must not spoil what a new block sets."""
        if b.type not in ("pitch", "sync") and not self._is_sync_start(b):
            return
        n = 3 - self.cur_deck if b.type == "play_incoming" else deck_of(b.params["deck"], self.cur_deck)
        key = f"d{n}.pitch"
        t = at + (0.0 if b.timing == "over" else b.seconds)  # when the new block takes over
        late = [x for x in self._sched if isinstance(x[1], str) and x[1].startswith(key) and x[0] >= t]
        self._sched = [x for x in self._sched if x not in late]
        if key in self._levels:
            self._levels[key] -= sum(pitch_step(cmd) for _, cmd in late)
        if b.type != "pitch":
            self._synced[n] = t

    def _pitch_now(self, n: int, at: float) -> float | None:
        """Pitch of deck n (%) at time `at`, when no pitch block of this transition has set it."""
        d, o = self.decks[n], self.decks[3 - n]
        if not d.base_bpm:
            return None
        bpm = d.bpm
        if (t := self._synced.get(n)) is not None and t <= at and d.bpm_t < t + SYNC_SEEN_S:
            # the last sample is older than the sync, which took the tempo of the other deck
            # shortcut: VirtualDJ may pick a multiple of it for songs over 25% apart; read the tempo in the fast loop
            # if a ramp right after such a sync is needed
            pct = self._levels.get(f"d{3 - n}.pitch")
            bpm = o.base_bpm * (1 + pct / 100) if pct is not None and o.base_bpm else o.bpm
        return (bpm / d.base_bpm - 1) * 100 if bpm else None

    def _preview_rewind(self, now) -> list:
        """Preview: incoming deck back to its start cue (paused), outgoing PREVIEW_PREROLL_S before the transition."""
        o, i = self.cur_deck, 3 - self.cur_deck
        cur, nxt, tr = self._track(self.index), self._track(self._next()), self.transition(self.index)
        if cur is None or nxt is None:  # a song left the library: nothing to loop
            self.set_preview(None)
            return []
        preroll = self.session.preview_preroll_s
        target = max(self._start_at(self.index) - preroll, 0.0)
        self._preview_armed, self._missed, self.state = True, None, State.READY
        self._hold_until = now + RESTART_HOLD_S  # telemetry still shows the old position for a moment
        self._landing = (o, target, now + PREVIEW_LAND_TIMEOUT_S)
        self._began, self._revive = now, [now + s for s in REVIVE_S]
        self.xf = 0.0 if o == 1 else 100.0
        self.log(f"Preview: riparto {preroll:.0f}s prima della transizione")
        return [f"d{i}.pause", f"d{i}.reset", f"d{i}.pitch_reset", self._goto(i, nxt, tr.incoming_cue),
                f"d{o}.pause", f"d{o}.reset", "xf.left" if o == 1 else "xf.right", *seek_commands(o, cur, target), f"d{o}.play"]

    def _landing_pending(self, now) -> bool:
        if self._landing is None:
            return False
        n, target, deadline = self._landing
        est = self.decks[n].est(now, self._ratio(n))
        landed = est is not None and abs(est - target) <= PREVIEW_LAND_TOL_S
        if now < deadline and not landed:
            return True
        self._landing = None
        if not landed:
            self._raise(i18n.tr("Preview: il cursore non è arrivato al punto scelto. Controlla che in VirtualDJ sia "
                                "attiva la mappatura BrainDJ aggiornata (Impostazioni → Configurazione guidata)."))
        return False

    # ---- helpers ----
    @staticmethod
    def _is_sync_start(b: Block) -> bool:
        return b.type == "play_incoming" and bool(b.params.get("sync"))

    def _sync_lead(self, blocks: list[Block]) -> float:
        """Seconds to start the transition early so play_sync reaches VirtualDJ before the chosen beat."""
        if not any(self._is_sync_start(b) for b in blocks):
            return 0.0
        bpm = self._bpm_now()
        return SYNC_LEAD_BEATS * 60 / bpm if bpm else 0.0

    def _bpm_now(self) -> float | None:
        """The tempo the outgoing deck plays at (telemetry): an earlier sync may have moved it far from the library's."""
        track = self._track(self.index)
        return self.decks[self.cur_deck].bpm or (track.bpm if track else None)

    def after(self, i: int) -> int | None:
        """The first setlist entry after i that has not been played and can be loaded: the next song."""
        return next((k for k in range(i + 1, len(self.session.setlist))
                     if not self.session.setlist[k].played and id(self.session.setlist[k]) not in self._failed
                     and self.session.setlist[k].path in self.library), None)

    def following(self, i: int) -> int | None:
        """The entry played after entry i (for the UI)."""
        return self._next() if i == self.index else self.after(i)

    def _next(self) -> int | None:
        """The entry that follows the current one (fixed while a transition runs: the incoming one is played by then)."""
        if self.state is State.TRANSITION:
            return self._to
        q = next((i for i, x in enumerate(self.session.setlist) if x is self._queued and x.path in self.library), None)
        return q if q is not None and q != self.index else self.after(self.index)  # never the song on air itself

    def _mark_played(self) -> None:
        """A setlist song on air is played. Its length must be sampled after it started: a song loaded just before
        play still reports the old song's length for a moment. The preview loop plays nothing for real."""
        if self.preview or not self.session.mark_played:
            return
        for n, d in self.decks.items():
            if d.playing and d.length_t > d.since and not self._inaudible(n) and (k := self.identify(n)[0]) is not None:
                self.session.setlist[k].played = True

    def _track(self, i: int | None) -> Track | None:
        if i is None:
            return None
        if self.foreign and i == self.index:
            return self.foreign
        if 0 <= i < len(self.session.setlist):
            return self.library.get(self.session.setlist[i].path)
        return None

    def transition(self, i: int) -> Transition:
        tr = None if self.foreign and i == self.index else self.session.setlist[i].transition
        if tr:
            return tr
        p = default_profile(self.profiles, self.session.default_profile)
        return Transition(CueRef("end_cue"), CueRef("start_cue"), p.id, p.copy_blocks())

    def _ratio(self, n: int) -> float:
        """Playback speed vs the original tempo (for extrapolating the position)."""
        d = self.decks[n]
        if d.bpm and d.base_bpm:
            r = d.bpm / d.base_bpm  # from VirtualDJ itself: right even when the deck holds another song than expected
        else:
            track = self._track(self.index if n == self.cur_deck else self._next())
            r = d.bpm / track.bpm if track and track.bpm and d.bpm else 1.0
        return r if 0.5 < r < 2 else 1.0

    @staticmethod
    def _cue(track: Track, ref: CueRef) -> Cue | None:
        for c in track.cues:
            if c.num == ref.cue_num:
                return c
        if ref.cue_num == 0:  # "Inizio brano": the very start, even when the track has a start cue
            return None
        return track.start_cue if ref.ref == "start_cue" else track.end_cue

    def _goto(self, deck: int, track: Track, ref: CueRef) -> str:
        cue = self._cue(track, ref)
        return f"d{deck}.goto_cue{cue.num}" if cue else f"d{deck}.goto_start"

    def _start_at(self, i: int) -> float | None:
        track = self._track(i)
        return None if track is None else transition_start(track, self.transition(i))

    def position(self, n: int, now: float) -> float | None:
        """Estimated position (s) of deck n."""
        return self.decks[n].est(now, self._ratio(n))

    def _matches(self, n: int) -> list[Track]:
        """Library tracks that fit deck n's telemetry, best first: length to the ms, then the song's own tempo (songs
        of the same length rarely share it). Both ignore pitch and sync. More than one only for copies of a song."""
        d = self.decks[n]
        if d.length <= 0:
            return []

        def miss(t: Track) -> float:
            # never the tempo it plays at: pitch would move it toward another song of the same length
            if d.base_bpm and t.bpm:
                tempo = min(abs(math.log(d.base_bpm / b)) for b in (t.bpm, *t.tempos)) / TEMPO_STEP
            else:  # not analysed by VirtualDJ: still a match, but after a copy whose tempo fits
                tempo = SAME_SONG_MISS / 2
            return tempo + abs(t.length - d.length) / LENGTH_TOLERANCE_S

        scored = sorted((miss(t), t.path, t) for t in self.library.values()
                        if abs(t.length - d.length) <= LENGTH_TOLERANCE_S)
        return [t for m, _, t in scored if m <= scored[0][0] + SAME_SONG_MISS]

    def identify(self, n: int, want: int | None = None) -> tuple[int | None, Track | None]:
        """Setlist index (None when the song is not in the setlist) and library track (None: unknown) on deck n.
        A song listed twice: the entry nearest `want` (default: where deck n is expected)."""
        found = {t.path: t for t in self._matches(n)}
        if want is None:
            want = self.index if n == self.cur_deck else self._next()
            want = self.index + 1 if want is None else want
        hits = [i for i, e in enumerate(self.session.setlist) if e.path in found]
        if hits:
            i = min(hits, key=lambda i: abs(i - want))
            return i, found[self.session.setlist[i].path]
        return None, next(iter(found.values()), None)
