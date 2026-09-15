"""Opt-in real input loopback. Opens its own temporary receiving window."""

import ctypes
from collections import defaultdict, deque
import os
import queue
import sys
import time
import unittest

from keys_router.keyboard import KeyEmitter, KeyStroke
from keys_router.model import Channel
from keys_router.scheduler import Scheduler
from tests.test_sheet import CHARACTERS


@unittest.skipUnless(sys.platform == "win32", "Windows routing")
class WindowRoutingTests(unittest.TestCase):
    def test_explicit_ctrl_notes_bypass_character_translation_but_not_focus_protection(self):
        from keys_router.piano_modes import CTRL_88_KEYS
        from keys_router.windows import WindowsTransport

        class API:
            caps = False
            thread = 7
            process = 42

            def foreground(self):
                return self.thread, self.process

            def GetKeyboardLayout(self, thread):
                return 0x4090409

            def GetKeyState(self, key):
                return int(self.caps)

            def VkKeyScanExW(self, char, layout):
                # Explicit strokes must not reach the character-layout API.
                if char != "a":
                    raise AssertionError(f"Unexpected character mapping: {char!r}")
                return ord("A")

        api = API()
        output = WindowsTransport(api, blocked_process_id=99)
        strokes = tuple(CTRL_88_KEYS.values())
        for caps in (False, True):
            api.caps = caps
            self.assertEqual(output.map_characters(strokes), strokes)
            expected = KeyStroke(ord("A"), frozenset({0xA0}) if caps else frozenset())
            self.assertEqual(output.map_characters(("a", strokes[0])), (expected, strokes[0]))
        api.process = 99
        self.assertEqual(output.map_characters(strokes), ())
        api.process = 42
        api.thread = 0
        with self.assertRaisesRegex(RuntimeError, "Focus the target app"):
            output.map_characters(strokes)

    def test_native_hook_routes_number_row_profiles_only_outside_editor(self):
        from keys_router.hotkeys import build_bindings, profile_bindings
        from keys_router.windows import KBDLLHOOKSTRUCT, WindowsHotkeys

        class API:
            HookProc = staticmethod(lambda callback: callback)
            editing = True

            def foreground(self):
                return 7, os.getpid() if self.editing else -1

            def CallNextHookEx(self, *args):
                return 0

        triggers, errors = [], []
        api = API()
        hook = WindowsHotkeys(api, lambda trigger, timestamp: triggers.append(trigger), errors.append)
        hook.configure(build_bindings([Channel(shortcut="4")], profile_count=4), armed=True)
        def event(vk, down, flags=0):
            native = KBDLLHOOKSTRUCT(vk, 0, flags, 0, 0)
            return hook._handle(0, 0x100 if down else 0x101, ctypes.addressof(native))

        for vk in (0x30, 0x31, 0x32, 0x33, 0x34):
            self.assertEqual(event(vk, True), 0)
            self.assertEqual(event(vk, False), 0)
        api.editing = False
        for index in range(4):
            self.assertEqual(event(0x30 + index, True), 1)
            self.assertEqual(event(0x30 + index, True), 1)
            self.assertEqual(event(0x30 + index, False), 1)
        self.assertEqual([trigger.profile_index for trigger in triggers], [0, 1, 2, 3])
        self.assertEqual(event(0x31, True, flags=0x10), 0)
        self.assertEqual(event(0x61, True), 0)  # Numpad 1.
        self.assertEqual(event(0x61, False), 0)
        self.assertEqual(len(triggers), 4)
        hook.configure(profile_bindings(), armed=False)
        self.assertEqual(event(0x31, True), 0)
        self.assertEqual(event(0x31, False), 0)
        self.assertEqual(len(triggers), 4)
        self.assertFalse(errors)

    def test_editor_focus_suppresses_output_without_stopping_channel_time(self):
        from keys_router.windows import WindowsTransport
        from tests.test_scheduler import Clock

        class API:
            def GetKeyboardLayout(self, thread):
                return 0x4090409

            def foreground(self):
                return 7, 42

            def GetAsyncKeyState(self, key):
                return 0

        clock = Clock()
        output = KeyEmitter(WindowsTransport(API(), blocked_process_id=42))
        scheduler = Scheduler(output, clock=clock, autostart=False)
        self.addCleanup(scheduler.close)
        scheduler.start_many([Channel(id="one", sheet="a b c", bpm=120)])
        scheduler.run_due()
        self.assertEqual(scheduler.snapshot("one").next_event, 1)
        clock.value = 100.5
        scheduler.run_due()
        self.assertEqual(scheduler.snapshot("one").next_event, 2)
        self.assertEqual(scheduler.snapshot("one").state, "Playing")


