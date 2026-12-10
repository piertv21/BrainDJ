"""Built-in transition profiles: templates of blocks copied into a transition (no Qt)."""
from dataclasses import dataclass

from .blocks import Block, duration

CUSTOM = "custom"


def _b(type, timing="after", seconds=0.0, **params) -> Block:
    return Block(type, params, timing, seconds)


def _xf(to, timing="after", seconds=0.0):
    return _b("crossfader", timing, seconds, to=to)


def _eq(deck, pct, timing="after", seconds=0.0, band="low"):
    return _b("eq", timing, seconds, deck=deck, band=band, pct=pct)


@dataclass(frozen=True)
class Profile:
    id: str
    label: str
    blocks: tuple[Block, ...]

    def copy_blocks(self) -> list[Block]:
        return [Block(b.type, dict(b.params), b.timing, b.seconds) for b in self.blocks]

    @property
    def duration_s(self) -> float:
        return duration(list(self.blocks))


_PLAY = _b("play_incoming", sync=True)

BUILTIN = {p.id: p for p in (
    Profile("classic_mix", "Classic Mix", (
        _xf("outgoing"), _eq("incoming", 0), _PLAY,
        _xf("center", "over", 3), _eq("outgoing", 0, "over", 1.5), _eq("incoming", 50, "over", 1.5),
        _xf("incoming", "over", 2))),
    Profile("bass_swap", "Bass Swap", (
        _xf("outgoing"), _eq("incoming", 0), _PLAY, _xf("center"),
        _b("bass_swap", seconds=8), _xf("incoming", "over", 4))),
    Profile("quick_mix", "Quick Mix", (_xf("outgoing"), _PLAY, _xf("incoming", "over", 2))),
    Profile("filter_mix", "Filter Mix", (
        _xf("outgoing"), _b("filter", deck="incoming", pct=20), _PLAY,
        _xf("center", "over", 2), _b("filter", "over", 4, deck="incoming", pct=50),
        _xf("incoming", "over", 2))),
    Profile("drop_mix", "Drop Mix", (_xf("outgoing"), _b("play_incoming", sync=False), _xf("incoming"))),
    Profile("vocal_mix", "Vocal Mix", (
        _xf("outgoing"), _b("stems", deck="outgoing", mode="instrumental"),
        _b("stems", deck="incoming", mode="vocal_only"), _PLAY, _xf("center", "over", 4),
        _b("stems", deck="incoming", mode="reset"), _xf("incoming", "over", 4))),
    Profile("echo_out", "Echo Out", (
        _xf("outgoing"), _PLAY, _b("effect", deck="outgoing", effect="echo_out", on=True),
        _xf("incoming", seconds=2))),
)}
