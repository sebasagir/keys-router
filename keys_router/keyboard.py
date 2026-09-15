"""Shared key ownership and modifier-safe chord packets."""

from dataclasses import dataclass
import itertools
from typing import Callable, Protocol


@dataclass(frozen=True)
class KeyStroke:
    key: int
    modifiers: frozenset[int] = frozenset()


KeyInput = str | KeyStroke


@dataclass(frozen=True)
class KeyTransition:
    key: int
    down: bool


class Transport(Protocol):
    def map_characters(self, keys: tuple[KeyInput, ...]) -> tuple[KeyStroke, ...]: ...
    def held_modifiers(self) -> frozenset[int]: ...
    def send(self, transitions: list[KeyTransition]) -> None: ...


class KeyEmitter:
    """One mixer for every channel, with a token for each active chord.

    Modifiers are set at each key-down, then restored in the same atomic packet.
    Overlapping instances of a key retrigger it, but an older chord's release
    cannot release a key still owned by a newer chord. A chord containing both
    'a' and 'A' retriggers that physical key with the respective modifier state.
    """

    def __init__(self, transport: Transport, *, physical_keys: Callable[[], frozenset[int]] = frozenset):
        self.transport = transport
        self.physical_keys = physical_keys
        self._counter = itertools.count()
        self._tokens: dict[int, set[int]] = {}
        self._owners: dict[int, set[int]] = {}
        self._recovery: list[KeyTransition] | None = None

    def press(self, keys: tuple[KeyInput, ...]) -> int:
        if self._recovery is not None:
            self.release_all()
        strokes = self.transport.map_characters(keys)
        original = set(self.transport.held_modifiers())
        modifiers = set(original)
        packet: list[KeyTransition] = []
        pressed: set[int] = set()
        token = next(self._counter)

        def set_modifiers(wanted: set[int]) -> None:
            packet.extend(KeyTransition(key, False) for key in sorted(modifiers - wanted))
            packet.extend(KeyTransition(key, True) for key in sorted(wanted - modifiers))
            modifiers.clear()
            modifiers.update(wanted)

        for stroke in dict.fromkeys(strokes):
            set_modifiers(set(stroke.modifiers))
            if (stroke.key in self._owners or stroke.key in pressed) and stroke.key not in self.physical_keys():
                packet.append(KeyTransition(stroke.key, False))
            packet.append(KeyTransition(stroke.key, True))
            pressed.add(stroke.key)
        set_modifiers(original)
        self._tokens[token] = pressed
        for key in pressed:
            self._owners.setdefault(key, set()).add(token)
        try:
            self.transport.send(packet)
        except Exception:
            # SendInput may insert only part of a packet. Release every key we
            # might have pressed and restore the original modifier state.
            all_modifiers = {key for stroke in strokes for key in stroke.modifiers} | original
            cleanup = [KeyTransition(key, False) for key in sorted(self._owners)]
            cleanup += [KeyTransition(key, False) for key in sorted(all_modifiers)]
            cleanup += [KeyTransition(key, True) for key in sorted(original)]
            self._recovery = cleanup
            try:
                self.release_all()
            except Exception:
                pass  # Retain recovery for stop/close to retry; report the first failure.
            raise
        return token

    def release(self, token: int) -> None:
        keys = self._tokens.get(token)
        if keys is None:
            return
        physical = self.physical_keys()
        packet = [KeyTransition(key, False) for key in sorted(keys) if self._owners[key] == {token} and key not in physical]
        self.transport.send(packet)
        self._tokens.pop(token)
        for key in keys:
            self._owners[key].discard(token)
            if not self._owners[key]:
                self._owners.pop(key)

    def release_all(self) -> None:
        packet = self._recovery if self._recovery is not None else [KeyTransition(key, False) for key in sorted(self._owners)]
        physical = self.physical_keys()
        self.transport.send([transition for transition in packet if transition.down or transition.key not in physical])
        self._owners.clear()
        self._tokens.clear()
        self._recovery = None
