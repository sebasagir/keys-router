from dataclasses import asdict, dataclass, field
import math
from uuid import uuid4


@dataclass(frozen=True)
class Channel:
    name: str = "New channel"
    shortcut: str = "1"
    bpm: float = 120.0
    sheet: str = ""
    enabled: bool = True
    id: str = field(default_factory=lambda: uuid4().hex)
    mute_shortcut: str | None = None
    pause_shortcut: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, value: dict) -> "Channel":
        if not isinstance(value, dict):
            raise ValueError("Each saved channel must be an object.")
        for key in ("id", "name", "shortcut", "sheet"):
            if not isinstance(value.get(key), str):
                raise ValueError(f"Channel {key} must be text.")
        if not value["id"]:
            raise ValueError("Channel IDs must not be empty.")
        bpm = value.get("bpm")
        if isinstance(bpm, bool) or not isinstance(bpm, (int, float)) or not math.isfinite(bpm) or bpm <= 0:
            raise ValueError("Saved channel tempo must be a positive, finite number.")
        if not isinstance(value.get("enabled"), bool):
            raise ValueError("Channel enabled state must be true or false.")
        for key in ("mute_shortcut", "pause_shortcut"):
            if value.get(key) is not None and not isinstance(value[key], str):
                raise ValueError(f"Channel {key} must be text or null (automatic).")
        return cls(**{key: value[key] for key in ("id", "name", "shortcut", "sheet", "bpm", "enabled")},
                   mute_shortcut=value.get("mute_shortcut"), pause_shortcut=value.get("pause_shortcut"))


def example_channels() -> list[Channel]:
    return [
        Channel(name="Melody", shortcut="1", bpm=120, sheet="[3a] 0 W y s a\n[6p] 0 e a s d"),
        Channel(name="Companion", shortcut="2", bpm=90, sheet="[6p] 0 e t u p\n[3a]0Wusa[6p]"),
    ]
