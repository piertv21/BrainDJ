"""Transition blocks: types, Italian labels and expansion into VirtualDJ command names (no Qt).

Blocks run in sequence. "after" = wait `seconds`, then act instantly. "over" = ramp for `seconds`
(rampable types only). A block with `with_prev` starts together with the previous one (e.g. crossfader and filter
ramps at once); the next sequential block waits for the longest of the group. Decks are relative ("outgoing"/"incoming") and resolved with the outgoing deck number.

`levels` is the engine's view of the knobs (keys "xf", "d1.eq_mid", "d2.filter", "d1.pitch", values in %).
`expand` reads the ramp start from it and writes the new target back; missing keys use DEFAULT_LEVEL.
"""
from dataclasses import dataclass, field, replace

from .i18n import tr
from .vdj.shortcuts import SWEEP_GROUP

STEP = {"xf": 5.0, "melvox": 5.0, "filter": 5.0, "pitch": 0.2}
PITCH_COARSE = 1.0  # d1.pitch_up1/down1: a jump to +15% is 15 + 4 presses, not 75
PITCH_MAX_RATE = 10.0  # presses per second of a pitch ramp (a press takes ~60 ms, and the other blocks need room):
# a steeper ramp uses the 1% steps, and lasts longer than asked if even those are too many
DEFAULT_LEVEL = 50.0
STEMS_MODES = {"vocal_only": "stems_vocal", "instrumental": "stems_instru", "reset": "stems_reset"}
# With the mixer EQ in Stems mode, low = Kick and high = HiHat: BrainDJ never touches them.
# Bass and treble go through the filter instead: below 50% = more bass (low-pass), above 50% = more treble.
# Mel/Vox = VirtualDJ's MEL/VOX knob (eq_mid), driven like the filter: 50% = normal, 100% = vocals, 0% = melody.
STEMS_LABEL = {"vocal_only": "solo voce", "instrumental": "strumentale", "reset": "ripristina"}
REMOVED = {"eq"}  # block types dropped from saved transitions (an unknown type still means a corrupt file)
BASS_CUT_FILTER = 75.0  # filter % that takes the bass away (old bass swap, "no bass" stems and "Cassa 0%" blocks)


@dataclass(frozen=True)
class BlockDef:
    label: str  # Italian (translated by the UI with tr), for the add-block menu
    category: str  # UI color group: "mix", "eq" or "fx"
    rampable: bool = False


BLOCKS = {
    "crossfader": BlockDef("Crossfader", "mix", True),
    "play_incoming": BlockDef("Avvia entrante", "mix"),
    "pause_outgoing": BlockDef("Pausa uscente", "mix"),
    "sync": BlockDef("Sync BPM", "mix"),
    "melvox": BlockDef("Mel/Vox", "eq", True),
    "filter": BlockDef("Filtro", "eq", True),
    "stems": BlockDef("Stem", "fx"),
    "effect": BlockDef("Effetto", "fx"),
    "sweep": BlockDef("Sweep FX", "fx"),  # a sample of VirtualDJ's sampler, on no deck
    "loop": BlockDef("Loop", "fx"),
    "key": BlockDef("Key", "fx"),
    "pitch": BlockDef("Pitch", "fx", True),
    "wait": BlockDef("Attendi", "mix"),  # does nothing for `seconds`: a ramp that starts after a pause
}


@dataclass
class Block:
    type: str
    params: dict = field(default_factory=dict)
    timing: str = "after"  # "after" | "over"
    seconds: float = 0.0
    with_prev: bool = False  # starts together with the previous block instead of after it

    def copy(self) -> "Block":
        return replace(self, params=dict(self.params))

    def __post_init__(self):
        if self.type not in BLOCKS:
            raise ValueError(f"unknown block type {self.type!r}")
        if self.timing not in ("after", "over"):
            raise ValueError(f"unknown timing {self.timing!r}")
        if self.timing == "over" and not BLOCKS[self.type].rampable:
            raise ValueError(f"block {self.type!r} cannot ramp")
        if self.seconds < 0:
            raise ValueError("negative seconds")
        if self.type == "stems" and self.params.get("mode") == "no_bass":  # removed preset: the filter cuts the bass
            self.type, self.params = "filter", {"deck": self.params.get("deck", "outgoing"), "pct": BASS_CUT_FILTER}


def upgrade(items: list[dict]) -> list[dict]:
    """Saved blocks of removed types, rewritten before they are built: a bass swap is the outgoing filter cutting the
    bass and the incoming one opening, together. The old EQ blocks are dropped."""
    out = []
    for d in items:
        if d.get("type") != "bass_swap":
            if d.get("type") not in REMOVED:
                out.append(d)
            continue
        t = d.get("seconds", 0.0)
        out += [{"type": "filter", "params": {"deck": "outgoing", "pct": BASS_CUT_FILTER}, "seconds": t,
                 "with_prev": d.get("with_prev", False)},
                {"type": "filter", "params": {"deck": "incoming", "pct": 50}, "seconds": t, "with_prev": True}]
    return out


