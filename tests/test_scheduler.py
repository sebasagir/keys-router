import itertools
import threading
import time
import unittest

from keys_router.model import Channel
from keys_router.scheduler import Scheduler


class Clock:
    value = 100.0

    def __call__(self):
        return self.value


class Recorder:
    def __init__(self, clock):
        self.clock = clock
        self.events = []
        self.tokens = set()
        self.next_token = itertools.count()
        self.fail = False

    def press(self, keys):
        if self.fail:
            raise OSError("output unavailable")
        token = next(self.next_token)
        self.tokens.add(token)
        self.events.append((self.clock(), keys))
        return token

    def release(self, token):
        self.tokens.discard(token)

    def release_all(self):
        self.tokens.clear()


class SchedulerTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.output = Recorder(self.clock)
        self.states = []
        self.scheduler = Scheduler(self.output, lambda *args: self.states.append(args), clock=self.clock, autostart=False)
        self.addCleanup(self.scheduler.close)

    def advance(self, amount):
        self.clock.value = 100 + amount
        self.scheduler.run_due()

    def test_two_channels_at_different_tempos_overlap(self):
        fast = Channel(id="fast", bpm=120, sheet="a b c")
        slow = Channel(id="slow", bpm=60, sheet="1 2 3")
        self.scheduler.start_many([fast, slow], at=100)
        for elapsed in (0, .04, .5, .54, 1, 1.04, 2, 2.04):
            self.advance(elapsed)
        self.assertEqual(self.output.events, [(100, ("a",)), (100, ("1",)), (100.5, ("b",)), (101, ("2",)), (101, ("c",)), (102, ("3",))])
        self.assertFalse(self.output.tokens)
        self.assertFalse(self.scheduler.is_running("slow"))

    def test_same_start_same_bpm_stay_aligned_through_long_sheet(self):
        self.scheduler.start_many([Channel(id="a", sheet=" ".join("a" * 2000), bpm=120), Channel(id="b", sheet=" ".join("b" * 2000), bpm=120)], at=100)
        for index in range(2000):
            self.advance(index * .5 + .007)  # Simulate an OS wakeup seven ms late.
        self.assertEqual(len(self.output.events), 4000)
        for index in range(2000):
            first, second = self.output.events[index * 2:index * 2 + 2]
            self.assertAlmostEqual(first[0], 100 + index * .5 + .007)
            self.assertEqual(first[0], second[0])

    def test_late_event_does_not_shift_next_deadline(self):
        self.scheduler.start_many([Channel(id="a", sheet="a b c", bpm=120)])
        for elapsed in (0, .61, 1):
            self.advance(elapsed)
        self.assertEqual([event[0] for event in self.output.events], [100, 100.61, 101])

    def test_stop_one_keeps_other_channel_and_releases_keys(self):
        self.scheduler.start_many([Channel(id="a", sheet="a b"), Channel(id="b", sheet="1 2")])
        self.advance(0)
        self.scheduler.stop("a")
        self.assertEqual(len(self.output.tokens), 1)
        self.advance(.5)
        self.assertEqual(self.output.events[-1][1], ("2",))
        self.assertTrue(self.scheduler.is_running("b"))

    def test_stop_and_restart_cancel_old_future_events(self):
        self.scheduler.start_many([Channel(id="a", sheet="a b")], at=103)
        self.scheduler.stop_all()
        self.scheduler.start_many([Channel(id="a", sheet="1 2")], at=101)
        for elapsed in (1, 1.5, 4):
            self.advance(elapsed)
        self.assertEqual([event[1] for event in self.output.events], [("1",), ("2",)])
        self.assertFalse(self.output.tokens)

    def test_empty_disabled_and_toggle(self):
        self.scheduler.start_many([Channel(id="empty"), Channel(id="off", sheet="a", enabled=False)])
        self.assertFalse(self.scheduler.is_running("empty"))
        self.assertFalse(self.scheduler.is_running("off"))
        channels = [Channel(id="a", sheet="a"), Channel(id="b", sheet="b")]
        self.scheduler.toggle_many(channels)
        self.assertTrue(self.scheduler.is_running("a"))
        self.scheduler.toggle_many(channels)
        self.advance(0)
        self.assertFalse(self.output.events)

    def test_output_error_stops_all_and_reports_failure(self):
        self.scheduler.start_many([Channel(id="a", sheet="a b"), Channel(id="b", sheet="1 2")])
        self.advance(0)
        self.output.fail = True
        self.advance(.5)
        self.assertFalse(self.output.tokens)
        self.assertFalse(self.scheduler.is_running("a"))
        self.assertTrue(any("output unavailable" in state for _, state in self.states))

    def test_worker_can_cancel_a_distant_start_promptly(self):
        output = Recorder(time.monotonic)
        scheduler = Scheduler(output)
        scheduler.start_many([Channel(sheet="a")], at=time.monotonic() + 3600)
        started = time.monotonic()
        scheduler.close()
        self.assertLess(time.monotonic() - started, .5)
        self.assertFalse(output.events)

    def test_real_worker_completes_without_gui_pumping(self):
        finished = threading.Event()
        output = Recorder(time.monotonic)
        scheduler = Scheduler(output, lambda _, state: finished.set() if state == "Finished" else None)
        self.addCleanup(scheduler.close)
        scheduler.start_many([Channel(sheet="ab", bpm=600)])
        self.assertTrue(finished.wait(1))
        self.assertEqual([event[1] for event in output.events], [("a",), ("b",)])
        self.assertFalse(output.tokens)

    def test_piano_mode_preserves_leading_and_trailing_rests(self):
        self.scheduler.start_many([Channel(id="site", sheet="-a--", bpm=200)], piano_mode="playpianosheets")
        self.advance(0)
        self.assertFalse(self.output.events)
        self.assertAlmostEqual(self.scheduler.snapshot("site").duration, 1.2)
        self.advance(.3)
        self.assertEqual(self.output.events[-1][1], ("a",))
        self.advance(.4)
        self.assertFalse(self.output.tokens)
        self.assertTrue(self.scheduler.is_running("site"))
        self.advance(1.2)
        self.assertFalse(self.scheduler.is_running("site"))

    def test_rest_only_piano_sheet_pauses_without_emitting_keys(self):
        self.scheduler.start_many([Channel(id="rest", sheet="--", bpm=200)], piano_mode="playpianosheets")
        self.advance(.2)
        self.scheduler.set_paused("rest", True)
        self.advance(10)
        self.assertTrue(self.scheduler.is_running("rest"))
        self.scheduler.set_paused("rest", False)
        self.advance(10.41)
        self.assertFalse(self.scheduler.is_running("rest"))
        self.assertFalse(self.output.events)

    def test_mode_fast_sequence_timing_scales_and_mute_drops_notes(self):
        self.scheduler.toggle_many([Channel(id="fast", sheet="{aaaa}b", bpm=400)], piano_mode="playpianosheets")
        self.advance(0)
        self.scheduler.set_muted("fast", True)
        self.advance(.05)
        self.scheduler.set_muted("fast", False)
        self.advance(.075)
        self.advance(.1)
        self.assertEqual([keys for _, keys in self.output.events], [("a",), ("a",), ("b",)])
        self.advance(.26)
        self.assertFalse(self.scheduler.is_running("fast"))
        self.assertFalse(self.output.tokens)
