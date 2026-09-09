from dataclasses import replace
import unittest
from unittest.mock import patch

from keys_router.hotkeys import PLAY_KEYS, HotkeyMatcher, build_bindings, parse_play_key, parse_shortcut
from keys_router.keyboard import KeyEmitter, KeyTransition
from keys_router.model import Channel
from keys_router.scheduler import Scheduler
from tests.test_keyboard import FakeTransport
from tests.test_scheduler import Clock, Recorder


class PlaybackControlTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.output = Recorder(self.clock)
        self.states = []
        self.scheduler = Scheduler(self.output, lambda *args: self.states.append(args), clock=self.clock, autostart=False)
        self.addCleanup(self.scheduler.close)
        self.channel = Channel(id="melody", sheet="a b c", bpm=600)
        self.scheduler.start_many([self.channel])
        self.advance(0)

    def advance(self, elapsed):
        self.clock.value = 100 + elapsed
        self.scheduler.run_due()

    def test_mute_advances_and_unmute_never_catches_up(self):
        self.advance(.05)
        self.scheduler.set_muted("melody", True)
        # No worker wakeup during the muted interval: unmute itself must discard
        # overdue muted notes before restoring output.
        self.clock.value = 100.15
        self.scheduler.set_muted("melody", False)
        snapshot = self.scheduler.snapshot("melody")
        self.assertEqual(snapshot.next_event, 2)
        self.assertAlmostEqual(snapshot.position, .15)
        self.assertEqual(self.output.events, [(100, ("a",))])
        self.advance(.2)
        self.assertEqual(self.output.events, [(100, ("a",)), (100.2, ("c",))])

    def test_completes_while_muted_and_unmute_does_not_resurrect(self):
        self.scheduler.set_muted("melody", True)
        self.advance(.23)
        self.assertIsNone(self.scheduler.snapshot("melody"))
        self.assertIn(("melody", "Finished"), self.states)
        self.scheduler.set_muted("melody", False)
        self.assertEqual(self.output.events, [(100, ("a",))])
        self.assertFalse(self.output.tokens)

    def test_pause_freezes_cursor_and_resume_preserves_remaining_delay(self):
        self.advance(.05)
        self.scheduler.set_paused("melody", True)
        self.advance(5.05)
        snapshot = self.scheduler.snapshot("melody")
        self.assertTrue(snapshot.paused)
        self.assertAlmostEqual(snapshot.position, .05)
        self.assertEqual(snapshot.next_event, 1)
        self.scheduler.set_paused("melody", False)
        self.advance(5.099)
        self.assertEqual(len(self.output.events), 1)
        self.advance(5.101)
        self.assertEqual(self.output.events[-1][1], ("b",))
        self.assertAlmostEqual(self.output.events[-1][0], 105.101)
        self.assertEqual(sum(keys == ("a",) for _, keys in self.output.events), 1)

    def test_mute_and_pause_flags_are_independent(self):
        self.advance(.05)
        self.scheduler.set_paused("melody", True)
        self.scheduler.set_muted("melody", True)
        self.advance(3)
        snapshot = self.scheduler.snapshot("melody")
        self.assertEqual(snapshot.state, "Paused + muted")
        self.assertAlmostEqual(snapshot.position, .05)
        self.scheduler.set_muted("melody", False)
        self.assertTrue(self.scheduler.snapshot("melody").paused)
        self.scheduler.set_muted("melody", True)
        self.scheduler.set_paused("melody", False)
        self.advance(3.1)
        self.assertTrue(self.scheduler.snapshot("melody").muted)
        self.assertEqual(self.scheduler.snapshot("melody").next_event, 2)
        self.assertEqual(self.output.events, [(100, ("a",))])
        self.scheduler.set_muted("melody", False)
        self.advance(3.151)
        self.assertEqual(self.output.events[-1][1], ("c",))

    def test_control_transitions_release_holds_and_later_release_is_noop(self):
        self.advance(.01)
        with patch.object(self.output, "release", wraps=self.output.release) as release:
            self.scheduler.set_muted("melody", True)
            self.assertFalse(self.output.tokens)
            self.scheduler.set_muted("melody", False)
            self.assertEqual(len(self.output.events), 1)
            self.advance(.03)
            self.assertEqual(release.call_count, 1)
        self.advance(.1)
        self.scheduler.set_paused("melody", True)
        self.assertFalse(self.output.tokens)
        self.advance(8)
        self.scheduler.set_paused("melody", False)
        self.assertFalse(self.output.tokens)
        self.assertEqual(len(self.output.events), 2)  # Resume never re-presses b.

    def test_pausing_during_final_hold_preserves_completion_delay(self):
        self.scheduler.start_many([replace(self.channel, sheet="a")])
        self.advance(0)
        self.advance(.01)
        self.scheduler.set_paused("melody", True)
        self.advance(4)
        self.scheduler.set_paused("melody", False)
        self.advance(4.01)
        self.assertTrue(self.scheduler.is_running("melody"))
        self.advance(4.02)
        self.assertFalse(self.scheduler.is_running("melody"))

    def test_pausing_queued_start_preserves_remaining_countdown(self):
        self.scheduler.start_many([self.channel], at=103)
        self.advance(1)
        self.scheduler.set_paused("melody", True)
        self.advance(11)
        self.scheduler.set_paused("melody", False)
        before = len(self.output.events)
        self.advance(12.99)
        self.assertEqual(len(self.output.events), before)
        self.advance(13)
        self.assertEqual(len(self.output.events), before + 1)

    def test_one_channels_controls_do_not_change_another_tempo(self):
        self.scheduler.start_many([Channel(id="other", sheet="1 2 3", bpm=300)])
        self.advance(0)
        self.advance(.05)
        self.scheduler.set_muted("melody", True)
        self.scheduler.set_paused("melody", True)
        for elapsed in (.2, .4):
            self.advance(elapsed)
        self.assertEqual([(when, keys) for when, keys in self.output.events if keys[0].isdigit()],
                         [(100, ("1",)), (100.2, ("2",)), (100.4, ("3",))])
        self.assertAlmostEqual(self.scheduler.snapshot("melody").position, .05)

    def test_boundary_settles_due_event_once_before_pause(self):
        self.clock.value = 100.1
        self.scheduler.set_paused("melody", True)
        self.assertEqual([keys for _, keys in self.output.events], [("a",), ("b",)])
        self.advance(10)
        self.scheduler.set_paused("melody", False)
        self.advance(10.05)
        self.assertEqual(len(self.output.events), 2)
        self.advance(10.101)
        self.assertEqual(self.output.events[-1][1], ("c",))

    def test_stopping_paused_muted_and_restarting_resets_flags(self):
        self.scheduler.set_paused("melody", True)
        self.scheduler.set_muted("melody", True)
        self.scheduler.toggle_many([self.channel])  # Base key still means stop.
        self.assertIsNone(self.scheduler.snapshot("melody"))
        self.scheduler.toggle_many([self.channel])
        snapshot = self.scheduler.snapshot("melody")
        self.assertFalse(snapshot.paused)
        self.assertFalse(snapshot.muted)
        self.assertEqual(snapshot.next_event, 0)

    def test_release_error_stops_all_and_cleans_up(self):
        self.scheduler.start_many([Channel(id="other", sheet="1 2")])
        self.advance(0)
        self.advance(.01)
        with patch.object(self.output, "release", side_effect=OSError("cannot release")):
            self.scheduler.set_paused("melody", True)
        self.assertIsNone(self.scheduler.snapshot("melody"))
        self.assertIsNone(self.scheduler.snapshot("other"))
        self.assertFalse(self.output.tokens)
        self.assertTrue(any("cannot release" in state for _, state in self.states))


