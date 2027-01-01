import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from braindj import library
from braindj.library import Track, camelot, load_library, search

LIB = load_library(Path(__file__).parent / "fixtures" / "database_sample.xml")


def track(name):
    return next(t for t in LIB.values() if name in t.path)


def test_skips_streaming_and_samples():
    assert sorted(Path(p).name for p in LIB) == [
        "Anna - Unordered Cues.mp3", "No Cues.ogg", "Single End Cue.mp3", "Single Start Cue.mp3"]


def test_outer_cues_by_position_not_slot():
    t = track("Anna")
    assert [c.num for c in t.cues] == [1, 3, 2]
    assert (t.start_cue.num, t.end_cue.num) == (1, 2)
    assert t.start_cue.pos == pytest.approx(22.274228)


def test_single_cue_in_second_half_is_the_end():
    t = track("Single End")
    assert t.start_cue is None and t.end_cue.num == 1


def test_single_cue_in_first_half_is_the_start():
    t = track("Single Start")
    assert t.start_cue.num == 2 and t.end_cue is None


def test_no_cues():
    t = track("No Cues")
    assert (t.start_cue, t.end_cue) == (None, None)
    assert t.real_end == pytest.approx(197.829333)


def test_metadata():
    t = track("Anna")
    assert (t.title, t.artist, t.bpm, t.key, t.camelot) == ("Unordered Cues", "Anna", 130.0, "Cm", "5A")
    assert track("Single End").title == "Single End Cue"  # no Title tag: file name
    assert track("No Cues").bpm is None


def test_tempos_of_a_variable_beat_grid():
    def tempos(scan):
        return library.parse_song(ET.fromstring(f'<Song FilePath="a.mp3"><Infos SongLength="100"/>{scan}</Song>')).tempos
    assert tempos('<Scan Bpm="0.5" BeatGrid="9644[0.1:8,0.5][4:4][5.96:4,0.48][7.9:0,0]"/>') == (120.0, 125.0)
    assert tempos('<Scan Bpm="0.5"/>') == tempos("") == ()


@pytest.mark.parametrize("key,expected", [
    ("C", "8B"), ("Am", "8A"), ("G", "9B"), ("B", "1B"), ("F", "7B"), ("Ebm", "2A"), ("D#m", "2A"),
    ("C#m", "12A"), ("Db", "3B"), ("Gm", "6A"), ("", None), (None, None)])
def test_camelot(key, expected):
    assert camelot(key) == expected


def test_search_matches_all_words():
    assert [t.title for t in search(LIB, "anna cues")] == ["Unordered Cues"]
    assert len(search(LIB, "cue")) == 4
    assert search(LIB, "zzz") == []


def test_search_text_strips_punctuation():
    t = Track("x.mp3", "Qué Bonito (feat. Ana) - Remix", "Quevedo", 100.0, None, None, (), None)
    assert t.search_text == "que bonito feat. ana remix quevedo"  # é typed as e
    assert t.plain_search_text == "que bonito feat ana remix quevedo"
    assert Track("x.ogg", "DÉSOLÉE", "ANNA", 1.0, None, None, (), None).search_text == "desolee anna"
    assert Track("x.mp3", "30ºC", "ANNA", 1.0, None, None, (), None).search_text == "30 c anna"
    assert Track("x.mp3", "Straße 中文 Song", "", 1.0, None, None, (), None).search_text == "song"  # never split


def test_search_text_puts_the_title_first():
    t = Track("x.mp3", "50 BRIVIDI (MATTEO LELLI MASHUP)", "Guè Pequeno， Lùnapop， Matteo Lelli", 1.0, None, None, (),
              None)
    assert t.search_text == "50 brividi matteo lelli mashup gue pequeno lunapop matteo lelli"


def test_search_text_keeps_symbols_inside_words():
    t = Track("S&M - Rihanna.m4a", "S&M", "Rihanna", 100.0, None, None, (), None)
    assert (t.search_text, t.plain_search_text) == ("s&m rihanna", "s m rihanna")
    assert Track("x.mp3", "Don't Stop & Go", "P!nk", 1.0, None, None, (), None).search_text == "don't stop go p!nk"


def test_search_results_counts_the_songs_holding_every_word():
    sm = Track("C:\\S&M - Rihanna.m4a", "S&M", "Rihanna", 100.0, None, None, (), None)
    music = Track("C:\\x.mp3", "Don't Stop The Music", "Rihanna", 100.0, None, None, (), None)
    lib = {t.path: t for t in (sm, music)}
    assert library.search_results(sm.plain_search_text, lib) == 2
    assert library.search_results(sm.search_text, lib) == 1


