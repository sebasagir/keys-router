"""Independent monotonic channel timelines, serviced by one nonblocking worker."""

from dataclasses import dataclass, field
import heapq
import itertools
import threading
import time
from typing import Callable, Protocol

from .model import Channel
from .sheet import parse_sheet
from .timing import TimedEvent, TimingPolicy


class KeyboardOutput(Protocol):
    def press(self, keys: tuple[str, ...]) -> int: ...
    def release(self, token: int) -> None: ...
    def release_all(self) -> None: ...


@dataclass
class Playback:
    channel_id: str
    start: float
    events: tuple[TimedEvent, ...]
    hold: float
    tokens: set[int] = field(default_factory=set)
    notes_done: bool = False


class Scheduler:
    def __init__(
        self,
        output: KeyboardOutput,
        on_state: Callable[[str, str], None] = lambda *_: None,
        *,
        clock: Callable[[], float] = time.monotonic,
        policy: TimingPolicy = TimingPolicy(),
        autostart: bool = True,
    ):
        self.output = output
        self.on_state = on_state
        self.clock = clock
        self.policy = policy
        self._condition = threading.Condition(threading.RLock())
        self._runs: dict[str, Playback] = {}
        self._queue: list[tuple[float, int, Playback, str, int]] = []
        self._sequence = itertools.count()
        self._closed = False
        self._thread = None
        if autostart:
            self._thread = threading.Thread(target=self._work, name="keys-router-playback", daemon=True)
            self._thread.start()

    def is_running(self, channel_id: str) -> bool:
        with self._condition:
            return channel_id in self._runs

    def start_many(self, channels: list[Channel], *, at: float | None = None) -> None:
        prepared = [(channel, self.policy.schedule(parse_sheet(channel.sheet), channel.bpm))
                    for channel in channels if channel.enabled]
        with self._condition:
            if self._closed:
                raise RuntimeError("Playback has already shut down.")
            start = self.clock() if at is None else at
            for channel, events in prepared:
                self._stop(channel.id)
                if not events:
                    self.on_state(channel.id, "Empty sheet")
                    continue
                # Short key holds are release events on the same timeline, never sleeps.
                run = Playback(channel.id, start, events, min(0.035, 15.0 / channel.bpm))
                self._runs[channel.id] = run
                self._push(start, run, "note", 0)
                self.on_state(channel.id, "Queued" if start > self.clock() else "Playing")
            self._condition.notify_all()

    def toggle_many(self, channels: list[Channel], *, at: float | None = None) -> None:
        with self._condition:
            enabled = [channel for channel in channels if channel.enabled]
            if enabled and all(channel.id in self._runs for channel in enabled):
                for channel in enabled:
                    self._stop(channel.id)
                self._condition.notify_all()
            else:
                self.start_many([channel for channel in enabled if channel.id not in self._runs], at=at)

    def stop(self, channel_id: str) -> None:
        with self._condition:
            self._stop(channel_id)
            self._condition.notify_all()

    def _stop(self, channel_id: str) -> None:
        run = self._runs.pop(channel_id, None)
        if run is not None:
            try:
                for token in run.tokens:
                    self.output.release(token)
            except Exception as error:
                self._fail(error)
                self.on_state(channel_id, f"Error: {error}")
            else:
                self.on_state(channel_id, "Stopped")
        # Keep cancelled, long-delayed starts from retaining sheets in memory.
        self._queue = [item for item in self._queue if self._runs.get(item[2].channel_id) is item[2]]
        heapq.heapify(self._queue)

    def stop_all(self) -> None:
        with self._condition:
            channel_ids = list(self._runs)
            self._runs.clear()
            self._queue.clear()
            try:
                self.output.release_all()
            except Exception as error:
                for channel_id in channel_ids:
                    self.on_state(channel_id, f"Error: {error}")
            else:
                for channel_id in channel_ids:
                    self.on_state(channel_id, "Stopped")
            self._condition.notify_all()

    def _push(self, deadline: float, run: Playback, kind: str, value: int) -> None:
        heapq.heappush(self._queue, (deadline, next(self._sequence), run, kind, value))

    def _dispatch(self, run: Playback, kind: str, value: int) -> None:
        if self._runs.get(run.channel_id) is not run:
            return
        if kind == "note":
            token = self.output.press(run.events[value].keys)
            run.tokens.add(token)
            self._push(self.clock() + run.hold, run, "release", token)
            if value == 0:
                self.on_state(run.channel_id, "Playing")
            next_index = value + 1
            if next_index < len(run.events):
                self._push(run.start + run.events[next_index].offset, run, "note", next_index)
            else:
                run.notes_done = True
        else:
            self.output.release(value)
            run.tokens.discard(value)
            if run.notes_done and not run.tokens:
                self._runs.pop(run.channel_id)
                self.on_state(run.channel_id, "Finished")

    def _fail(self, error: Exception) -> None:
        channel_ids = list(self._runs)
        self._runs.clear()
        self._queue.clear()
        try:
            self.output.release_all()
        except Exception:
            pass  # Report the original output failure even if cleanup also failed.
        for channel_id in channel_ids:
            self.on_state(channel_id, f"Error: {error}")

    def run_due(self) -> None:
        """Service due events; also usable with an external event loop or fake clock."""
        with self._condition:
            while self._queue and self._queue[0][0] <= self.clock():
                _, _, run, kind, value = heapq.heappop(self._queue)
                try:
                    self._dispatch(run, kind, value)
                except Exception as error:
                    self._fail(error)

    def _work(self) -> None:
        with self._condition:
            while not self._closed:
                self.run_due()
                delay = max(0.0, self._queue[0][0] - self.clock()) if self._queue else None
                self._condition.wait(delay)

    def close(self) -> None:
        with self._condition:
            self._closed = True
            self.stop_all()
            self._condition.notify_all()
        if self._thread is not None:
            self._thread.join(timeout=2)
