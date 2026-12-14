from braindj.model import CueRef, Entry, Session, Transition
from braindj.profiles import STARTER
import pytest

from braindj.profiles import Profile
from braindj.storage import export_all, import_all, load_profiles, load_session, save_profiles, save_session


def _session():
    t = Transition(CueRef("end_cue", 2, -4.0, 213.0), CueRef("start_cue", 1), "classic_mix",
                   STARTER["classic_mix"].copy_blocks())
    return Session(auto_mode=True, index=1, deck=2, setlist=[Entry("a.mp3", t), Entry("b.mp3")])


def test_session_round_trip(tmp_path):
    p = tmp_path / "session.json"
    s = _session()
    s.key_delays = (-1, 10)  # calibrated on this PC: back as a tuple, not a JSON list
    save_session(s, p)
    assert load_session(p) == s
    assert '"duration_s": 8.0' in p.read_text(encoding="utf-8")
    assert not list(tmp_path.glob("*.tmp"))


def test_missing_file_gives_empty_session(tmp_path):
    assert load_session(tmp_path / "none.json") == Session()


def test_corrupt_file_is_backed_up(tmp_path):
    p = tmp_path / "session.json"
    p.write_text("{not json", encoding="utf-8")
    assert load_session(p) == Session()
    assert not p.exists()
    assert (tmp_path / next(f.name for f in tmp_path.iterdir() if "corrupt" in f.name)).read_text() == "{not json"


def test_invalid_content_is_backed_up(tmp_path):
    p = tmp_path / "session.json"
    p.write_text('{"version": 1, "settings": {}, "current": {}, "setlist": [{"path": "x", "transition": '
                 '{"start": {}, "incoming_cue": {}, "blocks": [{"type": "bogus"}]}}]}', encoding="utf-8")
    assert load_session(p) == Session()
    assert any("corrupt" in f.name for f in tmp_path.iterdir())


def test_settings_of_a_newer_version_are_ignored(tmp_path):
    p, q = tmp_path / "session.json", tmp_path / "profiles.json"
    save_session(_session(), p)
    p.write_text(p.read_text(encoding="utf-8").replace('"theme"', '"future_option": 1, "theme"'), encoding="utf-8")
    assert load_session(p) == _session()
    save_profiles(STARTER, q)
    q.write_text(q.read_text(encoding="utf-8").replace('"type"', '"future_param": 1, "type"'), encoding="utf-8")
    assert load_profiles(q) == STARTER
    assert not any("corrupt" in f.name for f in tmp_path.iterdir())


def test_profiles_round_trip(tmp_path):
    p = tmp_path / "profiles.json"
    save_profiles(STARTER, p)
    assert load_profiles(p) == STARTER


def test_export_import_round_trip(tmp_path):
    p = tmp_path / "backup.braindj.json"
    s = _session()
    mine = {"mine": Profile("mine", "Il mio", STARTER["bass_swap"].blocks)}
    export_all(p, s, mine)
    assert import_all(p) == (s, mine)


@pytest.mark.parametrize("text", ["{not json", '{"version": 1}', '{"braindj_export": 1, "session": {}, "profiles": {}}'])
def test_import_rejects_invalid_files(tmp_path, text):
    p = tmp_path / "backup.braindj.json"
    p.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError):
        import_all(p)
    assert p.read_text(encoding="utf-8") == text  # left as it was, not backed up like a corrupt session


def test_a_corrupt_file_is_reported(tmp_path):
    from braindj import storage
    p = tmp_path / "session.json"
    p.write_text("{not json", encoding="utf-8")
    storage.recovered.clear()
    load_session(p)
    assert len(storage.recovered) == 1 and storage.recovered[0].read_text() == "{not json"


def test_daily_backups_keep_the_last_days(tmp_path, monkeypatch):
    from braindj import storage
    session, folder = tmp_path / "session.json", tmp_path / "backups"
    for day in range(1, 9):
        session.write_text(f"day {day}", encoding="utf-8")
        monkeypatch.setattr(storage.time, "strftime", lambda fmt, day=day: f"202612{day:02d}")
        storage.daily_backup(folder, session, tmp_path / "missing.json")
        session.write_text("later the same day", encoding="utf-8")
        storage.daily_backup(folder, session)  # a restart the same day keeps the first copy
    kept = sorted(f.name for f in folder.iterdir())
    assert kept == [f"session-202612{d:02d}.json" for d in range(4, 9)]
    assert (folder / "session-20261208.json").read_text(encoding="utf-8") == "day 8"