def test_cover_is_found_by_artist_and_title(tmp_path, monkeypatch):
    monkeypatch.setattr(library.config, "VDJ_COVERS", tmp_path)
    (tmp_path / "IT-Katy Perry - Roar.jpg").write_bytes(b"x")
    (tmp_path / "IT- - No Artist.jpg").write_bytes(b"x")
    track = lambda artist, title: Track("p", title, artist, 100, None, None, (), None)
    assert library.cover_path(track("katy perry", "Roar")) == tmp_path / "IT-Katy Perry - Roar.jpg"
    assert library.cover_path(track("", "No Artist")) == tmp_path / "IT- - No Artist.jpg"
    assert library.cover_path(track("Rihanna", "Rude Boy")) is None
    monkeypatch.setattr(library.config, "VDJ_COVERS", tmp_path / "missing")
    assert library.cover_path(track("katy perry", "Roar")) is None


def test_match_playlist_finds_plausible_tracks_and_reports_the_rest():
    text = "# my party\n1. ANNA - Unordered cues\n\nBob – No Cues (Official Video)\nNobody - Nothing Here\n"
    found, missing = library.match_playlist(LIB, text)
    assert [Path(p).name for p in found] == ["Anna - Unordered Cues.mp3", "No Cues.ogg"]
    assert missing == ["Nobody - Nothing Here"]
    assert library.best_match(LIB, track("Single End").path) is track("Single End")  # a full path matches exactly


def test_online_search_options(tmp_path):
    s = tmp_path / "settings.xml"
    s.write_text("<settings><o><searchInOnlineCatalogs>yes</searchInOnlineCatalogs>"
                 "<searchInContentUnlimited>no</searchInContentUnlimited></o></settings>", encoding="utf-8")
    assert library.online_search_options(s) == ["searchInOnlineCatalogs"]
    s.write_text("<settings><searchInContentUnlimited>yes</searchInContentUnlimited></settings>", encoding="utf-8")
    assert library.online_search_options(s) == []
    assert library.online_search_options(tmp_path / "missing.xml") == []



def test_vdj_option_values(tmp_path):
    s = tmp_path / "settings.xml"
    s.write_text('<settings><os2l modified="yes">yes</os2l><os2lDirectIp/><o>'
                 '<searchInOnlineCatalogs>no</searchInOnlineCatalogs></o></settings>', encoding="utf-8")
    assert library.vdj_option_values(s) == {"os2l": "yes", "os2lDirectIp": "", "searchInOnlineCatalogs": "no",
                                            "OnlineCatalogsWhenEmpty": None, "startVideoOnLoad": None,
                                            "quantizeLoop": None}
    assert set(library.vdj_option_values(tmp_path / "missing.xml").values()) == {None}


JPEG = b"\xff\xd8\xff\xe0fake-jpeg"


def _atom(kind, body):
    return (8 + len(body)).to_bytes(4, "big") + kind + body


