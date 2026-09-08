from pathlib import Path
import queue
import sys
import tempfile
import unittest
from unittest.mock import patch

from keys_router.config import load_channels, save_channels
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
        self.assertNotIn(first.id, [channel_id for ids in self.hook.bindings.values() for channel_id in ids])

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
