"""Reads VirtualDJ's database.xml (read-only): local tracks, their cue points, BPM and key."""
import re
import unicodedata
import xml.etree.ElementTree as ET
from difflib import SequenceMatcher
from dataclasses import dataclass
from pathlib import Path

from braindj import config

SKIPPED_EXTENSIONS = (".vdjsample",)
SEARCH_KEEP = "&'.!$+"  # typed inside words too (keys of the keyboard, "S&M" -> "s&m"); other punctuation is a space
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
    tempos: tuple[float, ...] = ()  # BPMs of a variable beat grid: VirtualDJ reports the one under the playhead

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
    def camelot(self) -> str | None:
        return camelot(self.key)

    @property
    def search_text(self) -> str:
        """What BrainDJ types in VirtualDJ's search box to find this track (VirtualDJ matches substrings).

        It is typed as plain key presses (VirtualDJ ignores WM_CHAR text), so: lowercase ASCII letters, digits and
        SEARCH_KEEP inside words; accented letters lose the accent ("Guè" -> "gue", VirtualDJ matches either), other
        punctuation becomes a space. The title comes first, then the artists. A word that still holds a letter that
        cannot be typed is left out instead of being split ("gu" for "Guè" matched nothing).
        """
        return self._search(SEARCH_KEEP)

    @property
    def plain_search_text(self) -> str:
        """search_text with letters and digits only: the fallback if VirtualDJ mishandles a symbol."""
        return self._search("")

    def _search(self, keep: str) -> str:
        return " ".join(x for w in f"{self.title} {self.artist}".split() for x in _search_words(w, keep))


def _fold(text: str) -> str:
    """Lowercase without accents: "Lùnapop" -> "lunapop"; letters with no plain form (ß, 中) stay as they are.

    NFD, not NFKD: NFKD turns "30ºC" into "30oc", which VirtualDJ does not find."""
    return "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c)).lower()


def _search_words(word: str, keep: str) -> list[str]:
    """The typeable pieces of one word ("S&M," -> ["s&m"]), none if a letter cannot be typed."""
    word = _fold(word)
    if any(c.isalnum() and not c.isascii() and c not in "ºª" for c in word):
        return []
    word = "".join(c if (c.isalnum() and c.isascii()) or c in keep else " " for c in word)  # º, ª: punctuation
    return [w for w in word.split() if any(c.isalnum() for c in w)]


def search_results(text: str, library: dict[str, "Track"]) -> int:
    """About how many songs VirtualDJ lists for a typed search: those holding every word (artist, title, file name)."""
    words = text.split()
    return sum(matches(t, words) for t in library.values())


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
        # BeatGrid="9644[0.1:8,0.48806][4:4]...": [position:beats,seconds per beat], the last one only where it changes
        tempos=tuple(sorted({round(60 / s, 2) for x in re.findall(r"\[[^\]]*,([\d.]+)\]", scan.get("BeatGrid", ""))
                             if (s := _float(x))})) if scan is not None else (),
    )


def load_library(database: Path) -> dict[str, Track]:
    """Local tracks keyed by file path."""
    root = ET.parse(database).getroot()
    tracks = (parse_song(s) for s in root.iter("Song"))
    return {t.path: t for t in tracks if t}


def matches(track: Track, words: list[str]) -> bool:
    """Every word (folded: see _fold) appears in the title, artist or file name, accents ignored."""
    hay = _fold(f"{track.title} {track.artist} {Path(track.path).name}")
    return all(w in hay for w in words)


def search(tracks: dict[str, Track], query: str, limit: int = 50) -> list[Track]:
    """Every word of the query must appear in title, artist or file name (case and accents ignored)."""
    words = _fold(query).split()
    hits = [t for t in tracks.values() if matches(t, words)]
    return sorted(hits, key=lambda t: (t.artist.lower(), t.title.lower()))[:limit]


def _words(text: str) -> list[str]:
    """Lowercase words without accents or punctuation: "Città (feat. X)" -> ["citta", "feat", "x"]."""
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.findall(r"[a-z0-9]+", text)


_SIDES = re.compile(r"\s+[-–—]\s+")  # "Artist - Title"
_BRACKETS = re.compile(r"\([^)]*\)|\[[^\]]*\]")  # "(Official Video)", "[Remix]": not needed to recognise a title
_FEAT = re.compile(r"\b(feat|ft|featuring)\b.*", re.IGNORECASE)  # "feat. X": often missing from the library's title
_LINE_NOISE = re.compile(r"^\s*(\d+\s*[.)\-]\s+|[-*•]\s*)")  # "12. ", "3) ", "- " before a song