def _ogg_page(payload, seq):
    segs = [255] * (len(payload) // 255) + [len(payload) % 255]
    return b"OggS\x00\x00" + bytes(20) + bytes([len(segs)]) + bytes(segs) + payload


def test_embedded_covers(tmp_path):
    import base64
    frame = b"\x00image/jpeg\x00\x03desc\x00" + JPEG
    id3 = b"TIT2" + (3).to_bytes(4, "big") + b"\x00\x00\x00ab" + b"APIC" + len(frame).to_bytes(4, "big") + b"\x00\x00" + frame
    size = bytes((len(id3) >> s) & 0x7F for s in (21, 14, 7, 0))
    (tmp_path / "a.mp3").write_bytes(b"ID3\x03\x00\x00" + size + id3 + b"\xff\xfbaudio")
    covr = _atom(b"covr", _atom(b"data", b"\x00\x00\x00\x0d" + bytes(4) + JPEG))
    (tmp_path / "b.m4a").write_bytes(_atom(b"ftyp", b"M4A ") + _atom(b"mdat", bytes(500)) +
                                     _atom(b"moov", _atom(b"udta", _atom(b"meta", bytes(4) + _atom(b"ilst", covr)))))
    pic = (3).to_bytes(4, "big") + (10).to_bytes(4, "big") + b"image/jpeg" + bytes(4) + bytes(16) + \
        len(JPEG).to_bytes(4, "big") + JPEG
    field = b"METADATA_BLOCK_PICTURE=" + base64.b64encode(pic)
    comment = b"\x03vorbis" + (3).to_bytes(4, "little") + b"vdj" + (1).to_bytes(4, "little") + \
        len(field).to_bytes(4, "little") + field
    (tmp_path / "c.ogg").write_bytes(_ogg_page(b"\x01vorbis" + bytes(23), 0) + _ogg_page(comment[:300], 1) +
                                     _ogg_page(comment[300:], 2) + _ogg_page(b"\x05vorbis", 3))
    (tmp_path / "d.mp3").write_bytes(b"\xff\xfbaudio only")
    for name in ("a.mp3", "b.m4a", "c.ogg"):
        assert library.embedded_cover(str(tmp_path / name)) == JPEG, name
    assert library.embedded_cover(str(tmp_path / "d.mp3")) is None


def test_cover_by_words_takes_the_most_specific(tmp_path, monkeypatch):
    monkeypatch.setattr(library.config, "VDJ_COVERS", tmp_path)
    for name in ("IT-Umberto Tozzi - Gloria.jpg", "IT- - Gloria.jpg", "IT-Baby K - Playa.jpg"):
        (tmp_path / name).write_bytes(b"x")
    t = Track("x.mp3", "Umberto Tozzi - Gloria (Official Audio)_128k", "", 100, None, None, (), None)
    assert library.cover_path(t).name == "IT-Umberto Tozzi - Gloria.jpg"
    assert library.cover_path(Track("x.mp3", "Baby", "Justin Bieber", 100, None, None, (), None)) is None


def test_the_files_own_cover_wins_over_the_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(library.config, "VDJ_COVERS", tmp_path)
    (tmp_path / "IT-Rihanna - Rude Boy.jpg").write_bytes(b"video thumbnail")
    song = tmp_path / "Rude Boy.mp3"
    frame = b"\x00image/jpeg\x00\x03\x00" + JPEG
    id3 = b"APIC" + len(frame).to_bytes(4, "big") + b"\x00\x00" + frame
    song.write_bytes(b"ID3\x03\x00\x00" + bytes((len(id3) >> s) & 0x7F for s in (21, 14, 7, 0)) + id3)
    t = Track(str(song), "Rude Boy", "Rihanna", 100, None, None, (), None)
    assert library.cover(t) == JPEG
    song.write_bytes(b"\xff\xfbaudio only")
    library._no_cover.clear()
    assert library.cover(t) == tmp_path / "IT-Rihanna - Rude Boy.jpg"


def test_relink_finds_the_same_file_in_this_pcs_library():
    from braindj.library import relink
    t = lambda path: Track(path, "t", "a", 100.0, None, None, (), None)
    lib = {p: t(p) for p in (r"D:\Musica\Party\Song A.mp3", r"D:\Musica\Party\Song B.mp3", r"D:\Musica\Old\Song B.mp3",
                             r"D:\X\Twin.mp3", r"D:\Y\Twin.mp3", r"C:\Music\Here.mp3")}
    old = [r"C:\Users\me\Music\Party\song a.MP3",  # another PC: same name, case ignored
           r"C:\Users\me\Music\Party\Song B.mp3",  # two copies: the one in a "Party" folder
           r"C:\Users\me\Music\Twin.mp3",  # two copies, nothing tells them apart: left alone
           r"C:\Users\me\Music\Gone.mp3",  # not in this library
           r"C:\Music\Here.mp3"]  # already known
    assert relink(old, lib) == {old[0]: r"D:\Musica\Party\Song A.mp3", old[1]: r"D:\Musica\Party\Song B.mp3"}


def test_a_missing_song_is_not_replaced_by_another_of_the_same_artist():
    houdini = Track("C:\\x.mp3", "Houdini", "Dua Lipa", 186.0, None, None, (), None)
    lib = {houdini.path: houdini}
    assert library.best_match(lib, "Dua Lipa - Levitating") is None
    assert library.best_match(lib, "3. Dua Lipa – Houdini (Official Video)") is houdini
    assert library.best_match(lib, "Houdini - Dua Lipa") is houdini


def test_search_ignores_accents():
    t = Track("C:\\x.mp3", "Perché", "Guè", 100.0, None, None, (), None)
    lib = {t.path: t}
    assert search(lib, "perche gue") == search(lib, "PERCHÉ") == [t]


def test_import_ignores_the_extras_after_a_title():
    t = Track("C:\\x.mp3", "Houdini", "Dua Lipa", 186.0, None, None, (), None)
    for extra in ("feat. DaBaby", "(feat. DaBaby)", "- Radio Edit", "- Remastered 2011"):
        assert library.best_match({t.path: t}, f"Dua Lipa - Houdini {extra}") is t, extra
    for middle in ("Radical Optimism", "01", "2024"):
        assert library.best_match({t.path: t}, f"Dua Lipa - {middle} - Houdini") is t, middle
