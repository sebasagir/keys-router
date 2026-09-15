"""The MVP spacing rule lives here so notation can evolve separately."""

from dataclasses import dataclass
import math

from .keyboard import KeyInput
from .sheet import SheetEvent


@dataclass(frozen=True)
class TimedEvent:
    offset: float
    keys: tuple[KeyInput, ...]


@dataclass(frozen=True)
class TimingPolicy:
    adjacent_beats: float = 0.5
    separated_beats: float = 1.0

    def schedule(self, events: tuple[SheetEvent, ...], bpm: float) -> tuple[TimedEvent, ...]:
        if not math.isfinite(bpm) or bpm <= 0:
            raise ValueError("Tempo must be a positive, finite number.")
        # Accumulate musical units, not sleeps or rounded wall-clock times.
        beats = 0.0
        result = []
        for index, event in enumerate(events):
            if index:
                beats += self.separated_beats if event.separated else self.adjacent_beats
            result.append(TimedEvent(beats * 60.0 / bpm, event.keys))
        return tuple(result)
