from pathlib import Path
from dataclasses import replace
import queue
import sys
import tempfile
import unittest
from unittest.mock import patch

from keys_router.config import load_channels, save_channels
from keys_router.hotkeys import Trigger, parse_shortcut
from keys_router.model import example_channels
from keys_router.scheduler import Scheduler
from tests.test_scheduler import Clock, Recorder


class FakeHotkeys:
    def configure(self, bindings, *, armed):
        self.bindings = bindings
        self.armed = armed

    def close(self):
        pass


@unittest.skipUnless(sys.platform == "win32", "Tk editor smoke test runs on Windows")
class EditorTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        from keys_router.gui import App

        self.root = tk.Tk()
        self.root.withdraw()
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "channels.json"
        self.clock = Clock()
        self.output = Recorder(self.clock)
        self.messages = queue.SimpleQueue()
        self.scheduler = Scheduler(self.output, lambda *args: self.messages.put(("state", *args)), clock=self.clock, autostart=False)
        self.hook = FakeHotkeys()
        channels = example_channels()
        save_channels(self.path, channels)
        self.app = App(self.root, channels, self.path, self.scheduler, self.hook, self.messages)
        self.root.update()
        self.addCleanup(self.app.close)

    def test_edit_two_tempos_save_reload_add_and_remove(self):
        first, second = [channel.id for channel in self.app.channels]
        self.app.bpm.set("87.5")
        self.assertTrue(self.app.save_selected())
        self.app.tree.selection_set(second)
        self.root.update()
        self.assertEqual(self.app.selected, second)
        self.assertEqual(self.app.bpm.get(), "90")
        self.app.bpm.set("143")
        self.app.sheet.insert("end", "[!Wa]")
        self.root.update()
        self.assertTrue(self.app.save_selected())
        self.assertEqual([channel.bpm for channel in load_channels(self.path)], [87.5, 143])
        self.app.add_channel()
        self.assertEqual(len(self.app.channels), 3)
        self.app.remove_channel()
        self.assertEqual([channel.id for channel in self.app.channels], [first, second])

    def test_disable_stops_only_selected_channel(self):
        self.scheduler.start_many(self.app.channels)
        self.scheduler.run_due()
        self.app.enabled.set(False)
        self.app.save_selected()
        first, second = self.app.channels
        self.assertFalse(self.scheduler.is_running(first.id))
        self.assertTrue(self.scheduler.is_running(second.id))
        self.assertEqual(len(self.output.tokens), 1)
        self.assertNotIn(first.id, [channel_id for trigger in self.hook.bindings.values() for channel_id in trigger.channel_ids])

    def test_switching_channels_saves_unsaved_tempo(self):
        self.app.bpm.set("111")
        self.app.tree.selection_set(self.app.channels[1].id)
        self.root.update()
        self.assertEqual(load_channels(self.path)[0].bpm, 111)

    def test_invalid_tempo_keeps_editor_and_original_config(self):
        first, second = self.app.channels
        self.app.bpm.set("0")
        with patch("keys_router.gui.messagebox.showerror") as error:
            self.app.tree.selection_set(second.id)
            self.root.update()
            self.assertTrue(error.called)
        self.assertEqual(self.app.selected, first.id)
        self.assertEqual(load_channels(self.path)[0].bpm, 120)
        self.app.bpm.set("120")

    def test_remove_all_persists_empty_and_add_recovers_editor(self):
        self.app.remove_channel()
        self.app.remove_channel()
        self.assertEqual(load_channels(self.path), [])
        self.assertIsNone(self.app.selected)
        self.app.add_channel()
        self.assertIsNotNone(self.app.selected)
        self.assertEqual(str(self.app.sheet["state"]), "normal")

    def test_gui_controls_preserve_both_flags_and_other_channel(self):
        self.scheduler.start_many(self.app.channels)
        self.scheduler.run_due()
        self.app.muted.set(True)
        self.app._set_muted()
        self.app.paused.set(True)
        self.app._set_paused()
        first, second = self.app.channels
        snapshot = self.scheduler.snapshot(first.id)
        self.assertTrue(snapshot.muted and snapshot.paused)
        self.assertFalse(self.scheduler.snapshot(second.id).muted)
        self.assertFalse(self.scheduler.snapshot(second.id).paused)
        self.assertFalse(self.app._dirty)

    def test_queue_routes_controls_to_the_matching_channel(self):
        self.scheduler.start_many(self.app.channels)
        self.scheduler.run_due()
        first, second = self.app.channels
        self.messages.put(("trigger", Trigger((second.id,), action="pause"), self.clock()))
        self.messages.put(("trigger", Trigger((second.id,), action="mute"), self.clock()))
        self.root.after(40, self.root.quit)
        self.root.mainloop()
        self.assertFalse(self.scheduler.snapshot(first.id).paused)
        self.assertEqual(self.scheduler.snapshot(second.id).state, "Paused + muted")

    def test_editable_control_bindings_are_saved_and_collisions_rejected(self):
        self.app.mute_shortcut.set("Alt+m")
        self.app.pause_shortcut.set("Ctrl+n")
        self.assertTrue(self.app.save_selected())
        self.assertEqual(load_channels(self.path)[0].mute_shortcut, "Alt+m")
        self.assertEqual(self.hook.bindings[parse_shortcut("Ctrl+n")].action, "pause")
        before = self.path.read_bytes()
        self.app.pause_shortcut.set("2")
        with patch("keys_router.gui.messagebox.showerror") as error:
            self.assertFalse(self.app.save_selected())
            self.assertIn("conflicts", error.call_args.args[1])
        self.assertEqual(self.path.read_bytes(), before)
        self.app.pause_shortcut.set("Ctrl+n")

    def test_old_function_keys_can_be_repaired_one_channel_at_a_time(self):
        self.app.channels = [replace(channel, shortcut=f"F{6 + index}") for index, channel in enumerate(self.app.channels)]
        save_channels(self.path, self.app.channels)
        first, second = self.app.channels
        self.app._select(first.id)
        self.assertFalse(self.app._configure_hotkeys())
        self.assertFalse(self.hook.armed)
        self.app.shortcut.set("k")
        self.assertTrue(self.app.save_selected())
        self.assertIn("disarmed", self.app.status.get())
        self.app.tree.selection_set(second.id)
        self.root.update()
        self.app.shortcut.set("j")
        self.assertTrue(self.app.save_selected())
        self.app.armed.set(True)
        self.app._toggle_armed()
        self.assertTrue(self.hook.armed)
        self.assertEqual([channel.shortcut for channel in load_channels(self.path)], ["k", "j"])

    def test_new_channels_choose_unused_digit_then_lowercase_keys(self):
        self.app.add_channel()
        self.assertEqual(self.app.channels[-1].shortcut, "3")
