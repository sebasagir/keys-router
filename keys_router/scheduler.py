"""Independent monotonic channel timelines, serviced by one nonblocking worker."""

from dataclasses import dataclass, field
import heapq
import itertools
import threading
import time
from typing import Callable, Protocol

from .keyboard import KeyInput
from .model import Channel
from .piano_modes import build_timeline
from .timing import TimedEvent, TimingPolicy


class KeyboardOutput(Protocol):
    def press(self, keys: tuple[KeyInput, ...]) -> int: ...
    def release(self, token: int) -> None: ...
    def release_all(self) -> None: ...


@dataclass
class Playback:
    channel_id: str
    start: float
    events: tuple[TimedEvent, ...]
    hold: float
    end_offset: float | None = None
    tokens: set[int] = field(default_factory=set)
    cursor: int = 0
    muted: bool = False
    paused_offset: float | None = None

    @property
    def duration(self) -> float:
        if self.end_offset is not None:
            return self.end_offset
        return self.events[-1].offset + self.hold

    def offset(self, now: float) -> float:
        return now - self.start if self.paused_offset is None else self.paused_offset

    def state(self, now: float) -> str:
        if self.paused_offset is not None:
            return "Paused + muted" if self.muted else "Paused"
        if self.offset(now) < 0:
            return "Queued + muted" if self.muted else "Queued"
        return "Muted" if self.muted else "Playing"


@dataclass(frozen=True)
class PlaybackSnapshot:
    channel_id: str
    position: float
    duration: float
    next_event: int
    muted: bool
    paused: bool
    state: str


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

    def snapshot(self, channel_id: str) -> PlaybackSnapshot | None:
        with self._condition:
            run = self._runs.get(channel_id)
            if run is None:
                return None
            now = self.clock()
            return PlaybackSnapshot(channel_id, min(run.duration, max(0.0, run.offset(now))),
                                    run.duration, run.cursor, run.muted,
                                    run.paused_offset is not None, run.state(now))

    def start_many(self, channels: list[Channel], *, at: float | None = None, piano_mode: str = "current") -> None:
        prepared = [(channel, build_timeline(channel.sheet, channel.bpm, piano_mode, policy=self.policy))
                    for channel in channels if channel.enabled]
        with self._condition:
            if self._closed:
                raise RuntimeError("Playback has already shut down.")
            start = self.clock() if at is None else at
            for channel, timeline in prepared:
                self._stop(channel.id)
                if not timeline.events and not timeline.duration:
                    self.on_state(channel.id, "Empty sheet")
                    continue
                # Short key holds are release events on the same timeline, never sleeps.
                run = Playback(channel.id, start, timeline.events, min(0.035, 15.0 / channel.bpm),
                               end_offset=timeline.duration)
                self._runs[channel.id] = run
                self._schedule(run)
                self.on_state(channel.id, run.state(self.clock()))
            self._condition.notify_all()

    def toggle_many(self, channels: list[Channel], *, at: float | None = None, piano_mode: str = "current") -> None:
        with self._condition:
            enabled = [channel for channel in channels if channel.enabled]
            if enabled and all(channel.id in self._runs for channel in enabled):
                for channel in enabled:
                    self._stop(channel.id)
                self._condition.notify_all()
            else:
                self.start_many([channel for channel in enabled if channel.id not in self._runs], at=at, piano_mode=piano_mode)

    def stop(self, channel_id: str) -> None:
        with self._condition:
            self._stop(channel_id)
            self._condition.notify_all()

    def set_muted(self, channel_id: str, muted: bool) -> None:
        self._control([channel_id], "mute", muted)

    def toggle_mute_many(self, channel_ids: tuple[str, ...]) -> None:
        self._control(channel_ids, "mute", None)

    def set_paused(self, channel_id: str, paused: bool) -> None:
        self._control([channel_id], "pause", paused)

    def toggle_pause_many(self, channel_ids: tuple[str, ...]) -> None:
        self._control(channel_ids, "pause", None)

    def _control(self, channel_ids, action: str, enabled: bool | None) -> None:
        with self._condition:
            # Settle the old state's due events before crossing the boundary.
            # In particular, overdue muted notes must be discarded BEFORE unmute.
            self.run_due()
            now = self.clock()
            for channel_id in dict.fromkeys(channel_ids):
                run = self._runs.get(channel_id)
                if run is None:
                    continue  # Controls never start or resurrect an idle channel.
                current = run.muted if action == "mute" else run.paused_offset is not None
                wanted = not current if enabled is None else enabled
                if wanted == current:
                    continue
                try:
                    if action == "mute":
                        run.muted = wanted
                    elif wanted:
                        run.paused_offset = run.offset(now)
                        self._queue = [item for item in self._queue if item[2] is not run]
                        heapq.heapify(self._queue)
                    else:
                        run.start = now - run.paused_offset
                        run.paused_offset = None
                        self._schedule(run)
                    if wanted:
                        self._release_tokens(run)
                    self.on_state(channel_id, run.state(now))
                except Exception as error:
                    self._fail(error)
                    break
            self._condition.notify_all()

    def _release_tokens(self, run: Playback) -> None:
        for token in run.tokens:
            self.output.release(token)
        run.tokens.clear()

    def _stop(self, channel_id: str) -> None:
        run = self._runs.pop(channel_id, None)
        if run is not None:
            try:
                self._release_tokens(run)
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

    def _schedule(self, run: Playback) -> None:
        if run.cursor < len(run.events):
            self._push(run.start + run.events[run.cursor].offset, run, "note", run.cursor)
        # Completion belongs to the logical timeline, even when all notes are muted
        # or a pause/mute boundary has already safety-released the final hold.
        self._push(run.start + run.duration, run, "finish", 0)

    def _dispatch(self, run: Playback, kind: str, value: int) -> None:
        if self._runs.get(run.channel_id) is not run or run.paused_offset is not None:
            return
        if kind == "note":
            if not run.muted:
                token = self.output.press(run.events[value].keys)
                run.tokens.add(token)
                self._push(run.start + run.events[value].offset + run.hold, run, "release", token)
            if value == 0:
                self.on_state(run.channel_id, run.state(self.clock()))
            run.cursor = value + 1
            if run.cursor < len(run.events):
                self._push(run.start + run.events[run.cursor].offset, run, "note", run.cursor)
        elif kind == "release":
            if value in run.tokens:
                self.output.release(value)
                run.tokens.discard(value)
        else:
            self._release_tokens(run)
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
