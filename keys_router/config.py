"""Versioned, atomic local JSON persistence; never validate sheet contents."""

import json
import os
from pathlib import Path
import tempfile

from .model import Channel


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
    channels = [Channel.from_dict(item) for item in data["channels"]]
    if len({channel.id for channel in channels}) != len(channels):
        raise ValueError("Saved channel IDs must be unique.")
    return channels


def save_channels(path: Path, channels: list[Channel]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, suffix=".tmp", delete=False) as file:
            temporary = Path(file.name)
            json.dump({"version": 1, "channels": [channel.to_dict() for channel in channels]}, file, indent=2, ensure_ascii=False)
            file.write("\n")
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
