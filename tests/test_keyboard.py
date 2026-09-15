import unittest
from unittest.mock import patch

from keys_router.keyboard import KeyEmitter, KeyStroke, KeyTransition
from tests.test_sheet import CHARACTERS


class FakeTransport:
    def __init__(self):
        self.down = set()
        self.packets = []
        self.characters = []
        self.fail_next = False

    def map_characters(self, keys):
        result = []
        for char in keys:
            if isinstance(char, KeyStroke):
                result.append(char)
                continue
            shift = char.isupper() or char in "!@#$%^&*()"
            base = "1234567890"["!@#$%^&*()".index(char)] if char in "!@#$%^&*()" else char.upper()
            result.append(KeyStroke(ord(base), frozenset((0xA0,)) if shift else frozenset()))
        return tuple(result)

    def held_modifiers(self):
        return frozenset(self.down & {0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5, 0x5B, 0x5C})

    def send(self, transitions):
        self.packets.append(transitions.copy())
        for transition in transitions:
            if transition.down:
                self.down.add(transition.key)
                if 0x30 <= transition.key <= 0x5A:
                    base = chr(transition.key)
                    shift = bool(self.down & {0xA0, 0xA1})
                    char = ("!@#$%^&*()"["1234567890".index(base)] if shift else base) if base.isdigit() else (base if shift else base.lower())
                    self.characters.append(char)
            else:
                self.down.discard(transition.key)
            if self.fail_next:
                self.fail_next = False
                raise OSError("partial write")


class KeyboardTests(unittest.TestCase):
    def setUp(self):
        self.transport = FakeTransport()
        self.output = KeyEmitter(self.transport)

    def test_full_character_set_standalone(self):
        for char in CHARACTERS:
            token = self.output.press((char,))
            self.output.release(token)
        self.assertEqual("".join(self.transport.characters), CHARACTERS)
        self.assertEqual(self.transport.down, set())

    def test_full_character_set_inside_one_mixed_chord(self):
        token = self.output.press(tuple(CHARACTERS))
        self.assertEqual("".join(self.transport.characters), CHARACTERS)
        self.assertEqual(len(self.transport.packets), 1)
        self.assertEqual(self.transport.held_modifiers(), frozenset())
        self.output.release(token)
        self.assertEqual(self.transport.down, set())

    def test_chord_keys_down_before_any_distinct_note_release(self):
        token = self.output.press(tuple("3aW!"))
        note_events = [event for event in self.transport.packets[0] if event.key < 0xA0]
        self.assertEqual(note_events, [KeyTransition(ord(key), True) for key in "3AW1"])
        self.output.release(token)

    def test_overlapping_channels_retrigger_and_do_not_release_each_other(self):
        first = self.output.press(tuple("aW"))
        second = self.output.press(tuple("a!"))
        self.output.release(first)
        self.assertEqual(self.transport.down, {ord("A"), ord("1")})
        self.assertEqual("".join(self.transport.characters), "aWa!")
        self.output.release(second)
        self.assertFalse(self.transport.down)

    def test_held_user_modifiers_restored(self):
        self.transport.down.update((0xA1, 0xA3))
        token = self.output.press(tuple("aW1!"))
        self.assertEqual("".join(self.transport.characters), "aW1!")
        self.assertEqual(self.transport.held_modifiers(), {0xA1, 0xA3})
        self.output.release(token)
        self.assertEqual(self.transport.down, {0xA1, 0xA3})

    def test_partial_send_cleans_up_notes_and_modifiers(self):
        self.output.press(("a",))
        self.transport.fail_next = True
        with self.assertRaisesRegex(OSError, "partial write"):
            self.output.press(("W",))
        self.assertFalse(self.transport.down)
        self.output.release_all()

    def test_failed_cleanup_is_retained_for_stop_to_retry(self):
        self.output.press(("a",))
        with patch.object(self.transport, "send", side_effect=OSError("blocked")):
            with self.assertRaisesRegex(OSError, "blocked"):
                self.output.press(("W",))
        self.assertTrue(self.transport.down)
        self.output.release_all()
        self.assertFalse(self.transport.down)
