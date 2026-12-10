"""Atomic JSON persistence for the session and user profiles (no Qt)."""
import json
import os
import time
from pathlib import Path

from . import config
from .blocks import Block
from .model import Session
from .profiles import Profile


def save_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def load_json(path: Path, parse, default):
    """parse(dict) -> object. Missing file -> default(). Corrupt or invalid file -> backed up, default()."""
    try:
        return parse(json.loads(path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        return default()
    except (ValueError, KeyError, TypeError, AttributeError):  # JSONDecodeError and UnicodeDecodeError are ValueErrors
        os.replace(path, path.with_name(f"{path.stem}.corrupt-{time.strftime('%Y%m%d-%H%M%S')}{path.suffix}"))
        return default()


def load_session(path: Path = config.SESSION_PATH) -> Session:
    return load_json(path, Session.from_dict, Session)


def save_session(session: Session, path: Path = config.SESSION_PATH) -> None:
    save_json(path, session.to_dict())


def load_profiles(path: Path = config.PROFILES_PATH) -> dict[str, Profile]:
    def parse(d):
        return {k: Profile(k, v["label"], tuple(Block(**b) for b in v["blocks"])) for k, v in d.items()}
    return load_json(path, parse, dict)


def save_profiles(profiles: dict[str, Profile], path: Path = config.PROFILES_PATH) -> None:
    save_json(path, {k: {"label": p.label, "blocks": [vars(b) for b in p.blocks]} for k, p in profiles.items()})
