"""Shortcut parsing and physical-key matching, independent of Windows hooks."""

from dataclasses import dataclass
import threading

from .model import Channel


MODIFIERS = {
    0x10: "shift", 0xA0: "shift", 0xA1: "shift",
    0x11: "ctrl", 0xA2: "ctrl", 0xA3: "ctrl",
    0x12: "alt", 0xA4: "alt", 0xA5: "alt",
    0x5B: "win", 0x5C: "win",
}
PLAY_KEYS = "0123456789abcdefghijklmnopqrstuvwxyz"


@dataclass(frozen=True)
class Shortcut:
    key: int
    modifiers: frozenset[str] = frozenset()


def parse_shortcut(text: str) -> Shortcut:
    parts = [part.strip() for part in text.split("+")]
    if not parts or not all(parts):
        raise ValueError("Use a digit or lowercase letter, with modifiers for controls, such as a or Ctrl+1.")
    modifiers = []
    for part in parts[:-1]:
        part = part.lower()
        part = {"control": "ctrl"}.get(part, part)
        if part not in ("ctrl", "alt", "shift") or part in modifiers:
            raise ValueError("Shortcut modifiers can be Ctrl, Alt, and Shift, once each.")
        modifiers.append(part)
    key = parts[-1]
    if key.lower() in ("esc", "escape"):
        raise ValueError("Escape is reserved for Stop all.")
    if len(key) == 1 and key in PLAY_KEYS:
        vk = ord(key.upper())
    else:
        raise ValueError("Bindings currently use only digits 0–9 and lowercase letters a–z.")
    return Shortcut(vk, frozenset(modifiers))


def parse_play_key(text: str) -> Shortcut:
    shortcut = parse_shortcut(text)
    if shortcut.modifiers:
        raise ValueError("The play key must be one unmodified digit (0–9) or lowercase letter (a–z).")
    return shortcut


@dataclass(frozen=True)
class Trigger:
    channel_ids: tuple[str, ...] = ()
    stop_all: bool = False
    action: str = "play"
    profile_index: int | None = None
    generation: int = 0


def format_shortcut(shortcut: Shortcut) -> str:
    key = chr(shortcut.key).lower()
    return "+".join([name.title() for name in ("ctrl", "alt", "shift") if name in shortcut.modifiers] + [key])


def channel_bindings(channel: Channel) -> dict[str, Shortcut]:
    play = parse_play_key(channel.shortcut)
    bindings = {"play": play}
    for action, text, modifier in (("mute", channel.mute_shortcut, "shift"),
                                    ("pause", channel.pause_shortcut, "ctrl")):
        if text and text.strip():
            bindings[action] = parse_shortcut(text)
        else:
            bindings[action] = Shortcut(play.key, frozenset((modifier,)))
    return bindings


def build_bindings(channels: list[Channel], *, profile_count: int = 0) -> dict[Shortcut, Trigger]:
    bindings = profile_bindings(profile_count)
    owners = {shortcut: f"profile {trigger.profile_index}" for shortcut, trigger in bindings.items()}
    for channel in channels:
        if not channel.enabled:
            continue
        try:
            actions = channel_bindings(channel)
        except ValueError as error:
            raise ValueError(f"{channel.name}: {error}") from error
        for action, shortcut in actions.items():
            owner = f"{action} for {channel.name}"
            if shortcut in owners:
                raise ValueError(f"Shortcut {format_shortcut(shortcut)} conflicts: {owners[shortcut]} and {owner}.")
            owners[shortcut] = owner
            bindings[shortcut] = Trigger((channel.id,), action=action)
    return bindings


def profile_bindings(count: int = 4) -> dict[Shortcut, Trigger]:
    # Top-row digits have different Windows key codes from the numeric keypad.
    return {Shortcut(ord(str(index))): Trigger(action="profile", profile_index=index)
            for index in range(min(count, 10))}


class HotkeyMatcher:
    """Consume trigger down/up/repeats; controls fire once on the down edge.

    Injected playback never changes physical state or recursively triggers a
    channel. A mapping may target multiple channels with one shared start time.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._bindings: dict[Shortcut, Trigger] = {}
        self._down: set[int] = set()
        self._consumed: set[int] = set()
        self._pending: list[tuple[Shortcut, Trigger]] = []

    def configure(self, bindings: dict[Shortcut, Trigger]) -> None:
        with self._lock:
            self._bindings = dict(bindings)
            self._pending.clear()

    def physical_keys(self) -> frozenset[int]:
        """Physical holds forwarded to the target, excluding consumed shortcuts."""
        with self._lock:
            return frozenset(self._down - self._consumed)

    def seed_physical_keys(self, keys: frozenset[int]) -> None:
        with self._lock:
            self._down = set(keys)

    def handle(self, vk: int, is_down: bool, *, injected: bool = False, active: bool = True) -> tuple[bool, tuple[Trigger, ...]]:
        if injected:
            return False, ()
        with self._lock:
            repeated = vk in self._down
            if is_down:
                self._down.add(vk)
            else:
                self._down.discard(vk)
            suppress = vk in self._consumed
            if not is_down:
                self._consumed.discard(vk)
            if not active:
                self._pending.clear()
                return suppress, ()
            held_modifiers = frozenset(MODIFIERS[key] for key in self._down if key in MODIFIERS)
            if is_down and not repeated:
                if vk == 0x1B:
                    self._consumed.add(vk)
                    self._pending.clear()
                    return True, (Trigger(stop_all=True),)
                shortcut = Shortcut(vk, held_modifiers)
                trigger = self._bindings.get(shortcut)
                if trigger:
                    self._consumed.add(vk)
                    if trigger.action != "play":
                        return True, (trigger,)
                    if not any(item[0] == shortcut for item in self._pending):
                        self._pending.append((shortcut, trigger))
                    suppress = True
            fired = []
            pending = []
            for shortcut, trigger in self._pending:
                # Wait for *all* modifiers, including any added after the trigger.
                if shortcut.key not in self._down and not held_modifiers:
                    fired.append(trigger)
                else:
                    pending.append((shortcut, trigger))
            self._pending = pending
            return suppress, tuple(fired)
