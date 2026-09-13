from dataclasses import asdict, dataclass, field, replace
import math
from uuid import uuid4

from .piano_modes import PIANO_MODES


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


def channels_from_data(value: object) -> list[Channel]:
    if not isinstance(value, list):
        raise ValueError("Expected a list of channels.")
    channels = [Channel.from_dict(item) for item in value]
    if len({channel.id for channel in channels}) != len(channels):
        raise ValueError("Channel IDs must be unique within each profile.")
    return channels


@dataclass(frozen=True)
class Profile:
    name: str
    channels: list[Channel] = field(default_factory=list)
    piano_mode: str = "current"

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, value: object) -> "Profile":
        if not isinstance(value, dict) or not isinstance(value.get("name"), str) or not value["name"].strip():
            raise ValueError("Each profile must have a name.")
        mode = value.get("piano_mode", "current")
        if not isinstance(mode, str) or mode not in PIANO_MODES:
            raise ValueError("Unknown saved piano mode.")
        return cls(value["name"], channels_from_data(value.get("channels")), mode)


@dataclass(frozen=True)
class ProfileArray:
    profiles: list[Profile]
    active_index: int = 0

    @property
    def active(self) -> Profile:
        return self.profiles[self.active_index]

    def to_dict(self) -> dict:
        return {"version": 2, "active_profile": self.active_index,
                "profiles": [profile.to_dict() for profile in self.profiles]}

    @classmethod
    def from_dict(cls, value: dict) -> "ProfileArray":
        profiles = value.get("profiles")
        if not isinstance(profiles, list) or len(profiles) < 4:
            raise ValueError("A profile array must contain at least four slots.")
        active = value.get("active_profile")
        if type(active) is not int or not 0 <= active < len(profiles):
            raise ValueError("The active profile must refer to an existing slot (starting at zero).")
        return cls([Profile.from_dict(item) for item in profiles], active)


def default_profiles(channels: list[Channel] | None = None) -> ProfileArray:
    """Profile 0 is the default; migrated channels keep their original bindings."""
    if channels is None:
        channels = [replace(channel, shortcut=str(index + 4)) for index, channel in enumerate(example_channels())]
    return ProfileArray([Profile("Default" if index == 0 else f"Profile {index}", channels if index == 0 else [])
                         for index in range(4)])