def timeline(blocks: list[Block]) -> tuple[list[float], float]:
    """(start offset of each block, total duration)."""
    starts, group, end = [], 0.0, 0.0
    for i, b in enumerate(blocks):
        if not (b.with_prev and i):
            group = end
        starts.append(group)
        end = max(end, group + b.seconds)
    return starts, end


def duration(blocks: list[Block]) -> float:
    return timeline(blocks)[1]


def deck_of(spec: str, out_deck: int) -> int:
    return out_deck if spec == "outgoing" else 3 - out_deck


def _letter(spec: str, out_deck: int) -> str:
    return "AB"[deck_of(spec, out_deck) - 1]


def _level(kind, key, anchors, up, down, target, b: Block, levels) -> list[tuple[float, str]]:
    """Commands to move `key` to `target`: steps from the current level when ramping, else anchor + steps."""
    step = STEP[kind]
    target = min(max(float(target), 0.0), 100.0)
    start = levels.get(key, DEFAULT_LEVEL)
    levels[key] = target
    if b.timing == "over":
        ref, anchor = start, []
    else:
        a = min(anchors, key=lambda v: abs(v - target))
        ref, anchor = a, [anchors[a]]
    n = round(abs(target - ref) / step)
    cmds = anchor + [up if target > ref else down] * n
    if b.timing == "over":
        return [(b.seconds * (i + 1) / n, c) for i, c in enumerate(cmds)]
    return [(b.seconds, c) for c in cmds]


