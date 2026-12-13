"""Session data (setlist, transitions, settings) and its JSON form (no Qt)."""
from dataclasses import asdict, dataclass, field, fields

from . import config
from .blocks import Block, duration, upgrade
from .profiles import CUSTOM

VERSION = 1


def _make(cls, d: dict):
    names = {f.name for f in fields(cls)}
    return cls(**{k: v for k, v in d.items() if k in names})


@dataclass
class CueRef:
    """A cue of a track. At load time the cue wins; `start_at_s` is only a readable fallback."""
    ref: str = "end_cue"  # "end_cue" | "start_cue"
    cue_num: int | None = None  # None = automatic (`ref`), 0 = start of the song (incoming) / its end (transition start)
    offset_s: float = 0.0
    start_at_s: float | None = None


@dataclass
class Transition:
    """Belongs to the outgoing track."""
    start: CueRef = field(default_factory=CueRef)
    incoming_cue: CueRef = field(default_factory=lambda: CueRef("start_cue"))
    profile: str = CUSTOM
    blocks: list[Block] = field(default_factory=list)

    @property
    def duration_s(self) -> float:
        return duration(self.blocks)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["duration_s"] = self.duration_s
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Transition":
        return cls(_make(CueRef, d["start"]), _make(CueRef, d["incoming_cue"]), d.get("profile", CUSTOM),
                   [_make(Block, b) for b in upgrade(d["blocks"])])


@dataclass
class Entry:
    path: str
    transition: Transition | None = None  # None for the last track
    played: bool = field(default=False, compare=False)  # went on air in this run of BrainDJ: skipped, never saved

    def to_dict(self) -> dict:
        return {"path": self.path, "transition": self.transition.to_dict() if self.transition else None}

    @classmethod
    def from_dict(cls, d: dict) -> "Entry":
        t = d.get("transition")
        return cls(d["path"], Transition.from_dict(t) if t else None)


@dataclass
class Session:
    auto_mode: bool = False
    theme: str = "dark"
    default_profile: str = "classic_mix"
    preview_preroll_s: float = 8.0  # preview: the outgoing track restarts this long before the transition
    key_delays: tuple[int, int] = (config.AHK_KEY_DELAY_MS, config.AHK_PRESS_MS)  # AutoHotkey (delay, press) ms, per PC
    on_top: bool = True  # the window stays over VirtualDJ while the user works there
    starter_profiles: bool = False  # the starter profiles were added to the user's (once: deleted ones stay deleted)
    mark_played: bool = True  # songs that went on air are marked played (darkened, skipped) until BrainDJ restarts
    language: str = "system"  # i18n.LANGUAGES: system = Italian on an Italian Windows, English otherwise
    layout: dict[str, str] = field(default_factory=dict)  # card sizes: splitter name -> QSplitter state (base64)
    index: int = 0  # current entry
    deck: int = 1  # deck the current entry plays on
    setlist: list[Entry] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"version": VERSION,
                "settings": {"auto_mode": self.auto_mode, "theme": self.theme,
                             "default_profile": self.default_profile, "preview_preroll_s": self.preview_preroll_s,
                             "key_delays": list(self.key_delays), "on_top": self.on_top, "mark_played": self.mark_played,
                             "starter_profiles": self.starter_profiles,
                             "language": self.language,
                             "layout": self.layout},
                "current": {"index": self.index, "deck": self.deck},
                "setlist": [e.to_dict() for e in self.setlist]}

    @classmethod
    def from_dict(cls, d: dict) -> "Session":
        if d.get("version") != VERSION:
            raise ValueError(f"unsupported session version {d.get('version')!r}")
        settings = dict(d["settings"])
        if "key_delays" in settings:
            settings["key_delays"] = tuple(int(v) for v in settings["key_delays"])
        # _make: a setting a newer BrainDJ added is skipped, not a reason to back up and empty the session
        return _make(cls, {**settings, **d["current"], "setlist": [Entry.from_dict(e) for e in d["setlist"]]})
