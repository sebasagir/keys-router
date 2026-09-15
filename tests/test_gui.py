from pathlib import Path
from dataclasses import replace
import queue
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from keys_router.config import load_config, load_profile, save_config, save_profile
from keys_router.hotkeys import Shortcut, parse_shortcut
from keys_router.model import Channel, Profile, default_profiles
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
        self.scheduler = Scheduler(self.output, clock=self.clock, autostart=False)
        self.hook = FakeHotkeys()
        profiles = default_profiles()
        save_config(self.path, profiles)
        self.app = App(self.root, profiles, self.path, self.scheduler, self.hook, self.messages)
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
        self.assertEqual([channel.bpm for channel in load_config(self.path).active.channels], [87.5, 143])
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
        self.assertEqual(load_config(self.path).active.channels[0].bpm, 111)

    def test_invalid_tempo_keeps_editor_and_original_config(self):
        first, second = self.app.channels
        self.app.bpm.set("0")
        with patch("keys_router.gui.messagebox.showerror") as error:
            self.app.tree.selection_set(second.id)
            self.root.update()
            self.assertTrue(error.called)
        self.assertEqual(self.app.selected, first.id)
        self.assertEqual(load_config(self.path).active.channels[0].bpm, 120)
        self.app.bpm.set("120")

    def test_remove_all_persists_empty_and_add_recovers_editor(self):
        self.app.remove_channel()
        self.app.remove_channel()
        self.assertEqual(load_config(self.path).active.channels, [])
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
        self.messages.put(("trigger", self.hook.bindings[parse_shortcut("Ctrl+5")], self.clock()))
        self.messages.put(("trigger", self.hook.bindings[parse_shortcut("Shift+5")], self.clock()))
        self.root.after(40, self.root.quit)
        self.root.mainloop()
        self.assertFalse(self.scheduler.snapshot(first.id).paused)
        self.assertEqual(self.scheduler.snapshot(second.id).state, "Paused + muted")

    def test_editable_control_bindings_are_saved_and_collisions_rejected(self):
        self.app.mute_shortcut.set("Alt+m")
        self.app.pause_shortcut.set("Ctrl+n")
        self.assertTrue(self.app.save_selected())
        self.assertEqual(load_config(self.path).active.channels[0].mute_shortcut, "Alt+m")
        self.assertEqual(self.hook.bindings[parse_shortcut("Ctrl+n")].action, "pause")
        before = self.path.read_bytes()
        self.app.pause_shortcut.set("5")
        with patch("keys_router.gui.messagebox.showerror") as error:
            self.assertFalse(self.app.save_selected())
            self.assertIn("conflicts", error.call_args.args[1])
        self.assertEqual(self.path.read_bytes(), before)
        self.app.pause_shortcut.set("Ctrl+n")

    def test_old_function_keys_can_be_repaired_one_channel_at_a_time(self):
        self.app.channels = [replace(channel, shortcut=f"F{6 + index}") for index, channel in enumerate(self.app.channels)]
        save_config(self.path, self.app.profile_array)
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
        self.assertEqual([channel.shortcut for channel in load_config(self.path).active.channels], ["k", "j"])

    def test_new_channels_choose_unused_digit_then_lowercase_keys(self):
        self.app.add_channel()
        self.assertEqual(self.app.channels[-1].shortcut, "6")

    def pump_messages(self):
        self.root.after(40, self.root.quit)
        self.root.mainloop()

    def import_into(self, index, profile):
        path = self.path.parent / "import.json"
        save_profile(path, profile)
        self.app.slot_picker.current(index)
        with patch("keys_router.gui.filedialog.askopenfilename", return_value=str(path)):
            self.app.import_profile()

    def test_four_buttons_switch_slots_and_save_pending_edits(self):
        self.assertEqual(len(self.app.profile_buttons), 4)
        self.app.bpm.set("111.5")
        self.app.sheet.insert("end", " [!Wa]")
        self.root.update()
        self.app.profile_buttons[1].invoke()
        self.root.update()
        self.assertEqual(self.app.profile_array.active_index, 1)
        self.assertIn("✓", self.app.profile_buttons[1]["text"])
        self.assertEqual(self.app.channels, [])
        self.assertIsNone(self.app.selected)
        self.assertEqual(self.app.sheet.get("1.0", "end-1c"), "")
        self.assertEqual(str(self.app.sheet["state"]), "disabled")
        self.app.add_channel()
        self.app.bpm.set("73")
        self.assertTrue(self.app.switch_profile(0))
        self.assertEqual(self.app.bpm.get(), "111.5")
        self.assertTrue(self.app.sheet.get("1.0", "end-1c").endswith("[!Wa]"))
        saved = load_config(self.path)
        self.assertEqual(saved.active_index, 0)
        self.assertEqual(saved.profiles[1].channels[0].bpm, 73)

    def test_switch_stops_all_playback_and_discards_outgoing_states_and_triggers(self):
        # Reusing an exported profile's IDs in another slot must still be safe.
        self.import_into(1, self.app.profile_array.active)
        first, second = self.app.channels
        self.scheduler.start_many(self.app.channels)
        self.scheduler.run_due()
        self.scheduler.set_paused(second.id, True)
        self.assertTrue(self.output.tokens)
        old_play = self.hook.bindings[parse_shortcut("4")]
        self.messages.put(("trigger", self.hook.bindings[Shortcut(0x31)], time.monotonic()))
        self.messages.put(("trigger", old_play, time.monotonic()))
        self.pump_messages()
        self.assertEqual(self.app.profile_array.active_index, 1)
        self.assertFalse(self.output.tokens)
        self.assertFalse(self.scheduler.is_running(first.id))
        self.assertFalse(self.scheduler.is_running(second.id))
        self.assertEqual(self.app.playback.get(), "Ready")
        self.clock.value += 100
        self.scheduler.run_due()
        self.assertEqual(len(self.output.events), 2)

    def test_number_row_queue_selects_each_slot_including_while_editor_is_empty(self):
        for index in (1, 2, 3, 0):
            self.messages.put(("trigger", self.hook.bindings[Shortcut(0x30 + index)], time.monotonic()))
            self.pump_messages()
            self.assertEqual(self.app.profile_array.active_index, index)
            self.assertEqual(load_config(self.path).active_index, index)
            self.assertIn("✓", self.app.profile_buttons[index]["text"])

    def test_invalid_edits_or_failed_save_prevent_switch_without_losing_editor(self):
        before = self.path.read_bytes()
        self.app.bpm.set("0")
        with patch("keys_router.gui.messagebox.showerror"):
            self.assertFalse(self.app.switch_profile(1))
        self.assertEqual(self.app.profile_array.active_index, 0)
        self.assertEqual(self.app.bpm.get(), "0")
        self.assertEqual(self.path.read_bytes(), before)
        self.app.bpm.set("120")
        self.app.save_selected()
        before = self.path.read_bytes()
        with patch("keys_router.gui.save_config", side_effect=PermissionError("locked")), patch("keys_router.gui.messagebox.showerror"):
            self.assertFalse(self.app.switch_profile(1))
        self.assertEqual(self.app.profile_array.active_index, 0)
        self.assertEqual(self.path.read_bytes(), before)

    def test_inactive_import_preserves_active_edits_playback_and_every_other_slot(self):
        original = self.app.profile_array
        self.scheduler.start_many(self.app.channels)
        self.scheduler.run_due()
        self.app.name.set("Unsaved name")
        profile = Profile("Imported", [Channel(shortcut="k", bpm=89.5, sheet="[!Wa]", mute_shortcut="Alt+m", enabled=False)])
        self.import_into(2, profile)
        self.assertEqual(self.app.profile_array.active_index, 0)
        self.assertEqual(self.app.name.get(), "Unsaved name")
        self.assertTrue(self.app._dirty)
        self.assertEqual(len(self.output.tokens), 2)
        self.assertEqual(self.app.profile_array.profiles[2], profile)
        saved = load_config(self.path)
        for index in (0, 1, 3):
            self.assertEqual(saved.profiles[index], original.profiles[index])

    def test_import_over_active_profile_stops_queued_and_muted_playback_and_refreshes_editor(self):
        first, second = self.app.channels
        self.scheduler.start_many([first], at=self.clock() + 3)
        self.scheduler.start_many([second])
        self.scheduler.set_muted(second.id, True)
        before = self.output.events.copy()  # Mute settles notes already due before its boundary.
        incoming = Profile("Incoming", [Channel(id=first.id, shortcut="z", bpm=72, sheet="Z [!Wa]", pause_shortcut="Alt+p")])
        self.import_into(0, incoming)
        self.pump_messages()
        self.assertEqual(self.app.profile_array.active, incoming)
        self.assertEqual(self.app.shortcut.get(), "z")
        self.assertEqual(self.app.bpm.get(), "72")
        self.assertEqual(self.app.playback.get(), "Ready")
        self.assertFalse(self.scheduler.is_running(first.id))
        self.assertFalse(self.scheduler.is_running(second.id))
        self.assertIn(parse_shortcut("z"), self.hook.bindings)
        self.assertNotIn(parse_shortcut("4"), self.hook.bindings)
        self.clock.value += 5
        self.scheduler.run_due()
        self.assertFalse(self.output.tokens)
        self.assertEqual(self.output.events, before)

    def test_export_saves_active_profile_with_pending_edits_only_and_protects_config_path(self):
        self.app.switch_profile(1)
        self.app.add_channel()
        self.app.name.set("Exported edit")
        self.app.bpm.set("93.5")
        target = self.path.parent / "export.json"
        with patch("keys_router.gui.filedialog.asksaveasfilename", return_value=str(target)):
            self.app.export_profile()
        self.assertEqual(load_profile(target), self.app.profile_array.active)
        self.assertEqual(load_profile(target).channels[0].bpm, 93.5)
        before = self.path.read_bytes()
        with patch("keys_router.gui.filedialog.asksaveasfilename", return_value=str(self.path)), patch("keys_router.gui.messagebox.showerror") as error:
            self.app.export_profile()
            self.assertIn("separate file", error.call_args.args[1])
        self.assertEqual(self.path.read_bytes(), before)

    def test_bad_import_and_canceled_dialogs_preserve_all_slots(self):
        before = self.path.read_bytes()
        target = self.path.parent / "bad.json"
        for contents in ("{bad", self.path.read_text(encoding="utf-8")):
            target.write_text(contents, encoding="utf-8")
            with patch("keys_router.gui.filedialog.askopenfilename", return_value=str(target)), patch("keys_router.gui.messagebox.showerror") as error:
                self.app.import_profile()
                self.assertTrue(error.called)
            self.assertEqual(self.path.read_bytes(), before)
        with patch("keys_router.gui.filedialog.askopenfilename", return_value=""), patch("keys_router.gui.filedialog.asksaveasfilename", return_value=""):
            self.app.import_profile()
            self.app.export_profile()
        self.assertEqual(self.path.read_bytes(), before)

    def test_colliding_import_and_failed_import_write_do_not_replace_slot(self):
        original = self.app.profile_array
        with patch("keys_router.gui.messagebox.showerror"):
            self.import_into(1, Profile("Collision", [Channel(shortcut="4"), Channel(shortcut="4")]))
        self.assertEqual(self.app.profile_array, original)
        with patch("keys_router.gui.save_config", side_effect=PermissionError("locked")), patch("keys_router.gui.messagebox.showerror"):
            self.import_into(0, Profile("New"))
        self.assertEqual(self.app.profile_array, original)
        self.assertEqual(load_config(self.path), original)

    def test_bulk_tempo_changes_only_active_slot_including_disabled_channels_and_pending_edits(self):
        self.import_into(1, self.app.profile_array.active)
        other = self.app.profile_array.profiles[1]
        self.scheduler.start_many(self.app.channels)
        self.scheduler.run_due()
        self.app.name.set("Pending name")
        self.app.enabled.set(False)
        self.app.bulk_bpm.set("101.25")
        with patch("keys_router.gui.save_config", wraps=save_config) as save:
            self.app.apply_all_tempos()
            self.assertEqual(save.call_count, 1)
        self.assertEqual([channel.bpm for channel in self.app.channels], [101.25, 101.25])
        self.assertFalse(self.app.channels[0].enabled)
        self.assertEqual(self.app.channels[0].name, "Pending name")
        self.assertEqual(self.app.bpm.get(), "101.25")
        self.assertFalse(self.output.tokens)
        self.assertEqual(load_config(self.path).profiles[1], other)
        self.app.bpm.set("88")
        self.app.save_selected()
        self.assertEqual([channel.bpm for channel in load_config(self.path).active.channels], [88, 101.25])

    def test_invalid_or_failed_bulk_change_preserves_channels_and_pending_edits(self):
        before = self.path.read_bytes()
        self.app.name.set("Pending name")
        for tempo in ("", "0", "-1", "nan", "inf", "text"):
            self.app.bulk_bpm.set(tempo)
            with patch("keys_router.gui.messagebox.showerror"):
                self.app.apply_all_tempos()
            self.assertEqual(self.path.read_bytes(), before)
            self.assertEqual(self.app.name.get(), "Pending name")
        self.app.bulk_bpm.set("85")
        with patch("keys_router.gui.save_config", side_effect=PermissionError("locked")), patch("keys_router.gui.messagebox.showerror"):
            self.app.apply_all_tempos()
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual([channel.bpm for channel in self.app.channels], [120, 90])
        self.assertTrue(self.app._dirty)

    def test_channel_tempo_buttons_save_pending_bpm_and_stop_only_that_channel(self):
        first, second = self.app.channels
        self.scheduler.start_many(self.app.channels)
        self.scheduler.run_due()
        self.app.name.set("Pending name")
        self.app.bpm.set("111.5")
        with patch("keys_router.gui.save_config", wraps=save_config) as save:
            self.app.channel_tempo_buttons[0].invoke()
            self.assertEqual(save.call_count, 1)
        self.assertEqual([channel.bpm for channel in load_config(self.path).active.channels], [55.75, 90])
        self.assertEqual(self.app.bpm.get(), "55.75")
        self.assertEqual(self.app.channels[0].name, "Pending name")
        self.assertFalse(self.scheduler.is_running(first.id))
        self.assertTrue(self.scheduler.is_running(second.id))
        self.assertEqual(len(self.output.tokens), 1)
        self.assertFalse(self.app._dirty)
        self.app.channel_tempo_buttons[1].invoke()
        self.assertEqual([channel.bpm for channel in load_config(self.path).active.channels], [111.5, 90])
        self.assertEqual(self.app.selected, first.id)

    def test_global_tempo_buttons_scale_each_bpm_in_active_profile_not_bulk_input(self):
        self.import_into(1, self.app.profile_array.active)
        other = self.app.profile_array.profiles[1]
        self.scheduler.start_many(self.app.channels)
        self.scheduler.run_due()
        self.app.bpm.set("111.5")
        self.app.enabled.set(False)
        self.app.sheet.insert("end", " [!Wa]")
        self.root.update()
        self.app.bulk_bpm.set("999")
        with patch("keys_router.gui.save_config", wraps=save_config) as save:
            self.app.bulk_tempo_buttons[0].invoke()
            self.assertEqual(save.call_count, 1)
        self.assertEqual([channel.bpm for channel in self.app.channels], [55.75, 45])
        self.assertEqual(self.app.bpm.get(), "55.75")
        self.assertFalse(self.app.channels[0].enabled)
        self.assertTrue(self.app.channels[0].sheet.endswith("[!Wa]"))
        self.assertEqual(self.app.bulk_bpm.get(), "")
        self.assertFalse(self.output.tokens)
        self.assertTrue(all(not self.scheduler.is_running(channel.id) for channel in self.app.channels))
        self.app.bulk_tempo_buttons[1].invoke()
        saved = load_config(self.path)
        self.assertEqual([channel.bpm for channel in saved.active.channels], [111.5, 90])
        self.assertEqual(saved.profiles[1], other)

    def test_tempo_multipliers_reject_invalid_pending_bpm_without_changes(self):
        before = self.path.read_bytes()
        self.app.name.set("Pending name")
        for tempo in ("", "0", "-1", "nan", "inf", "text"):
            for button in (self.app.channel_tempo_buttons[0], self.app.bulk_tempo_buttons[0]):
                with self.subTest(tempo=tempo, button=button):
                    self.app.bpm.set(tempo)
                    with patch("keys_router.gui.messagebox.showerror") as error:
                        button.invoke()
                        self.assertTrue(error.called)
                    self.assertEqual(self.path.read_bytes(), before)
                    self.assertEqual(self.app.bpm.get(), tempo)
                    self.assertEqual(self.app.name.get(), "Pending name")
        self.app.bpm.set("120")

    def test_tempo_multipliers_reject_overflow_and_underflow_before_saving(self):
        for tempo, factor in ((1e308, 2), (5e-324, 0.5)):
            with self.subTest(tempo=tempo):
                self.app.channels = [replace(channel, bpm=tempo) for channel in self.app.channels]
                save_config(self.path, self.app.profile_array)
                self.app._select(self.app.channels[0].id)
                before = self.path.read_bytes()
                with patch("keys_router.gui.messagebox.showerror") as error:
                    self.app.scale_selected_tempo(factor)
                    self.app.apply_all_tempos(factor=factor)
                    self.assertEqual(error.call_count, 2)
                self.assertEqual(self.path.read_bytes(), before)
                self.assertEqual([channel.bpm for channel in self.app.channels], [tempo, tempo])

    def test_failed_tempo_multiplier_write_preserves_edits_and_playback(self):
        self.scheduler.start_many(self.app.channels)
        self.scheduler.run_due()
        self.app.name.set("Pending name")
        self.app.bpm.set("111.5")
        before = self.path.read_bytes()
        for button in (self.app.channel_tempo_buttons[1], self.app.bulk_tempo_buttons[1]):
            with patch("keys_router.gui.save_config", side_effect=PermissionError("locked")), patch("keys_router.gui.messagebox.showerror"):
                button.invoke()
            self.assertEqual(self.path.read_bytes(), before)
            self.assertEqual([channel.bpm for channel in self.app.channels], [120, 90])
            self.assertEqual(self.app.name.get(), "Pending name")
            self.assertEqual(self.app.bpm.get(), "111.5")
            self.assertTrue(self.app._dirty)
            self.assertEqual(len(self.output.tokens), 2)
            self.assertTrue(all(self.scheduler.is_running(channel.id) for channel in self.app.channels))

    def test_tempo_multiplier_buttons_disable_in_empty_profile_and_reenable(self):
        self.app.switch_profile(1)
        buttons = self.app.channel_tempo_buttons + self.app.bulk_tempo_buttons
        before = self.path.read_bytes()
        for button in buttons:
            self.assertIn("disabled", button.state())
            button.invoke()
        self.assertEqual(self.path.read_bytes(), before)
        self.app.add_channel()
        for button in buttons:
            self.assertNotIn("disabled", button.state())
        self.app.bulk_tempo_buttons[0].invoke()
        self.assertEqual(self.app.bulk_bpm.get(), "60")

    def choose_mode(self, label):
        self.app.piano_mode.set(label)
        self.app.mode_picker.event_generate("<<ComboboxSelected>>")
        self.root.update()

    def test_piano_mode_switch_saves_once_preserves_selection_and_stops_playback(self):
        second = self.app.channels[1]
        self.app.tree.selection_set(second.id)
        self.root.update()
        self.scheduler.start_many(self.app.channels)
        self.scheduler.run_due()
        self.app.bpm.set("133.5")
        old_trigger = self.hook.bindings[parse_shortcut("4")]
        with patch("keys_router.gui.save_config", wraps=save_config) as save:
            self.choose_mode("PlayPianoSheets")
            self.assertEqual(save.call_count, 1)
        saved = load_config(self.path)
        self.assertEqual(saved.active.piano_mode, "playpianosheets")
        self.assertEqual([channel.bpm for channel in saved.active.channels], [120, 133.5])
        self.assertTrue(all(profile.piano_mode == "current" for profile in saved.profiles[1:]))
        self.assertEqual(self.app.selected, second.id)
        self.assertFalse(self.output.tokens)
        self.assertIn("⅙-beat", self.app.sheet_hint.get())
        self.messages.put(("trigger", old_trigger, time.monotonic()))
        self.pump_messages()
        self.assertFalse(self.scheduler.is_running(self.app.channels[0].id))
        self.app.switch_profile(1)
        self.assertEqual(self.app.piano_mode.get(), "Current")
        self.app.switch_profile(0)
        self.assertEqual(self.app.piano_mode.get(), "PlayPianoSheets")

    def test_failed_mode_change_preserves_editor_and_running_channels(self):
        self.scheduler.start_many(self.app.channels)
        self.scheduler.run_due()
        self.app.name.set("Unsaved name")
        before = self.path.read_bytes()
        with patch("keys_router.gui.save_config", side_effect=PermissionError("locked")), patch("keys_router.gui.messagebox.showerror"):
            self.choose_mode("88Keys")
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.app.name.get(), "Unsaved name")
        self.assertEqual(self.app.piano_mode.get(), "Current")
        self.assertTrue(self.app._dirty)
        self.assertEqual(len(self.output.tokens), 2)
        self.app.bpm.set("0")
        with patch("keys_router.gui.messagebox.showerror"):
            self.choose_mode("88Keys")
        self.assertEqual(self.app.piano_mode.get(), "Current")
        self.assertEqual(self.path.read_bytes(), before)
        self.app.bpm.set("120")

    def test_play_and_hotkeys_use_active_piano_mode(self):
        for mode, label in (("playpianosheets", "PlayPianoSheets"), ("88keys", "88Keys")):
            with self.subTest(mode=mode):
                self.choose_mode(label)
                with patch.object(self.scheduler, "start_many") as start:
                    self.app.play_selected()
                    self.assertEqual(start.call_args.kwargs["piano_mode"], mode)
                with patch.object(self.scheduler, "toggle_many") as toggle:
                    self.messages.put(("trigger", self.hook.bindings[parse_shortcut("4")], time.monotonic()))
                    self.pump_messages()
                    self.assertEqual(toggle.call_args.kwargs["piano_mode"], mode)

    def test_88keys_switch_saves_pending_edits_releases_holds_and_discards_queued_triggers(self):
        second = self.app.channels[1]
        self.app.tree.selection_set(second.id)
        self.root.update()
        self.scheduler.start_many(self.app.channels)
        self.scheduler.run_due()
        self.app.bpm.set("133.5")
        old_trigger = self.hook.bindings[parse_shortcut("4")]
        with patch("keys_router.gui.save_config", wraps=save_config) as save:
            self.choose_mode("88Keys")
            self.assertEqual(save.call_count, 1)
        saved = load_config(self.path)
        self.assertEqual(saved.active.piano_mode, "88keys")
        self.assertEqual([channel.bpm for channel in saved.active.channels], [120, 133.5])
        self.assertTrue(all(profile.piano_mode == "current" for profile in saved.profiles[1:]))
        self.assertEqual(self.app.selected, second.id)
        self.assertFalse(self.output.tokens)
        self.assertIn("Ctrl+1", self.app.sheet_hint.get())
        self.messages.put(("trigger", old_trigger, time.monotonic()))
        self.pump_messages()
        self.assertFalse(self.scheduler.is_running(self.app.channels[0].id))
        self.app.switch_profile(1)
        self.assertEqual(self.app.piano_mode.get(), "Current")
        self.app.switch_profile(0)
        self.assertEqual(self.app.piano_mode.get(), "88Keys")

    def test_empty_profile_can_select_mode_and_import_updates_dropdown(self):
        self.app.switch_profile(2)
        self.choose_mode("PlayPianoSheets")
        self.assertEqual(load_config(self.path).profiles[2].piano_mode, "playpianosheets")
        self.import_into(2, Profile("Plain", []))
        self.assertEqual(self.app.piano_mode.get(), "Current")

    def test_profile_keys_during_modal_dialog_are_discarded(self):
        def dialog(**kwargs):
            self.messages.put(("trigger", self.hook.bindings[Shortcut(0x33)], time.monotonic()))
            self.pump_messages()
            self.messages.put(("trigger", self.hook.bindings[Shortcut(0x32)], time.monotonic()))
            return ""
        with patch("keys_router.gui.filedialog.askopenfilename", side_effect=dialog):
            self.app.import_profile()
        self.pump_messages()
        self.assertEqual(self.app.profile_array.active_index, 0)

    def test_legacy_profile_digit_conflicts_can_be_repaired_without_losing_channels(self):
        channels = [replace(channel, shortcut=str(index)) for index, channel in enumerate(self.app.channels)]
        self.app.channels = channels
        save_config(self.path, self.app.profile_array)
        self.app._select(channels[0].id)
        self.assertFalse(self.app._configure_hotkeys())
        self.assertIn("profile 0", self.app.status.get())
        self.app.shortcut.set("a")
        self.assertTrue(self.app.save_selected())
        self.app._select(channels[1].id)
        self.app.shortcut.set("b")
        self.assertTrue(self.app.save_selected())
        self.app.armed.set(True)
        self.app._toggle_armed()
        self.assertTrue(self.hook.armed)
        self.assertEqual([channel.sheet for channel in self.app.channels], [channel.sheet for channel in channels])
        self.assertEqual([channel.shortcut for channel in load_config(self.path).active.channels], ["a", "b"])

    def test_release_error_during_switch_is_visible_in_the_incoming_profile(self):
        self.scheduler.start_many(self.app.channels)
        with patch.object(self.output, "release_all", side_effect=OSError("release failed")):
            self.assertTrue(self.app.switch_profile(1))
        self.pump_messages()
        self.assertIn("release failed", self.app.status.get())
        self.assertEqual(self.app.playback.get(), "Ready")
