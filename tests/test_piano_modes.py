import unittest

from keys_router.piano_modes import PLAYPIANOSHEETS_KEYS, build_timeline
from keys_router.sheet import parse_sheet
from keys_router.timing import TimingPolicy


class PianoModeTests(unittest.TestCase):
    def plan(self, text, bpm=200):
        return build_timeline(text, bpm, "playpianosheets")

    def assert_offsets(self, plan, expected):
        self.assertEqual(len(plan.events), len(expected))
        for event, offset in zip(plan.events, expected):
            self.assertAlmostEqual(event.offset, offset)

    def test_current_mode_preserves_parser_and_custom_timing(self):
        text = "[aW]b - {as} ?"
        policy = TimingPolicy(adjacent_beats=.25, separated_beats=2)
        plan = build_timeline(text, 120, policy=policy)
        self.assertEqual(plan.events, policy.schedule(parse_sheet(text), 120))
        self.assertIsNone(plan.duration)

    def test_spacing_and_line_breaks_do_not_change_note_timing(self):
        plan = self.plan("a b\r\n\t c")
        self.assertEqual(plan, self.plan("abc"))
        self.assert_offsets(plan, [0, .3, .6])
        self.assertAlmostEqual(plan.duration, .9)

    def test_visual_pianos_trial_uses_dash_rests_not_spacing(self):
        # User-confirmed PlayPianoSheets notation, to be tried in Visual Pianos.
        # This does not assert parity with the game's built-in >auto parser.
        for bpm in (100, 200, 400):
            beat = 60 / bpm
            with self.subTest(bpm=bpm):
                self.assertEqual(self.plan("ab", bpm), self.plan("a  \n\tb", bpm))
                self.assert_offsets(self.plan("ab", bpm), [0, beat])
                self.assert_offsets(self.plan("a-b", bpm), [0, 2 * beat])
                self.assert_offsets(self.plan("a--b", bpm), [0, 3 * beat])
                self.assertAlmostEqual(self.plan("a--", bpm).duration, 3 * beat)
                self.assertEqual(self.plan("a - - b", bpm), self.plan("a--b", bpm))

    def test_visual_pianos_trial_keeps_chords_fast_steps_and_rests_distinct(self):
        for bpm in (100, 200, 400):
            beat = 60 / bpm
            with self.subTest(bpm=bpm):
                plan = self.plan("[ab] {cd} -- e", bpm)
                self.assertEqual([event.keys for event in plan.events],
                                 [("a", "b"), ("c",), ("d",), ("e",)])
                self.assert_offsets(plan, [0, beat, beat * 7 / 6, beat * 10 / 3])
                self.assertAlmostEqual(plan.duration, beat * 13 / 3)

    def test_chords_and_fast_groups(self):
        plan = self.plan("[a W]{as}b")
        self.assertEqual([event.keys for event in plan.events], [("a", "W"), ("a",), ("s",), ("b",)])
        self.assert_offsets(plan, [0, .3, .35, .4])
        self.assertAlmostEqual(plan.duration, .7)

    def test_bpm_scales_fast_groups_and_rests_with_the_rest_of_sheet(self):
        normal = self.plan("a{as}-[bW]--")
        for bpm in (100, 400):
            plan = self.plan("a{as}-[bW]--", bpm)
            self.assert_offsets(plan, [event.offset * 200 / bpm for event in normal.events])
            self.assertAlmostEqual(plan.duration, normal.duration * 200 / bpm)

    def test_leading_trailing_and_normalized_rests(self):
        plan = self.plan("-a|b—c–--")
        self.assert_offsets(plan, [.3, .9, 1.8])
        self.assertAlmostEqual(plan.duration, 3.3)
        rests = self.plan("---")
        self.assertFalse(rests.events)
        self.assertAlmostEqual(rests.duration, .9)

    def test_comments_do_not_type_text_or_add_time(self):
        self.assertEqual(self.plan("a/* tempo 900 \n abc */b"), self.plan("ab"))
        self.assertEqual(self.plan(" \n/*nothing*/\t{}").duration, 0)

    def test_unknown_symbols_are_silent_and_filtered_inside_groups(self):
        plan = self.plan("a♥[#&a?]{#&s?}")
        self.assertEqual([event.keys for event in plan.events], [("a",), ("a",), ("s",)])
        self.assert_offsets(plan, [0, .6, .9])
        self.assertAlmostEqual(plan.duration, .95)
        self.assertEqual(len(PLAYPIANOSHEETS_KEYS), 61)

    def test_empty_chord_takes_interval_but_empty_fast_group_does_not(self):
        self.assert_offsets(self.plan("[]{}a"), [.3])

    def test_unclosed_group_does_not_swallow_remaining_notes(self):
        self.assert_offsets(self.plan("[ab"), [.3, .6])
        self.assert_offsets(self.plan("{ab"), [.3, .6])

    def test_invalid_mode_and_tempo_fail_before_playback(self):
        with self.assertRaisesRegex(ValueError, "Unknown piano mode"):
            build_timeline("a", 120, "unknown")
        for bpm in (0, -1, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                self.plan("a", bpm)
