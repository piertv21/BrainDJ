import pytest

from braindj import updater


def test_is_newer():
    assert updater.is_newer("v1.0.1", "1.0.0") and updater.is_newer("v1.10.0", "1.9.3")
    assert not updater.is_newer("v1.0.0", "1.0.0") and not updater.is_newer("v0.9.9", "1.0.0")
    with pytest.raises(ValueError):
        updater.is_newer("nightly", "1.0.0")


def test_pick_finds_the_exe_asset():
    release = {"tag_name": "v1.2.0", "assets": [
        {"name": "notes.txt", "browser_download_url": "https://x/notes.txt"},
        {"name": "BrainDJ.exe", "browser_download_url": "https://x/BrainDJ.exe"}]}
    assert updater.pick(release) == ("v1.2.0", "https://x/BrainDJ.exe")
    assert updater.pick({"tag_name": "v1.2.0", "assets": []}) == ("v1.2.0", None)


def test_install_swaps_the_exe_and_cleanup_removes_the_old_one(tmp_path):
    exe, download = tmp_path / "BrainDJ.exe", tmp_path / "src" / "new.exe"
    download.parent.mkdir()
    exe.write_bytes(b"MZ old")
    download.write_bytes(b"MZ new")
    seen = []
    updater.install(download.as_uri(), exe, lambda *a: seen.append(a))
    assert seen[0] == ("download", 0, 6) and seen[-1] == ("install", updater.INSTALL_STEPS, updater.INSTALL_STEPS)
    assert ("download", 6, 6) in seen
    assert exe.read_bytes() == b"MZ new" and (tmp_path / updater.OLD).read_bytes() == b"MZ old"
    updater.cleanup(exe)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["BrainDJ.exe", "src"]


def test_cleanup_waits_for_the_old_exe_to_be_released(tmp_path):
    exe, old = tmp_path / "BrainDJ.exe", tmp_path / updater.OLD
    old.write_bytes(b"MZ old")
    held = open(old, "rb")  # the old version is still closing: Windows refuses to delete its exe
    naps = []

    def sleep(s):
        naps.append(s)
        if len(naps) == 3:
            held.close()

    assert updater.cleanup(exe, sleep=sleep) and not old.exists() and len(naps) == 3


def test_install_rejects_a_non_exe_and_keeps_the_running_one(tmp_path):
    exe, download = tmp_path / "BrainDJ.exe", tmp_path / "src" / "page.html"
    download.parent.mkdir()
    exe.write_bytes(b"MZ old")
    download.write_text("<html>rate limited</html>")
    with pytest.raises(ValueError):
        updater.install(download.as_uri(), exe)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["BrainDJ.exe", "src"] and exe.read_bytes() == b"MZ old"


def test_install_rejects_a_download_cut_short_and_keeps_the_running_one(tmp_path, monkeypatch):
    import io

    class Cut(io.BytesIO):  # the server closed the connection early: http.client returns what came, no error
        headers = {"Content-Length": "1000"}

    exe = tmp_path / "BrainDJ.exe"
    exe.write_bytes(b"MZ old")
    monkeypatch.setattr(updater.urllib.request, "urlopen", lambda req, timeout: Cut(b"MZ" + b"x" * 98))
    with pytest.raises(ValueError):
        updater.install("https://x/BrainDJ.exe", exe)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["BrainDJ.exe"] and exe.read_bytes() == b"MZ old"