class BindingControlTests(unittest.TestCase):
    def setUp(self):
        self.channel = Channel(id="one", name="Melody", shortcut="k")

    def test_defaults_target_their_own_channel_on_keydown_without_repeat(self):
        matcher = HotkeyMatcher()
        matcher.configure(build_bindings([self.channel, Channel(id="two", shortcut="j")]))
        for modifier, action in ((0xA0, "mute"), (0xA3, "pause")):
            matcher.handle(modifier, True)
            suppress, triggers = matcher.handle(ord("K"), True)
            self.assertTrue(suppress)
            self.assertEqual(triggers[0].channel_ids, ("one",))
            self.assertEqual(triggers[0].action, action)
            self.assertEqual(matcher.handle(ord("K"), True), (True, ()))
            self.assertEqual(matcher.handle(ord("K"), False), (True, ()))
            self.assertEqual(matcher.handle(modifier, False), (False, ()))
        self.assertEqual(matcher.handle(ord("K"), True), (True, ()))
        self.assertEqual(matcher.handle(ord("K"), False)[1][0].action, "play")

    def test_injected_controls_never_toggle_or_change_physical_tracking(self):
        matcher = HotkeyMatcher()
        matcher.configure(build_bindings([self.channel]))
        matcher.handle(0xA0, True, injected=True)
        self.assertEqual(matcher.handle(ord("K"), True, injected=True), (False, ()))
        self.assertFalse(matcher.physical_keys())

    def test_explicit_bindings_override_derived_defaults(self):
        bindings = build_bindings([replace(self.channel, mute_shortcut="Alt+m", pause_shortcut="Ctrl+n")])
        self.assertEqual(bindings[parse_shortcut("Alt+m")].action, "mute")
        self.assertEqual(bindings[parse_shortcut("Ctrl+n")].action, "pause")
        self.assertNotIn(parse_shortcut("Shift+k"), bindings)

    def test_play_keys_are_exactly_digits_and_lowercase_unmodified_letters(self):
        for key in PLAY_KEYS:
            self.assertEqual(parse_play_key(key).key, ord(key.upper()))
        for shortcut in ("Ctrl+k", "Shift+k", "Alt+k", "F6", "K", "!", "Space"):
            with self.subTest(shortcut=shortcut), self.assertRaises(ValueError):
                build_bindings([replace(self.channel, shortcut=shortcut, mute_shortcut="Alt+m", pause_shortcut="Ctrl+n")])

    def test_collisions_within_and_between_channels_are_reported(self):
        cases = [
            [self.channel, Channel(name="Other", shortcut="k")],
            [replace(self.channel, mute_shortcut="k")],
            [self.channel, Channel(name="Other", shortcut="j", mute_shortcut="Shift+k")],
            [self.channel, Channel(name="Other", shortcut="j", pause_shortcut="Shift+k")],
        ]
        for channels in cases:
            with self.subTest(channels=channels), self.assertRaisesRegex(ValueError, "conflicts"):
                build_bindings(channels)

    def test_disabled_channels_do_not_reserve_shortcuts(self):
        bindings = build_bindings([self.channel, replace(self.channel, id="other", enabled=False)])
        self.assertEqual(len(bindings), 3)


