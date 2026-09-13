"""Sheet dialects compiled to the same absolute playback timeline.

PlayPianoSheets behavior was checked against its public player on 2026-09-12;
see docs/piano-modes.md. This is notation/timing compatibility, not an audio engine.
"""

from dataclasses import dataclass
import math

from .sheet import parse_sheet
from .timing import TimedEvent, TimingPolicy


PIANO_MODES = {"current": "Current", "playpianosheets": "PlayPianoSheets"}
PLAYPIANOSHEETS_KEYS = frozenset(
    "1234567890qwertyuiopasdfghjklzxcvbnm"
    "!@$%^*(QWETYIOPSDGHJLZCVB"
)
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
    if mode != "playpianosheets":
        raise ValueError(f"Unknown piano mode: {mode}")
    policy.schedule((), bpm)  # Share positive, finite BPM validation.
    return _playpianosheets_timeline(text, bpm)


def _playpianosheets_timeline(text: str, bpm: float) -> SheetTimeline:
    text = text.translate(str.maketrans({"|": "-", "–": "--", "—": "--"}))
    events = []
    beats = 0
    fast_steps = 0
    index = 0

    def offset() -> float:
        return (beats + fast_steps / FAST_STEPS_PER_BEAT) * 60.0 / bpm

    while index < len(text):
        char = text[index]
        if char in " \t\r\n":
            index += 1
            continue
        if text.startswith("/*", index):
            end = text.find("*/", index + 2)
            if end != -1:
                index = end + 2
                continue
        if char in "[{":
            closing = "]" if char == "[" else "}"
            end = text.find(closing, index + 1)
            if end != -1:
                keys = tuple(key for key in text[index + 1:end] if key in PLAYPIANOSHEETS_KEYS)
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
        if char in PLAYPIANOSHEETS_KEYS:
            events.append(TimedEvent(offset(), (char,)))
        # A dash is a silent interval. Unmapped single glyphs also consume an
        # interval in the site player, but must never be sent to the target app.
        beats += 1
        index += 1

    duration = offset()
    if not math.isfinite(duration):
        raise ValueError("Tempo is too small for this sheet's playback timeline.")
    return SheetTimeline(tuple(events), duration)
