"""Transition blocks: types, Italian labels and expansion into VirtualDJ command names (no Qt).

Blocks run in sequence. "after" = wait `seconds`, then act instantly. "over" = ramp for `seconds`
(rampable types only). A block with `with_prev` starts together with the previous one (e.g. crossfader and filter
ramps at once); the next sequential block waits for the longest of the group. Decks are relative ("outgoing"/"incoming") and resolved with the outgoing deck number.

`levels` is the engine's view of the knobs (keys "xf", "d1.eq_mid", "d2.filter", "d1.pitch", values in %).
`expand` reads the ramp start from it and writes the new target back; missing keys use DEFAULT_LEVEL.
"""
from dataclasses import dataclass, field, replace

from .i18n import tr

STEP = {"xf": 5.0, "eq": 5.0, "filter": 5.0, "pitch": 0.2}
PITCH_COARSE = 1.0  # d1.pitch_up1/down1: a jump to +15% is 15 + 4 presses, not 75
DEFAULT_LEVEL = {"xf": 50.0, "eq": 50.0, "filter": 50.0, "pitch": 0.0}
STEMS_MODES = {"vocal_only": "stems_vocal", "instrumental": "stems_instru", "reset": "stems_reset"}
# Vox/Mel = VirtualDJ's MEL/VOX knob, driven through the Vocal and Instru stems: 50% = normal, 100% = that one alone.
BANDS = ("vocal", "melody")
ISOLATE = {"vocal": "melody", "melody": "vocal"}  # 100% of one = solo, so the other goes to 0%
# With the mixer EQ in Stems mode, low = Kick and high = HiHat: BrainDJ never touches them.
# Bass and treble go through the filter instead: below 50% = more bass (low-pass), above 50% = more treble.
BAND_LABEL = {"vocal": "Vox (100% = solo voce)", "melody": "Mel (100% = solo melodia)"}
STEMS_LABEL = {"vocal_only": "solo voce", "instrumental": "strumentale", "reset": "ripristina"}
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
    "eq": BlockDef("EQ", "eq", True),
    "filter": BlockDef("Filtro", "eq", True),
    "stems": BlockDef("Stem", "fx"),
    "effect": BlockDef("Effetto", "fx"),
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
        if self.type == "eq" and self.params.get("band") in ("low", "high"):
            # Saved before Cassa/HiHat were banned: the filter does the job (bass cut = above 50%, treble cut = below).
            cut = (50 - float(self.params.get("pct", 50))) / 2
            pct = 50 + cut if self.params["band"] == "low" else 50 - cut
            self.type, self.params = "filter", {"deck": self.params.get("deck", "outgoing"), "pct": pct}
        if self.type == "eq" and self.params.get("band") == "mid":  # the old MEL/VOX knob band: Vox at the same level
            self.params = {**self.params, "band": "vocal"}
        if self.type == "stems" and self.params.get("mode") == "no_bass":  # removed preset: the filter cuts the bass
            self.type, self.params = "filter", {"deck": self.params.get("deck", "outgoing"), "pct": BASS_CUT_FILTER}


def upgrade(items: list[dict]) -> list[dict]:
    """Saved blocks of removed types, rewritten before they are built: a bass swap is the outgoing filter cutting the
    bass and the incoming one opening, together."""
    out = []
    for d in items:
        if d.get("type") != "bass_swap":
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


def _deck(spec: str, out_deck: int) -> int:
    return out_deck if spec == "outgoing" else 3 - out_deck


def _letter(spec: str, out_deck: int) -> str:
    return "AB"[_deck(spec, out_deck) - 1]


def _level(kind, key, anchors, up, down, target, b: Block, levels) -> list[tuple[float, str]]:
    """Commands to move `key` to `target`: steps from the current level when ramping, else anchor + steps."""
    step = STEP[kind]
    target = min(max(float(target), 0.0), 100.0) if kind != "pitch" else float(target)
    start = levels.get(key, DEFAULT_LEVEL[kind])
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
        # play_sync only starts on the beat; the tempo is matched by sync
        return [(t, f"d{i}.sync"), (t, f"d{i}.play_sync")] if p.get("sync") else [(t, f"d{i}.play")]
    if b.type == "pause_outgoing":
        return [(t, f"d{out_deck}.pause")]
    if b.type == "sync":
        return [(t, f"d{_deck(p['deck'], out_deck)}.sync")]
    if b.type in ("eq", "filter", "pitch"):
        n = _deck(p["deck"], out_deck)
        if b.type == "eq":
            def band_cmds(band, pct):
                return _level("eq", f"d{n}.eq_{band}", {0: f"d{n}.eq_{band}_0", 50: f"d{n}.eq_{band}_50"},
                              f"d{n}.eq_{band}_up", f"d{n}.eq_{band}_down", pct, b, levels)
            band = p["band"]
            out = band_cmds(band, p["pct"])
            if band in ISOLATE:  # one stem alone barely moves the MEL/VOX knob: move the other stem the opposite way
                out = sorted(out + band_cmds(ISOLATE[band], 100 - p["pct"]), key=lambda c: c[0])
            return out
        if b.type == "filter":
            return _level("filter", f"d{n}.filter", {50: f"d{n}.filter_50"}, f"d{n}.filter_up",
                          f"d{n}.filter_down", p["pct"], b, levels)
        if p.get("reset") or p.get("pct") is None:
            levels[f"d{n}.pitch"] = 0.0
            return [(t, f"d{n}.pitch_reset")]
        if b.timing == "over":
            return _level("pitch", f"d{n}.pitch", {0: f"d{n}.pitch_reset"}, f"d{n}.pitch_up",
                          f"d{n}.pitch_down", p["pct"], b, levels)
        target = levels[f"d{n}.pitch"] = float(p["pct"])
        sign = "up" if target > 0 else "down"
        coarse = int(abs(target) // PITCH_COARSE + 1e-9)
        fine = round((abs(target) - coarse * PITCH_COARSE) / STEP["pitch"])
        cmds = [f"d{n}.pitch_reset"] + [f"d{n}.pitch_{sign}1"] * coarse + [f"d{n}.pitch_{sign}"] * fine
        return [(t, c) for c in cmds]
    n = _deck(p["deck"], out_deck)
    if b.type == "stems":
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
    if b.type == "eq":
        return tr("EQ {band} deck {deck} al {pct:g}%", band=tr(BAND_LABEL[p["band"]]), deck=d, pct=p["pct"])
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
    if b.type == "loop":
        return f"Loop deck {d}: {tr('esci') if p['size'] == 'exit' else p['size']}"
    if b.type == "key":
        return f"Key deck {d}: {({'up': '+1', 'down': '-1'}).get(p['action']) or tr('originale')}"
    return f"{tr(BLOCKS[b.type].label)} deck {d}"
