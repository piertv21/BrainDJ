"""Transition profiles: templates of blocks copied into a transition (no Qt). All of them belong to the user (renamed,
edited, deleted at will); STARTER is the set every user gets once, the first time this version starts."""
from dataclasses import dataclass

from .blocks import BASS_CUT_FILTER, Block, duration

CUSTOM = "custom"


def _b(type, timing="after", seconds=0.0, **params) -> Block:
    return Block(type, params, timing, seconds)


def _xf(to, timing="after", seconds=0.0):
    return _b("crossfader", timing, seconds, to=to)


def _no_bass(deck, timing="after", seconds=0.0):
    return _b("filter", timing, seconds, deck=deck, pct=BASS_CUT_FILTER)


def _flat(deck, timing="after", seconds=0.0):
    return _b("filter", timing, seconds, deck=deck, pct=50)


@dataclass(frozen=True)
class Profile:
    id: str
    label: str
    blocks: tuple[Block, ...]

    def copy_blocks(self) -> list[Block]:
        return [b.copy() for b in self.blocks]

    @property
    def duration_s(self) -> float:
        return duration(list(self.blocks))


_PLAY = _b("play_incoming", sync=True)

STARTER = {p.id: p for p in (
    Profile("classic_mix", "Classic Mix", (
        _xf("outgoing"), _no_bass("incoming"), _PLAY,
        _xf("center", "over", 3), _no_bass("outgoing", "over", 1.5), _flat("incoming", "over", 1.5),
        _xf("incoming", "over", 2))),
    Profile("bass_swap", "Bass Swap", (
        _xf("outgoing"), _no_bass("incoming"), _PLAY, _xf("center"),
        _no_bass("outgoing", seconds=8), Block("filter", {"deck": "incoming", "pct": 50}, seconds=8, with_prev=True),
        _xf("incoming", "over", 4))),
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

FALLBACK = Profile(CUSTOM, "Personalizzata", STARTER["quick_mix"].blocks)  # every profile was deleted


def default_profile(profiles: dict[str, Profile], pid: str) -> Profile:
    """The profile for songs without a transition: the chosen one, else the first one left, else a plain quick mix."""
    return profiles.get(pid) or next(iter(profiles.values()), FALLBACK)
