"""Reads VirtualDJ's database.xml (read-only): local tracks, their cue points, BPM and key."""
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from braindj import config

SKIPPED_EXTENSIONS = (".vdjsample",)
_PITCH_CLASS = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


@dataclass(frozen=True)
class Cue:
    num: int  # VirtualDJ slot (1-8), used by goto_cue; not the time order
    pos: float  # seconds


@dataclass(frozen=True)
class Track:
    path: str
    title: str
    artist: str
    length: float  # seconds
    bpm: float | None
    key: str | None  # musical notation as stored by VirtualDJ, e.g. "Ebm"
    cues: tuple[Cue, ...]  # sorted by position
    real_end: float | None  # automix "realEnd" POI

    @property
    def start_cue(self) -> Cue | None:
        """First cue; a lone cue counts as start only in the first half of the song."""
        if len(self.cues) >= 2 or (self.cues and self.cues[0].pos < self.length / 2):
            return self.cues[0]
        return None

    @property
    def end_cue(self) -> Cue | None:
        """Last cue; a lone cue counts as end only in the second half of the song."""
        if len(self.cues) >= 2 or (self.cues and self.cues[0].pos >= self.length / 2):
            return self.cues[-1]
        return None

    @property
    def start_pos(self) -> float:
        return self.start_cue.pos if self.start_cue else 0.0

    @property
    def camelot(self) -> str | None:
        return camelot(self.key)

    @property
    def search_text(self) -> str:
        """What BrainDJ types in VirtualDJ's search box to find this track (VirtualDJ matches substrings).

        It is typed as plain key presses (VirtualDJ ignores WM_CHAR text), so: lowercase ASCII letters and
        digits only, punctuation becomes spaces, words with accented letters are skipped, and 'q' is dropped
        because a keyboard mapping may bind Q to an action (e.g. an echo effect).
        """
        text = "".join(c if c.isalnum() else " " for c in f"{self.artist} {self.title}".lower())
        return " ".join(w.replace("q", "") for w in text.split() if w.isascii())


def camelot(key: str | None) -> str | None:
    """Musical key ("Ebm", "C#", "A") to Camelot notation ("2A", "3B", "11B")."""
    if not key or key[0].upper() not in _PITCH_CLASS:
        return None
    pc, rest = _PITCH_CLASS[key[0].upper()], key[1:]
    if rest[:1] in ("#", "b"):
        pc += 1 if rest[0] == "#" else -1
        rest = rest[1:]
    minor = rest.lower().startswith("m")
    major_pc = (pc + 3) % 12 if minor else pc % 12  # a minor key shares its number with its relative major
    return f"{(major_pc * 7 + 7) % 12 + 1}{'A' if minor else 'B'}"


def _float(value: str | None) -> float | None:
    try:
        return float(value) if value else None
    except ValueError:
        return None


def parse_song(song: ET.Element) -> Track | None:
    path = song.get("FilePath", "")
    if "://" in path or path.lower().endswith(SKIPPED_EXTENSIONS):
        return None
    tags, infos, scan = song.find("Tags"), song.find("Infos"), song.find("Scan")
    length = _float(infos.get("SongLength")) if infos is not None else None
    if not length:
        return None
    spb = _float(scan.get("Bpm")) if scan is not None else None  # VirtualDJ stores seconds per beat
    cues, real_end = [], None
    for poi in song.iter("Poi"):
        if poi.get("Type") == "cue" and _float(poi.get("Pos")) is not None and poi.get("Num", "").isdigit():
            cues.append(Cue(int(poi.get("Num")), float(poi.get("Pos"))))
        elif poi.get("Type") == "automix" and poi.get("Point") == "realEnd":
            real_end = _float(poi.get("Pos"))
    return Track(
        path=path,
        title=(tags.get("Title") if tags is not None else None) or Path(path).stem,
        artist=(tags.get("Author") if tags is not None else None) or "",
        length=length,
        bpm=round(60 / spb, 2) if spb else None,
        key=scan.get("Key") if scan is not None else None,
        cues=tuple(sorted(cues, key=lambda c: c.pos)),
        real_end=real_end,
    )


def load_library(database: Path) -> dict[str, Track]:
    """Local tracks keyed by file path."""
    root = ET.parse(database).getroot()
    tracks = (parse_song(s) for s in root.iter("Song"))
    return {t.path: t for t in tracks if t}


def search(tracks: dict[str, Track], query: str, limit: int = 50) -> list[Track]:
    """Every word of the query must appear in title, artist or file name (case-insensitive)."""
    words = query.lower().split()
    hits = [t for t in tracks.values()
            if all(w in f"{t.title} {t.artist} {Path(t.path).name}".lower() for w in words)]
    return sorted(hits, key=lambda t: (t.artist.lower(), t.title.lower()))[:limit]


_cover_index: tuple[Path, float, dict[str, Path]] | None = None  # (folder, its mtime, lowercase file name -> path)


def cover_path(track: Track) -> Path | None:
    """VirtualDJ's cached cover for the track ("IT-<artist> - <title>.jpg"), if there is one."""
    global _cover_index
    folder = config.VDJ_COVERS
    try:
        mtime = folder.stat().st_mtime
    except OSError:
        return None
    if _cover_index is None or _cover_index[:2] != (folder, mtime):
        _cover_index = (folder, mtime, {p.name.lower(): p for p in folder.iterdir()})
    for prefix in ("it", "url"):
        if p := _cover_index[2].get(f"{prefix}-{track.artist} - {track.title}.jpg".lower()):
            return p
    return None
