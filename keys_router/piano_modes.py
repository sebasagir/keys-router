"""Sheet dialects compiled to the same absolute playback timeline.

PlayPianoSheets behavior was checked against its public player on 2026-09-12;
see docs/piano-modes.md. This is notation/timing compatibility, not an audio engine.
"""

from dataclasses import dataclass
import math

from .keyboard import KeyInput, KeyStroke
from .sheet import parse_sheet
from .timing import TimedEvent, TimingPolicy


PIANO_MODES = {"current": "Current", "playpianosheets": "PlayPianoSheets", "88keys": "88Keys"}
PLAYPIANOSHEETS_KEYS = frozenset(
    "1234567890qwertyuiopasdfghjklzxcvbnm"
    "!@$%^*(QWETYIOPSDGHJLZCVB"
)
# The screenshot's underlined keys: A0-B1 (1..t) and C#7-C8 (y..j).
# These are Ctrl-only physical keys, including the extended black notes.
CTRL_88_KEYS = {
    key: KeyStroke(ord(key.upper()), frozenset({0xA2}))
    for key in "1234567890qwertyuiopasdfghj"
}
# Match the site's 50 ms fast step at its normal 300 ms interval, but derive it
# from BPM so multiplying a channel's tempo scales the entire sheet uniformly.
FAST_STEPS_PER_BEAT = 6


@dataclass(frozen=True)
class SheetTimeline:
    events: tuple[TimedEvent, ...]
    # Current mode finishes after its last short key hold, as before.
    duration: float | None = None


def build_timeline(text: str, bpm: float, mode: str = "current", *, policy: TimingPolicy = TimingPolicy()) -> SheetTimeline:
    if mode == "current":
        return SheetTimeline(policy.schedule(parse_sheet(text), bpm))
    if mode not in ("playpianosheets", "88keys"):
        raise ValueError(f"Unknown piano mode: {mode}")
    policy.schedule((), bpm)  # Share positive, finite BPM validation.
    return _playpianosheets_timeline(text, bpm, extended=mode == "88keys")


def _ctrl_note(key: str) -> KeyStroke:
    try:
        return CTRL_88_KEYS[key]
    except KeyError:
        raise ValueError(
            f"88Keys has no Ctrl note for {key!r}. Use 1-0, qwertyuiop or asdfghj "
            "after ':', and end Ctrl notes with an apostrophe (') before regular notes."
        ) from None


def _extended_group_keys(text: str, *, ctrl: bool = False) -> tuple[KeyInput, ...]:
    keys = []
    for char in text:
        if char == ":":
            ctrl = True
        elif char == "'":
            ctrl = False
        elif char.isspace():
            continue
        elif char in "[]{}":
            raise ValueError("88Keys chords and fast groups cannot be nested.")
        elif ctrl:
            keys.append(_ctrl_note(char))
        elif char in PLAYPIANOSHEETS_KEYS:
            keys.append(char)
    return tuple(keys)


def _playpianosheets_timeline(text: str, bpm: float, *, extended: bool = False) -> SheetTimeline:
    text = text.translate(str.maketrans({"|": "-", "–": "--", "—": "--"}))
    events = []
    beats = 0
    fast_steps = 0
    index = 0
    ctrl = False

    def offset() -> float:
        return (beats + fast_steps / FAST_STEPS_PER_BEAT) * 60.0 / bpm

    while index < len(text):
        char = text[index]
        if char in " \t\r\n" or (extended and char.isspace()):
            index += 1
            continue
        if text.startswith("/*", index):
            end = text.find("*/", index + 2)
            if end != -1:
                index = end + 2
                continue
        if extended and char in ":'":
            ctrl = char == ":"
            index += 1
            continue
        if char in "[{":
            closing = "]" if char == "[" else "}"
            end = text.find(closing, index + 1)
            if end != -1:
                content = text[index + 1:end]
                keys = (_extended_group_keys(content, ctrl=ctrl) if extended else
                        tuple(key for key in content if key in PLAYPIANOSHEETS_KEYS))
                ctrl = False  # A group closes its Ctrl scope; it cannot leak to the next note.
                if char == "[":
                    if keys:
                        events.append(TimedEvent(offset(), keys))
                    beats += 1
                else:
                    # A fast group divides each ordinary interval into six steps.
                    for key in keys:
                        events.append(TimedEvent(offset(), (key,)))
                        fast_steps += 1
                index = end + 1
                continue
            if extended:
                raise ValueError(f"88Keys group starting at character {index + 1} is missing {closing!r}.")
        if extended and char in "]}":
            raise ValueError(f"Unexpected {char!r} at character {index + 1} in 88Keys sheet.")
        if extended and ctrl and char != "-":
            events.append(TimedEvent(offset(), (_ctrl_note(char),)))
        elif char in PLAYPIANOSHEETS_KEYS:
            events.append(TimedEvent(offset(), (char,)))
        # A dash is a silent interval. Unmapped single glyphs also consume an
        # interval in the site player, but must never be sent to the target app.
        beats += 1
        index += 1

    duration = offset()
    if not math.isfinite(duration):
        raise ValueError("Tempo is too small for this sheet's playback timeline.")
    return SheetTimeline(tuple(events), duration)
