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
    assert t.start_pos == pytest.approx(22.274228)


def test_single_cue_in_second_half_is_the_end():
    t = track("Single End")
    assert t.start_cue is None and t.end_cue.num == 1 and t.start_pos == 0


def test_single_cue_in_first_half_is_the_start():
    t = track("Single Start")
    assert t.start_cue.num == 2 and t.end_cue is None


def test_no_cues():
    t = track("No Cues")
    assert (t.start_cue, t.end_cue, t.start_pos) == (None, None, 0)
    assert t.real_end == pytest.approx(197.829333)


def test_metadata():
    t = track("Anna")
    assert (t.title, t.artist, t.bpm, t.key, t.camelot) == ("Unordered Cues", "Anna", 130.0, "Cm", "5A")
    assert track("Single End").title == "Single End Cue"  # no Title tag: file name
    assert track("No Cues").bpm is None


@pytest.mark.parametrize("key,expected", [
    ("C", "8B"), ("Am", "8A"), ("G", "9B"), ("B", "1B"), ("F", "7B"), ("Ebm", "2A"), ("D#m", "2A"),
    ("C#m", "12A"), ("Db", "3B"), ("Gm", "6A"), ("", None), (None, None)])
def test_camelot(key, expected):
    assert camelot(key) == expected


def test_search_matches_all_words():
    assert [t.title for t in search(LIB, "anna cues")] == ["Unordered Cues"]
    assert len(search(LIB, "cue")) == 4
    assert search(LIB, "zzz") == []


def test_search_text_strips_punctuation_and_q():
    t = Track("x.mp3", "Qué Bonito (feat. Ana) - Remix", "Quevedo", 100.0, None, None, (), None)
    assert t.search_text == "uevedo bonito feat ana remix"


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
    assert library.online_search_options(tmp_path / "missing.xml") == []
