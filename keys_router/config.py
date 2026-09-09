"""Versioned, atomic local JSON persistence; never validate sheet contents."""

import json
import os
from pathlib import Path
import tempfile

from .model import Channel, Profile, ProfileArray, channels_from_data, default_profiles


def default_config_path() -> Path:
    directory = Path(os.environ.get("APPDATA") or (Path.home() / ".config"))
    return directory / "keys-router" / "channels.json"


def load_channels(path: Path) -> list[Channel] | None:
    """None means first launch; an empty list means the user removed all channels."""
    try:
        with path.open(encoding="utf-8") as file:
            data = json.load(file)
    except FileNotFoundError:
        return None
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("channels"), list):
        raise ValueError("Expected a version 1 channels configuration.")
    return channels_from_data(data["channels"])


def save_channels(path: Path, channels: list[Channel]) -> None:
    """Write the legacy format (kept for migration tools)."""
    _write_json(path, {"version": 1, "channels": [channel.to_dict() for channel in channels]})


def load_config(path: Path) -> ProfileArray | None:
    try:
        with path.open(encoding="utf-8-sig") as file:
            data = json.load(file)
    except FileNotFoundError:
        return None
    if not isinstance(data, dict) or type(data.get("version")) is not int or "kind" in data:
        raise ValueError("Expected a keys-router configuration, not a profile export.")
    if data["version"] == 1:
        return default_profiles(channels_from_data(data.get("channels")))
    if data["version"] == 2:
        return ProfileArray.from_dict(data)
    raise ValueError("Expected a version 1 or 2 keys-router configuration.")


def save_config(path: Path, profiles: ProfileArray) -> None:
    _write_json(path, profiles.to_dict())


def load_profile(path: Path) -> Profile:
    with path.open(encoding="utf-8-sig") as file:
        data = json.load(file)
    if (not isinstance(data, dict) or type(data.get("version")) is not int
            or data["version"] != 1 or data.get("kind") != "keys-router-profile"):
        raise ValueError("Choose a file created with Save profile JSON.")
    return Profile.from_dict(data.get("profile"))


def save_profile(path: Path, profile: Profile) -> None:
    _write_json(path, {"version": 1, "kind": "keys-router-profile", "profile": profile.to_dict()})


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, suffix=".tmp", delete=False) as file:
            temporary = Path(file.name)
            json.dump(data, file, indent=2, ensure_ascii=False, allow_nan=False)
            file.write("\n")
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