@unittest.skipUnless(sys.platform == "win32" and os.environ.get("KEYS_ROUTER_NATIVE_TESTS") == "1", "Set KEYS_ROUTER_NATIVE_TESTS=1 for real Windows input loopback")
class NativeInputTests(unittest.TestCase):
    def test_real_key_events_full_charset_and_concurrent_tempos(self):
        import tkinter as tk
        from keys_router.windows import INPUT, INPUT_TAG, KBDLLHOOKSTRUCT, WindowsAPI, WindowsHotkeys, WindowsTransport

        api = WindowsAPI()
        self.assertEqual(ctypes.sizeof(INPUT), 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28)
        received = []
        sources = defaultdict(deque)
        test_tag = INPUT_TAG ^ os.getpid()
        states = queue.SimpleQueue()
        triggered = []
        root = tk.Tk()
        root.title("keys-router · temporary input loopback")
        root.geometry("680x220")
        tk.Label(root, text="keys-router input test — this window closes automatically").pack(pady=12)
        target = tk.Text(root, height=6)
        target.pack(fill="both", expand=True)
        def record(event):
            # Tk dispatches after the native message, so GetMessageExtraInfo is
            # no longer available here. Correlate key-downs with the input hook
            # to exclude unrelated physical typing from the loopback assertion.
            pending = sources[event.keycode]
            own_input = pending.popleft() if pending else False
            if event.char and own_input:
                received.append((time.monotonic(), event.char))

        target.bind("<KeyPress>", record)

        class TestTransport(WindowsTransport):
            def map_characters(self, keys):
                if api.foreground()[1] != os.getpid():
                    raise RuntimeError("Test window lost focus; no further input emitted.")
                return super().map_characters(keys)

        class RecordingHook(WindowsHotkeys):
            def _handle(self, code, message, address):
                if code >= 0 and message in (0x100, 0x104) and api.foreground()[1] == os.getpid():
                    event = ctypes.cast(address, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                    sources[event.vkCode].append(event.dwExtraInfo == test_tag)
                return super()._handle(code, message, address)

        output = KeyEmitter(TestTransport(api, input_tag=test_tag))
        scheduler = Scheduler(output, lambda *args: states.put(args))
        hook = RecordingHook(api, lambda *args: triggered.append(args), lambda error: states.put(("hook", f"Error: {error}")))
        errors = []
        finished = set()
        deadline = time.monotonic() + 40

        def poll():
            while not states.empty():
                channel_id, state = states.get()
                if state.startswith("Error:"):
                    errors.append(state)
                if state == "Finished":
                    finished.add(channel_id)
            if errors or len(finished) == 3 or time.monotonic() >= deadline:
                root.after(100, root.quit)
            else:
                root.after(10, poll)

        def start():
            if api.foreground()[1] != os.getpid():
                if time.monotonic() >= deadline - 10:
                    errors.append("Could not focus the temporary test receiver.")
                    root.quit()
                else:
                    root.after(100, start)
                return
            scheduler.start_many([
                Channel(id="charset", sheet=" ".join(CHARACTERS) + f" [{CHARACTERS}]", bpm=900),
                Channel(id="fast", sheet="- - -", bpm=240),
                Channel(id="slow", sheet="= = =", bpm=120),
            ])
            poll()

        try:
            hook.start()
            root.update()
            root.lift()
            target.focus_force()
            root.after(250, start)
            root.mainloop()
        finally:
            scheduler.close()
            hook.close()
            root.destroy()
        self.assertFalse(errors, errors)
        self.assertEqual(finished, {"charset", "fast", "slow"})
        characters = "".join(char for _, char in received)
        # Auxiliary channels finish before the first 20 charset notes. The final
        # chord therefore must arrive as the full, contiguous playable charset.
        self.assertTrue(characters.endswith(CHARACTERS), repr(characters))
        solo = characters[:-len(CHARACTERS)].replace("-", "").replace("=", "")
        self.assertEqual(solo, CHARACTERS)
        for auxiliary, interval in (("-", .25), ("=", .5)):
            timestamps = [timestamp for timestamp, char in received if char == auxiliary]
            self.assertEqual(len(timestamps), 3)
            for first, second in zip(timestamps, timestamps[1:]):
                self.assertAlmostEqual(second - first, interval, delta=.06)
        self.assertFalse(triggered)
        self.assertFalse(output._owners)