class PhysicalInputSafetyTests(unittest.TestCase):
    def test_safety_release_preserves_user_holds_and_other_channel_ownership(self):
        transport = FakeTransport()
        physical = {ord("A"), 0xA3}
        output = KeyEmitter(transport, physical_keys=lambda: frozenset(physical))
        first = output.press(tuple("ab"))
        second = output.press(tuple("bc"))
        transport.packets.clear()
        output.release(first)
        self.assertFalse(any(event == KeyTransition(ord("A"), False) for packet in transport.packets for event in packet))
        self.assertTrue({ord("A"), ord("B"), ord("C")} <= transport.down)
        output.release(second)
        self.assertEqual(transport.down, {ord("A")})
        self.assertFalse(output._owners)

    def test_a_consumed_control_key_does_not_block_synthetic_safety_release(self):
        matcher = HotkeyMatcher()
        matcher.configure(build_bindings([Channel(shortcut="k")]))
        transport = FakeTransport()
        output = KeyEmitter(transport, physical_keys=matcher.physical_keys)
        token = output.press(("k",))
        matcher.handle(0xA2, True)
        matcher.handle(ord("K"), True)
        self.assertEqual(matcher.physical_keys(), {0xA2})
        output.release(token)
        self.assertNotIn(ord("K"), transport.down)

    def test_stop_all_also_preserves_a_user_key_pressed_during_playback(self):
        transport = FakeTransport()
        physical = set()
        output = KeyEmitter(transport, physical_keys=lambda: frozenset(physical))
        output.press(tuple("ab"))
        physical.add(ord("A"))
        output.release_all()
        self.assertEqual(transport.down, {ord("A")})
        self.assertFalse(output._owners)
