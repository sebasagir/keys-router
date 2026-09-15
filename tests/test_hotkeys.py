import unittest

from keys_router.hotkeys import HotkeyMatcher, Shortcut, Trigger, parse_shortcut


class HotkeyTests(unittest.TestCase):
    def setUp(self):
        self.matcher = HotkeyMatcher()

    def test_shortcut_names(self):
        self.assertEqual(parse_shortcut(" Ctrl + Shift + 1 "), Shortcut(0x31, frozenset(("ctrl", "shift"))))
        self.assertEqual(parse_shortcut("a").key, ord("A"))
        self.assertEqual(parse_shortcut("0").key, ord("0"))

    def test_bad_or_reserved_shortcuts(self):
        for shortcut in ("", "Escape", "Ctrl+Esc", "Ctrl", "Win+a", "Ctrl+Ctrl+a", "a+b", "F1", "F24", "Space", "A", "Shift+A", "!", "a+"):
            with self.subTest(shortcut=shortcut), self.assertRaises(ValueError):
                parse_shortcut(shortcut)

    def test_trigger_down_repeat_and_up_are_consumed_but_fire_once(self):
        self.matcher.configure({parse_shortcut("a"): Trigger(("melody",))})
        self.assertEqual(self.matcher.handle(0x41, True), (True, ()))
        self.assertEqual(self.matcher.handle(0x41, True), (True, ()))
        suppressed, triggers = self.matcher.handle(0x41, False)
        self.assertTrue(suppressed)
        self.assertEqual([trigger.channel_ids for trigger in triggers], [("melody",)])
        self.assertEqual(self.matcher.handle(0x41, False), (False, ()))

    def test_modifiers_must_be_released_before_start(self):
        self.matcher.configure({parse_shortcut("Ctrl+Shift+1"): Trigger(("a", "b"))})
        self.matcher.handle(0xA3, True)  # Right Ctrl
        self.matcher.handle(0xA0, True)
        self.assertEqual(self.matcher.handle(0x31, True), (True, ()))
        self.assertEqual(self.matcher.handle(0x31, False), (True, ()))
        self.assertEqual(self.matcher.handle(0xA0, False), (False, ()))
        suppressed, triggers = self.matcher.handle(0xA3, False)
        self.assertFalse(suppressed)
        self.assertEqual(triggers[0].channel_ids, ("a", "b"))

    def test_injected_matching_notes_are_not_suppressed_or_retriggered(self):
        self.matcher.configure({parse_shortcut("a"): Trigger(("a",))})
        self.matcher.handle(0x41, True)
        self.assertEqual(self.matcher.handle(0x41, True, injected=True), (False, ()))
        self.assertEqual(self.matcher.handle(0x41, False, injected=True), (False, ()))
        self.assertEqual(len(self.matcher.handle(0x41, False)[1]), 1)

    def test_injected_88keys_ctrl_packets_do_not_pause_or_change_physical_modifiers(self):
        from keys_router.hotkeys import build_bindings
        from keys_router.keyboard import KeyEmitter
        from keys_router.model import Channel
        from keys_router.piano_modes import build_timeline
        from tests.test_keyboard import FakeTransport

        self.matcher.configure(build_bindings([Channel(id="song", shortcut="a")]))
        transport = FakeTransport()
        emitter = KeyEmitter(transport)
        plan = build_timeline("[:a'a]", 120, "88keys")
        emitter.press(plan.events[0].keys)
        emitter.release_all()
        for packet in transport.packets:
            for event in packet:
                self.assertEqual(self.matcher.handle(event.key, event.down, injected=True), (False, ()))
        # The next real key is still plain A, not a Ctrl+A pause command.
        self.matcher.handle(ord("A"), True)
        suppressed, triggers = self.matcher.handle(ord("A"), False)
        self.assertTrue(suppressed)
        self.assertEqual(triggers, (Trigger(("song",)),))

    def test_editing_disarm_and_reconfiguration_cancel_pending(self):
        self.matcher.configure({parse_shortcut("a"): Trigger(("a",))})
        self.assertEqual(self.matcher.handle(0x41, True, active=False), (False, ()))
        self.assertEqual(self.matcher.handle(0x41, False, active=False), (False, ()))
        self.matcher.handle(0x41, True)
        self.matcher.configure({})
        self.assertEqual(self.matcher.handle(0x41, False), (True, ()))
        self.assertEqual(self.matcher.handle(0x41, True), (False, ()))

    def test_extra_modifier_does_not_match(self):
        self.matcher.configure({parse_shortcut("a"): Trigger(("a",))})
        self.matcher.handle(0xA0, True)
        self.assertEqual(self.matcher.handle(0x41, True), (False, ()))

    def test_multiple_taps_while_modifier_held_queue_only_one_start(self):
        self.matcher.configure({parse_shortcut("Ctrl+a"): Trigger(("a",))})
        self.matcher.handle(0xA2, True)
        for _ in range(2):
            self.matcher.handle(0x41, True)
            self.matcher.handle(0x41, False)
        self.assertEqual(len(self.matcher.handle(0xA2, False)[1]), 1)

    def test_escape_stops_immediately_even_with_modifiers(self):
        self.matcher.handle(0xA2, True)
        suppressed, triggers = self.matcher.handle(0x1B, True)
        self.assertTrue(suppressed)
        self.assertTrue(triggers[0].stop_all)
        self.assertEqual(self.matcher.handle(0x1B, True), (True, ()))
        self.assertEqual(self.matcher.handle(0x1B, False), (True, ()))
