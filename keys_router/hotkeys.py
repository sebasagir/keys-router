"""Shortcut parsing and physical-key matching, independent of Windows hooks."""

from dataclasses import dataclass
import threading


MODIFIERS = {
    0x10: "shift", 0xA0: "shift", 0xA1: "shift",
    0x11: "ctrl", 0xA2: "ctrl", 0xA3: "ctrl",
    0x12: "alt", 0xA4: "alt", 0xA5: "alt",
    0x5B: "win", 0x5C: "win",
}
KEYS = {**{f"f{i}": 0x6F + i for i in range(1, 25)},
        "space": 0x20, "tab": 0x09, "enter": 0x0D, "backspace": 0x08,
        "insert": 0x2D, "delete": 0x2E, "home": 0x24, "end": 0x23,
        "pageup": 0x21, "pagedown": 0x22, "up": 0x26, "down": 0x28,
        "left": 0x25, "right": 0x27}


@dataclass(frozen=True)
class Shortcut:
    key: int
    modifiers: frozenset[str] = frozenset()


def parse_shortcut(text: str) -> Shortcut:
    parts = [part.strip().lower() for part in text.split("+")]
    if not parts or not all(parts):
        raise ValueError("Use a key or shortcut such as F6, a, or Ctrl+Shift+1.")
    modifiers = []
    for part in parts[:-1]:
        part = {"control": "ctrl"}.get(part, part)
        if part not in ("ctrl", "alt", "shift") or part in modifiers:
            raise ValueError("Shortcut modifiers can be Ctrl, Alt, and Shift, once each.")
        modifiers.append(part)
    key = parts[-1]
    if key in ("esc", "escape"):
        raise ValueError("Escape is reserved for Stop all.")
    if len(key) == 1 and key in "abcdefghijklmnopqrstuvwxyz0123456789":
        vk = ord(key.upper())
    elif key in KEYS:
        vk = KEYS[key]
    else:
        raise ValueError("Choose A–Z, 0–9, F1–F24, or a named key such as Space.")
    return Shortcut(vk, frozenset(modifiers))


@dataclass(frozen=True)
class Trigger:
    channel_ids: tuple[str, ...] = ()
    stop_all: bool = False


class HotkeyMatcher:
    """Consume trigger down/up/repeats, and fire after its keys are released.

    Injected playback never changes physical state or recursively triggers a
    channel. A mapping may target multiple channels with one shared start time.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._bindings: dict[Shortcut, tuple[str, ...]] = {}
        self._down: set[int] = set()
        self._consumed: set[int] = set()
        self._pending: list[tuple[Shortcut, tuple[str, ...]]] = []

    def configure(self, bindings: dict[Shortcut, tuple[str, ...]]) -> None:
        with self._lock:
            self._bindings = dict(bindings)
            self._pending.clear()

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
                channel_ids = self._bindings.get(shortcut)
                if channel_ids:
                    self._consumed.add(vk)
                    if not any(item[0] == shortcut for item in self._pending):
                        self._pending.append((shortcut, channel_ids))
                    suppress = True
            fired = []
            pending = []
            for shortcut, channel_ids in self._pending:
                # Wait for *all* modifiers, including any added after the trigger.
                if shortcut.key not in self._down and not held_modifiers:
                    fired.append(Trigger(channel_ids))
                else:
                    pending.append((shortcut, channel_ids))
            self._pending = pending
            return suppress, tuple(fired)
