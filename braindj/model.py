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
    """A cue of a track. `start_at_s` is only written, to make the file readable: the cue decides."""
    ref: str = "end_cue"  # "end_cue" | "start_cue"
    cue_num: int | None = None  # None = automatic (`ref`), 0 = start of the song (incoming) / its end (transition start)
    offset_s: float = 0.0
    start_at_s: float | None = None


@dataclass
class Transition:
    """Belongs to the outgoing track."""
    start: CueRef = field(default_factory=CueRef)
    incoming_cue: CueRef = field(default_factory=lambda: CueRef("start_cue"))
    profile: str = CUSTOM  # the pill in use: a profile id or CUSTOM
    blocks: list[Block] = field(default_factory=list)  # what plays: the saved version, or the unsaved edits
    custom: list[Block] | None = None  # this song's own saved transition (kept while a profile is in use)
    custom_name: str = ""

    def __post_init__(self):
        if self.profile == CUSTOM and self.custom is None:  # old files, recordings: their blocks are the custom one
            self.custom = [b.copy() for b in self.blocks]

    def saved_blocks(self, profiles: dict) -> list[Block] | None:
        """The saved version of the pill in use (None: its profile is gone)."""
        if self.profile == CUSTOM:
            return self.custom
        p = profiles.get(self.profile)
        return list(p.blocks) if p else None

    def dirty(self, profiles: dict) -> bool:
        saved = self.saved_blocks(profiles)
        return saved is not None and self.blocks != saved

    @property
    def duration_s(self) -> float:
        return duration(self.blocks)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["duration_s"] = self.duration_s
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Transition":
        custom = d.get("custom")
        return cls(_make(CueRef, d["start"]), _make(CueRef, d["incoming_cue"]), d.get("profile", CUSTOM),
                   [_make(Block, b) for b in upgrade(d["blocks"])],
                   None if custom is None else [_make(Block, b) for b in upgrade(custom)], d.get("custom_name", ""))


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
    preview_confirm: bool = True  # ask before a preview interrupts a song on air
    key_delays: tuple[int, int] = (config.AHK_KEY_DELAY_MS, config.AHK_PRESS_MS)  # AutoHotkey (delay, press) ms, per PC
    on_top: bool = True  # the window stays over VirtualDJ while the user works there
    starter_profiles: bool = False  # the starter profiles were added to the user's (once: deleted ones stay deleted)
    mark_played: bool = True  # songs that went on air are marked played (darkened, skipped) until BrainDJ restarts
    language: str = "system"  # i18n.LANGUAGES: system = Italian on an Italian Windows, English otherwise
    layout: dict[str, str] = field(default_factory=dict)  # splitter name -> QSplitter state (base64), folded cards, setlist column widths
    index: int = 0  # current entry
    deck: int = 1  # deck the current entry plays on
    setlist: list[Entry] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"version": VERSION,
                "settings": {"auto_mode": self.auto_mode, "theme": self.theme,
                             "default_profile": self.default_profile, "preview_preroll_s": self.preview_preroll_s,
                             "preview_confirm": self.preview_confirm,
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