def best_match(tracks: dict[str, Track], query: str) -> Track | None:
    """The most plausible track for a line like "Artist - Title": most of its words must be in the track's
    title, artist or file name, and most of those of one part after the dash too (else "Artist - Missing song" would match another
    song of that artist); ties go to the closest "artist title" text. None if nothing is plausible."""
    if query.strip() in tracks:
        return tracks[query.strip()]
    query = _LINE_NOISE.sub("", query)
    q = _words(query)
    if not q:
        return None
    qs, text = set(q), " ".join(q)
    sides = [] if "\\" in query else _SIDES.split(query)  # a file path is no "Artist - Title"
    artist = set(_words(sides[0])) if len(sides) > 1 else set()
    # the title may be any part after the first: "Artist - Title - Radio Edit", "Artist - Album - Title"
    titles = [w for x in sides[1:] if (w := set(_words(_FEAT.sub("", _BRACKETS.sub(" ", x)))))]
    best, best_score = None, 0.0
    for t in tracks.values():
        hay = set(_words(f"{t.title} {t.artist} {Path(t.path).stem}"))
        hit = len(qs & hay) / len(qs)
        if hit < 0.6 or (artist and not artist & hay) or (titles and all(len(w & hay) / len(w) < 0.6 for w in titles)):
            continue
        score = hit + 0.5 * SequenceMatcher(None, text, " ".join(_words(f"{t.artist} {t.title}"))).ratio()
        if score > best_score:
            best, best_score = t, score
    return best


def match_playlist(tracks: dict[str, Track], text: str) -> tuple[list[str], list[str]]:
    """(paths found, lines not found) for a text file with one song per line; blank and "#" lines are skipped."""
    found, missing = [], []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        t = best_match(tracks, line)
        found.append(t.path) if t else missing.append(line)
    return found, missing


def relink(paths: list[str], tracks: dict[str, Track]) -> dict[str, str]:
    """old path -> path in this database.xml, for setlist songs it does not know (a backup made on another PC, a
    music folder moved): the song with the same file name; with several, the one sharing the most folders at the end
    of the path. A tie stays unlinked. A path database.xml still has is left alone, even if its file is gone: a copy
    elsewhere may lack its cues."""
    by_name: dict[str, list[str]] = {}
    for t in tracks:
        by_name.setdefault(Path(t).name.lower(), []).append(t)

    def shared(a: str, b: str) -> int:  # folders in common at the end, file name included
        n = 0
        for x, y in zip(reversed(Path(a).parts), reversed(Path(b).parts)):
            if x.lower() != y.lower():
                break
            n += 1
        return n

    out = {}
    for old in paths:
        if old in tracks or old in out:
            continue
        scored = sorted(((shared(old, t), t) for t in by_name.get(Path(old).name.lower(), [])), reverse=True)
        if scored and (len(scored) == 1 or scored[0][0] > scored[1][0]):
            out[old] = scored[0][1]
    return out


ONLINE_SEARCH_OPTIONS = ("searchInOnlineCatalogs",)  # searchInContentUnlimited exists in settings.xml but not in the Options page


def online_search_options(settings: Path) -> list[str]:
    """VirtualDJ options that add streaming results to the search BrainDJ loads from (they should be "no")."""
    try:
        root = ET.parse(settings).getroot()
    except (OSError, ET.ParseError):
        return []
    return [name for name in ONLINE_SEARCH_OPTIONS
            if any((e.text or "").strip().lower() == "yes" for e in root.iter(name))]


VDJ_OPTIONS = {"os2l": "yes", "os2lDirectIp": f"127.0.0.1:{config.OS2L_PORT}",  # telemetry to our OS2L server
               "searchInOnlineCatalogs": "no", "OnlineCatalogsWhenEmpty": "no",  # the search must find local files
               "startVideoOnLoad": "no",  # a loaded video file would open VirtualDJ's full-screen video window
               "quantizeLoop": "yes"}  # a loop block starts on the beat grid, whenever its key arrives


def vdj_option_values(settings: Path) -> dict[str, str | None]:
    """Current value of each VDJ_OPTIONS option in settings.xml; None = not there (VirtualDJ's default)."""
    try:
        root = ET.parse(settings).getroot()
    except (OSError, ET.ParseError):
        root = None
    found = {e.tag: (e.text or "").strip() for e in root.iter() if e.tag in VDJ_OPTIONS} if root is not None else {}
    return {name: found.get(name) for name in VDJ_OPTIONS}


_cover_index: tuple[Path, float, dict[str, Path], list[tuple[frozenset, Path]]] | None = None
# (folder, its mtime, lowercase file name -> path, (words of "<artist> <title>" in the name, path))


def _covers() -> tuple[dict[str, Path], list[tuple[frozenset, Path]]] | None:
    global _cover_index
    folder = config.VDJ_COVERS
    try:
        mtime = folder.stat().st_mtime
    except OSError:
        return None
    if _cover_index is None or _cover_index[:2] != (folder, mtime):
        files = [f for f in folder.iterdir() if f.suffix.lower() in (".jpg", ".png")]
        words = [(frozenset(_words(f.stem.split("-", 1)[-1])), f) for f in files if "-" in f.stem]
        _cover_index = (folder, mtime, {f.name.lower(): f for f in files}, [w for w in words if len(w[0]) >= 2])
    return _cover_index[2:]


