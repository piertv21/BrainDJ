"""Updates from the latest GitHub release (no Qt): check, download, swap the portable exe.

Settings live in %LOCALAPPDATA%\\BrainDJ, outside the exe, so an update keeps them.
"""
import json
import shutil
import urllib.request
from pathlib import Path

from braindj import __version__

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


def install(url: str, exe: Path) -> None:
    """Download the new exe next to `exe` and swap them. Windows lets a running exe be renamed, not overwritten.

    Blocking. Raises OSError or ValueError; the running exe then stays where it is."""
    new, old = exe.with_name(exe.name + ".download"), exe.with_name(OLD)
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=60) as r, open(new, "wb") as f:
            shutil.copyfileobj(r, f)
        with open(new, "rb") as f:
            if f.read(2) != b"MZ":
                raise ValueError("il file scaricato non è un programma Windows")
        old.unlink(missing_ok=True)
        exe.replace(old)
    except BaseException:
        new.unlink(missing_ok=True)
        raise
    try:
        new.replace(exe)
    except OSError:
        old.replace(exe)  # put the running version back
        raise


def cleanup(exe: Path) -> None:
    """Delete the exe an update replaced (best effort: the old process may still be closing)."""
    try:
        exe.with_name(OLD).unlink(missing_ok=True)
    except OSError:
        pass