def _pitch_ramp(n: int, target: float, b: Block, levels) -> list[tuple[float, str]]:
    """Pitch of deck n to `target` % from where it is; the original tempo ends with the exact command."""
    delta = target - levels.get(f"d{n}.pitch", 0.0)
    levels[f"d{n}.pitch"] = target
    way, size = "up" if delta > 0 else "down", abs(delta)
    coarse = int(size // PITCH_COARSE) if size / STEP["pitch"] > PITCH_MAX_RATE * b.seconds else 0
    fine = round((size - coarse * PITCH_COARSE) / STEP["pitch"])
    cmds = [f"d{n}.pitch_{way}1"] * coarse + [f"d{n}.pitch_{way}"] * fine
    if not target:
        cmds.append(f"d{n}.pitch_reset")
    seconds = max(b.seconds, len(cmds) / PITCH_MAX_RATE)
    return [(seconds * (i + 1) / len(cmds), c) for i, c in enumerate(cmds)]


def pitch_step(cmd: str) -> float:
    """How much a "dN.pitch_..." command moves the pitch, in % (0 for the reset)."""
    size = PITCH_COARSE if cmd.endswith("1") else STEP["pitch"]
    return size if "_up" in cmd else -size if "_down" in cmd else 0.0


def expand(b: Block, out_deck: int, levels: dict) -> list[tuple[float, str]]:
    """(offset in seconds from the block start, command name) pairs."""
    p, t = b.params, b.seconds
    if b.type == "wait":
        return []
    if b.type == "crossfader":
        to = p["to"]
        pct = {"center": 50, "outgoing": 0 if out_deck == 1 else 100,
               "incoming": 100 if out_deck == 1 else 0}.get(to, to) if isinstance(to, str) else to
        return _level("xf", "xf", {0: "xf.left", 50: "xf.center", 100: "xf.right"}, "xf.up", "xf.down",
                      pct, b, levels)
    if b.type == "play_incoming":
        i = 3 - out_deck
        if p.get("sync"):
            levels.pop(f"d{i}.pitch", None)  # sync moves the pitch: where to is read back
        # play_sync only starts on the beat; the tempo is matched by sync
        return [(t, f"d{i}.sync"), (t, f"d{i}.play_sync")] if p.get("sync") else [(t, f"d{i}.play")]
    if b.type == "pause_outgoing":
        return [(t, f"d{out_deck}.pause")]
    if b.type == "sync":
        n = deck_of(p["deck"], out_deck)
        levels.pop(f"d{n}.pitch", None)
        return [(t, f"d{n}.sync")]
    if b.type in ("melvox", "filter", "pitch"):
        n = deck_of(p["deck"], out_deck)
        if b.type == "melvox":
            return _level("melvox", f"d{n}.eq_mid", {v: f"d{n}.eq_mid_{v}" for v in (0, 25, 50, 75, 100)},
                          f"d{n}.eq_mid_up", f"d{n}.eq_mid_down", p["pct"], b, levels)
        if b.type == "filter":
            return _level("filter", f"d{n}.filter", {v: f"d{n}.filter_{v}" for v in (25, 50, 75)}, f"d{n}.filter_up",
                          f"d{n}.filter_down", p["pct"], b, levels)
        target = 0.0 if p.get("reset") else float(p.get("pct") or 0.0)
        if b.timing == "over":
            return _pitch_ramp(n, target, b, levels)
        if p.get("reset") or p.get("pct") is None:
            levels[f"d{n}.pitch"] = 0.0
            return [(t, f"d{n}.pitch_reset")]
        levels[f"d{n}.pitch"] = target
        sign = "up" if target > 0 else "down"
        coarse = int(abs(target) // PITCH_COARSE + 1e-9)
        fine = round((abs(target) - coarse * PITCH_COARSE) / STEP["pitch"])
        cmds = [f"d{n}.pitch_reset"] + [f"d{n}.pitch_{sign}1"] * coarse + [f"d{n}.pitch_{sign}"] * fine
        return [(t, c) for c in cmds]
    if b.type == "sweep":
        if not p.get("on", True):
            return [(t, "sweep.stop")]
        group, k = divmod(p["fx"] - 1, SWEEP_GROUP)
        return [(t, f"sweep.group{group}"), (t, f"sweep.play{k}")]
    n = deck_of(p["deck"], out_deck)
    if b.type == "stems":
        levels.pop(f"d{n}.eq_mid", None)  # VirtualDJ turns the MEL/VOX knob with the stems: where to is read back
        return [(t, f"d{n}.{STEMS_MODES[p['mode']]}")]
    if b.type == "effect":
        return [(t, f"d{n}.fx_{p['effect']}" if p.get("on", True) else f"d{n}.fx_off")]
    if b.type == "loop":
        return [(t, f"d{n}.loop_exit" if p["size"] == "exit" else f"d{n}.loop{p['size']}")]
    if b.type == "key":
        return [(t, f"d{n}.key_{p['action']}")]
    raise ValueError(b.type)


def describe(b: Block, out_deck: int) -> str:
    """Label with resolved deck letters, e.g. "Pausa deck A", in the UI language."""
    p, o, i = b.params, "AB"[out_deck - 1], "AB"[2 - out_deck]
    d = _letter(p["deck"], out_deck) if "deck" in p else ""
    if b.type == "wait":
        return tr("Attendi {seconds:g} s", seconds=b.seconds)
    if b.type == "crossfader":
        to = p["to"]
        if not isinstance(to, str):
            return tr("Crossfader al {pct:g}%", pct=to)
        return {"center": tr("Crossfader al centro"), "outgoing": tr("Crossfader verso il deck {deck}", deck=o),
                "incoming": tr("Crossfader verso il deck {deck}", deck=i)}[to]
    if b.type == "play_incoming":
        return tr("Avvia deck {deck} in sync", deck=i) if p.get("sync") else tr("Avvia deck {deck}", deck=i)
    if b.type == "pause_outgoing":
        return tr("Pausa deck {deck}", deck=o)
    if b.type == "melvox":
        v = p["pct"] - 50
        if not v:
            return tr("Mel/Vox deck {deck} normale", deck=d)
        return (tr("Mel/Vox deck {deck} {v:+g} (più voce)", deck=d, v=v) if v > 0
                else tr("Mel/Vox deck {deck} {v:+g} (più melodia)", deck=d, v=v))
    if b.type == "filter":
        v = p["pct"] - 50
        if not v:
            return tr("Filtro deck {deck} neutro", deck=d)
        return (tr("Filtro deck {deck} {v:+g} (più alti)", deck=d, v=v) if v > 0
                else tr("Filtro deck {deck} {v:+g} (più bassi)", deck=d, v=v))
    if b.type == "pitch":
        if p.get("reset") or not p.get("pct"):
            return tr("Pitch deck {deck} originale", deck=d)
        return f"Pitch deck {d} {p['pct']:+g}%"
    if b.type == "stems":
        return f"Stem deck {d}: {tr(STEMS_LABEL[p['mode']])}"
    if b.type == "effect":
        return tr("Effetto {effect} deck {deck} {state}", effect=p["effect"], deck=d,
                  state="on" if p.get("on", True) else "off")
    if b.type == "sweep":
        return f"Sweep FX {p['fx']:02} on" if p.get("on", True) else "Sweep FX off"
    if b.type == "loop":
        return f"Loop deck {d}: {tr('disattiva') if p['size'] == 'exit' else p['size']}"
    if b.type == "key":
        return f"Key deck {d}: {({'up': '+1', 'down': '-1'}).get(p['action']) or tr('originale')}"
    return f"{tr(BLOCKS[b.type].label)} deck {d}"
