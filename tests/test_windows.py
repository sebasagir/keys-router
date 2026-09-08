"""Opt-in real input loopback. Opens its own temporary receiving window."""

import ctypes
from collections import defaultdict, deque
import os
import queue
import sys
import time
import unittest

from keys_router.keyboard import KeyEmitter
from keys_router.model import Channel
from keys_router.scheduler import Scheduler
from tests.test_sheet import CHARACTERS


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
