"""Updates from the latest GitHub release (no Qt): check, download, swap the portable exe.

Settings live in %LOCALAPPDATA%\\BrainDJ, outside the exe, so an update keeps them.
"""
import json
import time
import urllib.request
from pathlib import Path

from braindj import __version__
from braindj.i18n import tr

API = "https://api.github.com/repos/piertv21/BrainDJ/releases/latest"
ASSET = "BrainDJ.exe"  # the release workflow publishes the exe under this fixed name
OLD = "BrainDJ.old.exe"  # the replaced exe, deleted at the next start
HEADERS = {"Accept": "application/vnd.github+json", "User-Agent": "BrainDJ-updater"}


def version_tuple(tag: str) -> tuple[int, ...]:
    """'v1.2.0' -> (1, 2, 0). Raises ValueError on anything else."""
    return tuple(int(x) for x in tag.strip().lstrip("vV").split("."))


def is_newer(tag: str, current: str = __version__) -> bool:
    return version_tuple(tag) > version_tuple(current)


def pick(release: dict) -> tuple[str, str | None]:
    """GitHub release JSON -> (tag, download URL of the exe, or None if the release has none)."""
    url = next((a.get("browser_download_url") for a in release.get("assets", []) if a.get("name") == ASSET), None)
    return release["tag_name"], url


def latest_release(timeout: float = 10) -> tuple[str, str | None]:
    """Blocking (network): call it from a worker thread."""
    with urllib.request.urlopen(urllib.request.Request(API, headers=HEADERS), timeout=timeout) as r:
        return pick(json.load(r))


CHUNK = 64 * 1024
INSTALL_STEPS = 3  # check the file, set the running exe aside, put the new one in its place


def install(url: str, exe: Path, progress=lambda stage, done, total: None) -> None:
    """Download the new exe next to `exe` and swap them. Windows lets a running exe be renamed, not overwritten.

    progress(stage, done, total), from this thread: stage "download" in bytes (total 0 if unknown), then
    "install" in steps out of INSTALL_STEPS.
    Blocking. Raises OSError or ValueError; the running exe then stays where it is."""
    new, old = exe.with_name(exe.name + ".download"), exe.with_name(OLD)
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=60) as r, open(new, "wb") as f:
            total, done = int(r.headers.get("Content-Length") or 0), 0
            progress("download", 0, total)
            while chunk := r.read(CHUNK):
                f.write(chunk)
                done += len(chunk)
                progress("download", done, total)
        if total and done != total:  # http.client does not raise when the server closes early: a cut exe would install
            raise ValueError(tr("download incompleto ({done} di {total} byte)", done=done, total=total))
        progress("install", 0, INSTALL_STEPS)
        with open(new, "rb") as f:
            if f.read(2) != b"MZ":
                raise ValueError(tr("il file scaricato non è un programma Windows"))  # shown to the user
        progress("install", 1, INSTALL_STEPS)
        old.unlink(missing_ok=True)
        exe.replace(old)
        progress("install", 2, INSTALL_STEPS)
    except BaseException:
        new.unlink(missing_ok=True)
        raise
    try:
        new.replace(exe)
    except OSError:
        old.replace(exe)  # put the running version back
        raise
    progress("install", INSTALL_STEPS, INSTALL_STEPS)


def cleanup(exe: Path, tries: int = 60, wait: float = 0.5, sleep=time.sleep) -> bool:
    """Delete the exe an update replaced. Blocking: the old process is still closing when the new one starts, and
    Windows keeps its exe locked until it exits, so retry for a while (call it from a worker thread)."""
    for attempt in range(tries):
        try:
            exe.with_name(OLD).unlink(missing_ok=True)
            return True
        except OSError:
            if attempt < tries - 1:
                sleep(wait)
    return False