def cover_path(track: Track, fuzzy: bool = True) -> Path | None:
    """VirtualDJ's cached cover for the track ("IT-<artist> - <title>.jpg"). Fuzzy: VirtualDJ names the cover after a
    cleaned-up title ("Gloria (Official Audio)_128k" -> "IT-Umberto Tozzi - Gloria.jpg"), so take the most specific
    cover whose words all appear in the track's artist and title."""
    idx = _covers()
    if idx is None:
        return None
    names, words = idx
    for prefix in ("it", "url", "bi", "go", "dc"):
        if p := names.get(f"{prefix}-{track.artist} - {track.title}.jpg".lower()):
            return p
    if not fuzzy:
        return None
    mine = set(_words(f"{track.artist} {track.title}"))
    hits = [(len(w), p) for w, p in words if w <= mine]
    return max(hits, key=lambda h: h[0])[1] if hits else None


_JPEG, _PNG = b"\xff\xd8\xff", b"\x89PNG"


def _image_in(data: bytes) -> bytes | None:
    """The image inside a tag frame: skips encoding, MIME type and description by looking for the image's magic."""
    starts = [i for i in (data.find(_JPEG), data.find(_PNG)) if i >= 0]
    return data[min(starts):] if starts else None


def _id3_cover(f) -> bytes | None:
    head = f.read(10)
    if head[:3] != b"ID3":
        return None
    ver, size = head[3], int.from_bytes(bytes(b & 0x7F for b in head[6:10]), "big")  # synchsafe
    tag, i = f.read(size), 0
    # shortcut: tags with the unsynchronisation flag or an extended header are skipped (rare); parse them if a cover is missing
    if head[5] & 0xC0:
        return None
    idlen, hlen = (3, 6) if ver == 2 else (4, 10)
    while i + hlen <= len(tag) and tag[i:i + 1].isalnum():
        fid = tag[i:i + idlen]
        raw = tag[i + idlen:i + idlen + (3 if ver == 2 else 4)]
        n = int.from_bytes(bytes(b & 0x7F for b in raw) if ver == 4 else raw, "big")
        if fid in (b"APIC", b"PIC"):
            return _image_in(tag[i + hlen:i + hlen + n])
        i += hlen + n
    return None


def _mp4_cover(f) -> bytes | None:
    """Walks the atoms to moov (often after the audio in downloaded files), then finds covr/data."""
    end, pos = f.seek(0, 2), 0
    while pos + 8 <= end:
        f.seek(pos)
        h = f.read(16)
        n, kind = int.from_bytes(h[:4], "big"), h[4:8]
        if n == 1:
            n = int.from_bytes(h[8:16], "big")
        elif n == 0:
            n = end - pos
        if n < 8:
            return None
        if kind == b"moov":
            f.seek(pos)
            moov = f.read(n)
            i = moov.find(b"covr")
            if i < 0 or moov[i + 8:i + 12] != b"data":
                return None
            dlen = int.from_bytes(moov[i + 4:i + 8], "big")
            return moov[i + 20:i + 4 + dlen] or None
        pos += n
    return None


def _ogg_cover(f) -> bytes | None:
    """Joins the payload of the first Ogg pages (the comment header may span several) and decodes
    METADATA_BLOCK_PICTURE (base64 FLAC picture block) or the older COVERART (base64 image)."""
    import base64
    buf, data = bytearray(), f.read(8 << 20)
    i = 0
    while data[i:i + 4] == b"OggS" and len(buf) < (8 << 20):
        nseg = data[i + 26]
        segs = data[i + 27:i + 27 + nseg]
        start = i + 27 + nseg
        buf += data[start:start + sum(segs)]
        i = start + sum(segs)
        if b"\x05vorbis" in buf:
            break  # the Vorbis setup header follows the comment header: it is complete
    low = bytes(buf).lower()
    for key in (b"metadata_block_picture=", b"coverart="):
        k = low.find(key)
        if k < 4:
            continue
        n = int.from_bytes(buf[k - 4:k], "little")
        try:
            raw = base64.b64decode(bytes(buf[k + len(key):k + n]))
        except ValueError:
            return None
        return _image_in(raw)
    return None


_no_cover: set[str] = set()  # files already read and found without a cover (the bytes are not kept: the UI caches thumbnails)


def embedded_cover(path: str) -> bytes | None:
    """The cover stored inside the audio file (ID3 APIC, MP4 covr, Ogg picture), if any."""
    reader = {".mp3": _id3_cover, ".m4a": _mp4_cover, ".mp4": _mp4_cover,
              ".ogg": _ogg_cover, ".opus": _ogg_cover}.get(Path(path).suffix.lower())
    if not reader or path in _no_cover:
        return None
    try:
        with open(path, "rb") as f:
            data = reader(f)
    except (OSError, ValueError, IndexError):
        data = None
    if not data:
        _no_cover.add(path)
    return data


def cover(track: Track) -> Path | bytes | None:
    """The file's own cover first (the album art), then VirtualDJ's cache under the exact name, then by words.
    The cache can hold an online guess, e.g. a 100x56 video thumbnail for "Rude Boy" whose file has its album cover."""
    return embedded_cover(track.path) or cover_path(track, fuzzy=False) or cover_path(track)
