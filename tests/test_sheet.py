import string
import unittest

from keys_router.sheet import parse_sheet
from keys_router.timing import TimingPolicy


CHARACTERS = string.digits + "!@#$%^&*()" + string.ascii_lowercase + string.ascii_uppercase


class SheetTests(unittest.TestCase):
    def test_full_character_set_standalone_and_chord(self):
        self.assertEqual([event.keys for event in parse_sheet(CHARACTERS)], [(key,) for key in CHARACTERS])
        self.assertEqual(parse_sheet(f"[{CHARACTERS}]")[0].keys, tuple(CHARACTERS))

    def test_mixed_chords_and_boundaries(self):
        parsed = parse_sheet("\n[6p]s[6p]0e t\n\nu [3a]0Wusa[6p] ")
        self.assertEqual(["".join(event.keys) for event in parsed], ["6p", "s", "6p", "0", "e", "t", "u", "3a", "0", "W", "u", "s", "a", "6p"])
        self.assertEqual([index for index, event in enumerate(parsed) if event.separated], [5, 6, 7])

    def test_no_sheet_validation(self):
        self.assertEqual([event.keys for event in parse_sheet("] [] a [b ! ?")], [("a",), ("b", "!", "?")])
        self.assertEqual(parse_sheet(" \n [] ]"), ())
        self.assertEqual(parse_sheet("♥")[0].keys, ("♥",))

    def test_tempos_are_independent(self):
        events = parse_sheet("[3a]0 Wusa [6p]")
        policy = TimingPolicy()
        self.assertEqual([event.offset for event in policy.schedule(events, 120)], [0, .25, .75, 1, 1.25, 1.5, 2])
        self.assertEqual([event.offset for event in policy.schedule(events, 60)], [0, .5, 1.5, 2, 2.5, 3, 4])

    def test_whitespace_run_is_one_interval(self):
        plan = TimingPolicy().schedule(parse_sheet("  a \n\t  b c   "), 60)
        self.assertEqual([event.offset for event in plan], [0, 1, 2])

    def test_timing_policy_can_change_without_parser_changes(self):
        plan = TimingPolicy(adjacent_beats=.25, separated_beats=2).schedule(parse_sheet("ab c"), 60)
        self.assertEqual([event.offset for event in plan], [0, .25, 2.25])

    def test_tempo_settings_reject_nonpositive_and_nonfinite(self):
        for bpm in (0, -5, float("inf"), float("nan")):
            with self.subTest(bpm=bpm), self.assertRaises(ValueError):
                TimingPolicy().schedule((), bpm)
