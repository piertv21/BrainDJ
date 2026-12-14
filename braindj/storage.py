"""Atomic JSON persistence for the session and user profiles (no Qt)."""
import json
import os
import shutil
import time
from pathlib import Path

from . import __version__, config
from .blocks import Block, upgrade
from .model import Session, _make
from .profiles import Profile


recovered: list[Path] = []  # corrupt files this run set aside (the UI tells the user where they are)
BACKUP_DAYS = 5


def save_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(json.dumps(data, indent=2, ensure_ascii=False))
        f.flush()
        os.fsync(f.fileno())  # on disk before the swap: a power cut must not leave an empty file
    os.replace(tmp, path)


def daily_backup(folder: Path, *paths: Path, keep: int = BACKUP_DAYS) -> None:
    """A copy of each file as folder/<name>-<YYYYMMDD>, the first time it runs each day; the last `keep` days stay."""
    day = time.strftime("%Y%m%d")
    for path in paths:
        if not path.exists():
            continue
        folder.mkdir(parents=True, exist_ok=True)
        dest = folder / f"{path.stem}-{day}{path.suffix}"
        if not dest.exists():
            shutil.copy2(path, dest)
        for old in sorted(folder.glob(f"{path.stem}-*{path.suffix}"))[:-keep]:
            old.unlink()


def load_json(path: Path, parse, default):
    """parse(dict) -> object. Missing file -> default(). Corrupt or invalid file -> backed up, default()."""
    try:
        return parse(json.loads(path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        return default()
    except (ValueError, KeyError, TypeError, AttributeError):  # JSONDecodeError and UnicodeDecodeError are ValueErrors
        backup = path.with_name(f"{path.stem}.corrupt-{time.strftime('%Y%m%d-%H%M%S')}{path.suffix}")
        os.replace(path, backup)
        recovered.append(backup)
        return default()


def load_session(path: Path | None = None) -> Session:  # None: config's path at call time, not at import
    return load_json(path or config.SESSION_PATH, Session.from_dict, Session)


def save_session(session: Session, path: Path | None = None) -> None:
    save_json(path or config.SESSION_PATH, session.to_dict())


def _parse_profiles(d: dict) -> dict[str, Profile]:
    return {k: Profile(k, v["label"], tuple(_make(Block, b) for b in upgrade(v["blocks"]))) for k, v in d.items()}


def _profiles_dict(profiles: dict[str, Profile]) -> dict:
    return {k: {"label": p.label, "blocks": [vars(b) for b in p.blocks]} for k, p in profiles.items()}


def load_profiles(path: Path | None = None) -> dict[str, Profile]:
    return load_json(path or config.PROFILES_PATH, _parse_profiles, dict)


def save_profiles(profiles: dict[str, Profile], path: Path | None = None) -> None:
    save_json(path or config.PROFILES_PATH, _profiles_dict(profiles))


EXPORT_FORMAT = 1


def export_all(path: Path, session: Session, profiles: dict[str, Profile]) -> None:
    """Everything in one file: settings, setlist with its transitions, user profiles."""
    save_json(path, {"braindj_export": EXPORT_FORMAT, "app_version": __version__,
                     "session": session.to_dict(), "profiles": _profiles_dict(profiles)})


def import_all(path: Path) -> tuple[Session, dict[str, Profile]]:
    """Parse an export_all file. Raises ValueError if it is not a valid export (nothing is written)."""
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        if d.get("braindj_export") != EXPORT_FORMAT:
            raise ValueError("not a BrainDJ export")
        return Session.from_dict(d["session"]), _parse_profiles(d["profiles"])
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise ValueError(str(e)) from e
