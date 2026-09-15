"""88Keys parsing and playback, with simulated output only."""

import unittest

from keys_router.keyboard import KeyEmitter, KeyStroke, KeyTransition
from keys_router.model import Channel
from keys_router.piano_modes import CTRL_88_KEYS, PLAYPIANOSHEETS_KEYS, build_timeline
from keys_router.scheduler import Scheduler
from tests.test_keyboard import FakeTransport
from tests.test_scheduler import Clock, Recorder


def ctrl(key):
    return KeyStroke(ord(key.upper()), frozenset({0xA2}))


class EightyEightKeysTests(unittest.TestCase):
    def plan(self, text, bpm=200):
        return build_timeline(text, bpm, "88keys")

    def test_screenshot_has_27_ctrl_notes_in_addition_to_regular_61(self):
        # A0-B1 and C#7-C8, in ascending semitone order from the screenshot.
        low = "1234567890qwert"
        high = "yuiopasdfghj"
        self.assertEqual(len(PLAYPIANOSHEETS_KEYS) + len(CTRL_88_KEYS), 88)
        self.assertEqual(tuple(CTRL_88_KEYS), tuple(low + high))
        plan = self.plan(" ".join(f":{key}'" for key in low + high))
        self.assertEqual([event.keys for event in plan.events], [(ctrl(key),) for key in low + high])
        self.assertEqual(len(set(CTRL_88_KEYS.values())), 27)
        # Extended black notes are Ctrl-only, not Ctrl+Shift.
        for key in "2570wryiadg":
            self.assertEqual(CTRL_88_KEYS[key].modifiers, {0xA2})

    def test_ordinary_sheets_keep_playpianosheets_notes_and_timing(self):
        sheets = ["aoutuafhllfsiOadfsadou", "[aW!] {abc} -- m", "-a|b—c–--",
                  "/*comment*/\nabc", "a♥[#&a?]{#&s?}", "", "[]{}", "---"]
        for text in sheets:
            for bpm in (100, 200, 400):
                with self.subTest(text=text, bpm=bpm):
                    self.assertEqual(self.plan(text, bpm), build_timeline(text, bpm, "playpianosheets"))

    def test_spaces_and_line_breaks_change_neither_notes_nor_timing(self):
        for sheet in ("aoutuafhllfsiOadfsadou", ":13'a--b", "[a:13'b]{:yj'q}--m"):
            with self.subTest(sheet=sheet):
                self.assertEqual(self.plan(sheet), self.plan(" \t\r\n\u00a0\u2009".join(sheet)))

    def test_double_dash_is_exactly_two_single_rests_at_each_bpm(self):
        for bpm in (100, 120, 200, 400):
            with self.subTest(bpm=bpm):
                beat = 60 / bpm
                self.assertEqual(self.plan("a--b", bpm), self.plan("a - - b", bpm))
                self.assertAlmostEqual(self.plan("ab", bpm).events[1].offset, beat)
                self.assertAlmostEqual(self.plan("a-b", bpm).events[1].offset, 2 * beat)
                self.assertAlmostEqual(self.plan("a--b", bpm).events[1].offset, 3 * beat)
                self.assertAlmostEqual(self.plan("--", bpm).duration, 2 * beat)

    def test_low_high_boundaries_do_not_transpose_ordinary_notes(self):
        plan = self.plan(":1' :t' :y' :j' 1m")
        self.assertEqual([event.keys for event in plan.events],
                         [(ctrl("1"),), (ctrl("t"),), (ctrl("y"),), (ctrl("j"),), ("1",), ("m",)])

    def test_ctrl_scope_ends_at_apostrophe_or_group_end_not_whitespace(self):
        plan = self.plan(":1 3'a [:1 3]b {:y j}m")
        self.assertEqual([event.keys for event in plan.events],
                         [(ctrl("1"),), (ctrl("3"),), ("a",), (ctrl("1"), ctrl("3")),
                          ("b",), (ctrl("y"),), (ctrl("j"),), ("m",)])

    def test_ctrl_run_can_contain_rests_and_comments_without_extra_steps(self):
        self.assertEqual(self.plan(":1-/* explanation */3'a"), self.plan(":1-3'a"))
        plan = self.plan(":1-3'a")
        self.assertEqual([event.keys for event in plan.events], [(ctrl("1"),), (ctrl("3"),), ("a",)])
        self.assertEqual([event.offset for event in plan.events], [0, .6, .9])

    def test_ctrl_prefix_on_a_group_ends_with_that_group(self):
        self.assertEqual(self.plan(":[13]a :{yj}m"), self.plan("[:13]a {:yj}m"))

    def test_mixed_chords_fast_groups_and_rests_share_bpm_clock(self):
        for bpm in (100, 200, 400):
            with self.subTest(bpm=bpm):
                plan = self.plan("[:13'aW] {:yj'q} -- m", bpm)
                self.assertEqual([event.keys for event in plan.events],
                                 [(ctrl("1"), ctrl("3"), "a", "W"), (ctrl("y"),),
                                  (ctrl("j"),), ("q",), ("m",)])
                for event, beats in zip(plan.events, (0, 1, 7 / 6, 4 / 3, 3.5)):
                    self.assertAlmostEqual(event.offset, beats * 60 / bpm)
                self.assertAlmostEqual(plan.duration, 4.5 * 60 / bpm)

    def test_invalid_explicit_ctrl_notes_are_reported_not_changed_or_skipped(self):
        for sheet in (":k", ":K", ":!", ":é", ":♥", "[:1k]", "{:yjK}"):
            with self.subTest(sheet=sheet), self.assertRaisesRegex(ValueError, "88Keys has no Ctrl note"):
                self.plan(sheet)

    def test_invalid_groups_are_reported_before_playback(self):
        for sheet in ("[:1", "{:j", "[a[:1]]", "{a[:1]}", "a]", "a}"):
            with self.subTest(sheet=sheet), self.assertRaises(ValueError):
                self.plan(sheet)

    def test_empty_ctrl_markers_do_not_type_or_add_time(self):
        self.assertEqual(self.plan(":'"), self.plan(""))
        self.assertEqual(self.plan("[:']{:}a"), self.plan("[]{}a"))


class EightyEightPlaybackTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.transport = FakeTransport()
        self.output = KeyEmitter(self.transport)
        self.scheduler = Scheduler(self.output, clock=self.clock, autostart=False)
        self.addCleanup(self.scheduler.close)

    def test_mixed_chord_sets_ctrl_only_on_extended_notes_then_restores_user_modifier(self):
        self.transport.down.add(0xA1)  # A physically held right Shift.
        self.scheduler.start_many([Channel(id="one", sheet="[a:1'W]", bpm=120)], piano_mode="88keys")
        self.scheduler.run_due()
        self.assertEqual(self.transport.packets[0], [
            KeyTransition(0xA1, False), KeyTransition(ord("A"), True),
            KeyTransition(0xA2, True), KeyTransition(ord("1"), True),
            KeyTransition(0xA2, False), KeyTransition(0xA0, True), KeyTransition(ord("W"), True),
            KeyTransition(0xA0, False), KeyTransition(0xA1, True),
        ])
        self.assertEqual(self.transport.held_modifiers(), {0xA1})
        self.scheduler.stop_all()
        self.assertEqual(self.transport.down, {0xA1})

    def test_regular_and_ctrl_version_of_same_key_retrigger_with_shared_ownership(self):
        self.scheduler.start_many([
            Channel(id="first", sheet="[:1'1:1]--", bpm=120),
            Channel(id="second", sheet=":1'--", bpm=60),
        ], piano_mode="88keys")
        self.scheduler.run_due()
        downs = [item for item in self.transport.packets[0] if item.key == ord("1")]
        self.assertEqual(downs, [KeyTransition(ord("1"), True), KeyTransition(ord("1"), False),
                                KeyTransition(ord("1"), True)])
        self.scheduler.stop("first")
        self.assertEqual(self.transport.down, {ord("1")})
        self.scheduler.stop("second")
        self.assertFalse(self.transport.down)

    def test_pause_mute_and_stop_release_ctrl_notes_without_touching_other_channel(self):
        self.scheduler.start_many([
            Channel(id="low", sheet=":1'--:t'", bpm=120),
            Channel(id="high", sheet=":y'--:j'", bpm=60),
        ], piano_mode="88keys")
        self.scheduler.run_due()
        self.scheduler.set_paused("low", True)
        self.assertEqual(self.transport.down, {ord("Y")})
        self.scheduler.set_muted("high", True)
        self.assertFalse(self.transport.down)
        self.clock.value += 10
        self.scheduler.run_due()
        self.scheduler.stop_all()
        self.assertFalse(self.transport.down)
        self.assertFalse(self.output._owners)

    def test_partial_ctrl_output_failure_cleans_up_notes_and_modifiers(self):
        self.transport.fail_next = True
        self.scheduler.start_many([Channel(id="bad", sheet=":1'")], piano_mode="88keys")
        self.scheduler.run_due()
        self.assertFalse(self.transport.down)
        self.assertFalse(self.scheduler.is_running("bad"))

    def test_invalid_sheet_leaves_existing_playback_intact_and_starts_nothing(self):
        self.scheduler.start_many([Channel(id="existing", sheet=":1'--")], piano_mode="88keys")
        self.scheduler.run_due()
        packets = len(self.transport.packets)
        with self.assertRaisesRegex(ValueError, "no Ctrl note"):
            self.scheduler.start_many([Channel(id="existing", sheet="a"), Channel(id="bad", sheet=":k")],
                                      piano_mode="88keys")
        self.assertEqual(len(self.transport.packets), packets)
        self.assertTrue(self.scheduler.is_running("existing"))
        self.assertFalse(self.scheduler.is_running("bad"))

    def test_channels_keep_independent_tempos_for_extended_notes(self):
        recorder = Recorder(self.clock)
        scheduler = Scheduler(recorder, clock=self.clock, autostart=False)
        self.addCleanup(scheduler.close)
        scheduler.start_many([Channel(id="fast", sheet=":1'--:t'", bpm=120),
                              Channel(id="slow", sheet=":y'--:j'", bpm=60)], piano_mode="88keys")
        for elapsed in (0, .04, 1.5, 1.54, 3, 4):
            self.clock.value = 100 + elapsed
            scheduler.run_due()
        self.assertEqual(recorder.events, [(100, (ctrl("1"),)), (100, (ctrl("y"),)),
                                           (101.5, (ctrl("t"),)), (103, (ctrl("j"),))])
        self.assertFalse(recorder.tokens)
