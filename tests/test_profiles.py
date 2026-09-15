from dataclasses import replace
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from keys_router.config import load_config, load_profile, save_channels, save_config, save_profile
from keys_router.hotkeys import HotkeyMatcher, Shortcut, Trigger, build_bindings, profile_bindings
from keys_router.model import Channel, Profile, default_profiles


class ProfilePersistenceTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "profiles.json"

    def test_first_launch_has_four_independent_slots_and_only_default_has_examples(self):
        self.assertIsNone(load_config(self.path))
        profiles = default_profiles()
        self.assertEqual(len(profiles.profiles), 4)
        self.assertEqual(profiles.active_index, 0)
        self.assertEqual(profiles.active.name, "Default")
        self.assertEqual([channel.shortcut for channel in profiles.active.channels], ["4", "5"])
        self.assertEqual([channel.bpm for channel in profiles.active.channels], [120, 90])
        self.assertEqual([len(profile.channels) for profile in profiles.profiles], [2, 0, 0, 0])
        self.assertEqual(len({id(profile.channels) for profile in profiles.profiles}), 4)

    def test_legacy_channels_migrate_without_losing_settings_or_rewriting_on_read(self):
        channels = [Channel(name="Mélodie", shortcut="k", bpm=87.5, sheet="[!Wa] \n? ]",
                            mute_shortcut="Alt+m", pause_shortcut="Ctrl+n", enabled=False)]
        save_channels(self.path, channels)
        before = self.path.read_bytes()
        profiles = load_config(self.path)
        self.assertEqual(profiles, default_profiles(channels))
        self.assertEqual(self.path.read_bytes(), before)
        save_config(self.path, profiles)
        self.assertEqual(load_config(self.path), profiles)
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8"))["version"], 2)

    def test_legacy_empty_channels_stay_empty_after_migration_and_restart(self):
        save_channels(self.path, [])
        profiles = load_config(self.path)
        save_config(self.path, profiles)
        self.assertTrue(all(not profile.channels for profile in load_config(self.path).profiles))

    def test_array_can_grow_and_active_slot_survives_restart(self):
        profiles = default_profiles()
        profiles = replace(profiles, profiles=profiles.profiles + [Profile("Fifth", [Channel(bpm=43)])], active_index=4)
        save_config(self.path, profiles)
        self.assertEqual(load_config(self.path), profiles)

    def test_export_round_trips_only_one_profile_and_all_channel_settings(self):
        profile = Profile("Étude", [Channel(bpm=83.25, sheet="[3a] ? W\n[", shortcut="z", mute_shortcut="Alt+m"),
                                    Channel(bpm=191, sheet="!a", shortcut="0", pause_shortcut="Shift+Ctrl+k", enabled=False)])
        save_profile(self.path, profile)
        self.assertEqual(load_profile(self.path), profile)
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(set(data), {"version", "kind", "profile"})
        self.assertNotIn("muted", data["profile"]["channels"][0])
        self.assertNotIn("paused", data["profile"]["channels"][0])
        with self.assertRaises(ValueError):
            load_config(self.path)

    def test_empty_profile_export_round_trips(self):
        profile = Profile("Empty")
        save_profile(self.path, profile)
        self.assertEqual(load_profile(self.path), profile)

    def test_piano_mode_persists_in_config_and_profile_export(self):
        for mode in ("playpianosheets", "88keys"):
            with self.subTest(mode=mode):
                profile = Profile("Site sheets", [Channel(shortcut="4", sheet=":1'--:j'")], mode)
                profiles = default_profiles()
                profiles.profiles[2] = profile
                save_config(self.path, profiles)
                self.assertEqual(load_config(self.path), profiles)
                save_profile(self.path, profile)
                self.assertEqual(load_profile(self.path), profile)

    def test_old_profiles_default_to_current_without_rewriting(self):
        data = default_profiles().to_dict()
        for profile in data["profiles"]:
            profile.pop("piano_mode")
        self.path.write_text(json.dumps(data), encoding="utf-8")
        before = self.path.read_bytes()
        self.assertTrue(all(profile.piano_mode == "current" for profile in load_config(self.path).profiles))
        self.assertEqual(self.path.read_bytes(), before)

    def test_unknown_piano_modes_are_not_silently_reinterpreted(self):
        for mode in ("unknown", None, [], 1):
            with self.subTest(mode=mode), self.assertRaisesRegex(ValueError, "piano mode"):
                Profile.from_dict({"name": "Bad", "channels": [], "piano_mode": mode})

    def test_same_channel_ids_are_allowed_in_different_slots(self):
        profile = Profile("Copy", [Channel(id="same", shortcut="1")])
        profiles = replace(default_profiles(), profiles=[profile] * 4)
        save_config(self.path, profiles)
        self.assertEqual(load_config(self.path), profiles)
        duplicate = replace(profile, channels=profile.channels * 2)
        save_profile(self.path, duplicate)
        with self.assertRaisesRegex(ValueError, "unique"):
            load_profile(self.path)

    def test_malformed_array_is_rejected_and_file_preserved(self):
        valid = default_profiles().to_dict()
        invalid = ["{bad", {**valid, "version": 3}, {**valid, "version": True},
                   {**valid, "active_profile": -1}, {**valid, "active_profile": 4},
                   {**valid, "active_profile": True}, {**valid, "active_profile": "1"},
                   {**valid, "profiles": []}, {**valid, "profiles": [{"name": "Bad", "channels": {}}] * 4},
                   {**valid, "profiles": [{"name": "", "channels": []}] * 4}]
        for data in invalid:
            with self.subTest(data=data):
                text = data if isinstance(data, str) else json.dumps(data)
                self.path.write_text(text, encoding="utf-8")
                with self.assertRaises(ValueError):
                    load_config(self.path)
                self.assertEqual(self.path.read_text(encoding="utf-8"), text)

    def test_profile_loader_rejects_workspace_legacy_and_invalid_exports(self):
        profile = Profile("Valid").to_dict()
        for data in (default_profiles().to_dict(), {"version": 1, "channels": []},
                     {"version": 2, "kind": "keys-router-profile", "profile": profile},
                     {"version": True, "kind": "keys-router-profile", "profile": profile},
                     {"version": 1, "kind": "keys-router-profile", "profile": None}):
            with self.subTest(data=data):
                self.path.write_text(json.dumps(data), encoding="utf-8")
                with self.assertRaises(ValueError):
                    load_profile(self.path)

    def test_failed_atomic_save_preserves_config_and_export(self):
        for save, original, updated in ((save_config, default_profiles(), default_profiles([])),
                                        (save_profile, Profile("Old"), Profile("New"))):
            with self.subTest(save=save.__name__):
                save(self.path, original)
                before = self.path.read_bytes()
                with patch("keys_router.config.os.replace", side_effect=PermissionError("locked")), self.assertRaises(PermissionError):
                    save(self.path, updated)
                self.assertEqual(self.path.read_bytes(), before)
                self.assertEqual(list(self.path.parent.glob("*.tmp")), [])


class ProfileHotkeyTests(unittest.TestCase):
    def setUp(self):
        self.matcher = HotkeyMatcher()
        self.bindings = build_bindings([Channel(id="channel", shortcut="4")], profile_count=4)
        self.matcher.configure(self.bindings)

    def test_number_row_zero_through_three_switch_once_and_consume_repeats_and_release(self):
        for index in range(4):
            vk = 0x30 + index
            expected = Trigger(action="profile", profile_index=index)
            self.assertEqual(self.matcher.handle(vk, True), (True, (expected,)))
            self.matcher.configure(self.bindings)  # A switch reconfigures while the digit is held.
            self.assertEqual(self.matcher.handle(vk, True), (True, ()))
            self.assertEqual(self.matcher.handle(vk, False), (True, ()))
            self.assertEqual(self.matcher.handle(vk, False), (False, ()))

    def test_editor_number_entry_and_channel_typing_are_not_consumed(self):
        for vk in (0x30, 0x31, 0x32, 0x33, 0x34, 0x41, 0xA0, 0xA2):
            self.assertEqual(self.matcher.handle(vk, True, active=False), (False, ()))
            self.assertEqual(self.matcher.handle(vk, False, active=False), (False, ()))

    def test_entering_editor_cancels_pending_play_but_preserves_release_consumption(self):
        self.matcher.handle(0x34, True)
        self.assertEqual(self.matcher.handle(0x34, False, active=False), (True, ()))
        self.assertEqual(self.matcher.handle(0xA0, False), (False, ()))

    def test_disarmed_injected_modified_and_numpad_keys_do_not_switch(self):
        for kwargs in ({"active": False}, {"injected": True}):
            self.assertEqual(self.matcher.handle(0x30, True, **kwargs), (False, ()))
            self.assertEqual(self.matcher.handle(0x30, False, **kwargs), (False, ()))
        self.matcher.handle(0xA2, True)
        self.assertEqual(self.matcher.handle(0x30, True), (False, ()))
        self.assertEqual(self.matcher.handle(0x30, False), (False, ()))
        self.matcher.handle(0xA2, False)
        for vk in (0x60, 0x61, 0x62, 0x63, 0x70, 0x71, 0x72, 0x73):
            self.assertEqual(self.matcher.handle(vk, True), (False, ()))
            self.assertEqual(self.matcher.handle(vk, False), (False, ()))

    def test_profile_digits_are_reserved_and_future_slots_get_number_row_keys(self):
        for key in "0123":
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "profile"):
                build_bindings([Channel(shortcut=key)], profile_count=4)
        self.assertEqual(len(profile_bindings(12)), 10)
        self.assertEqual(profile_bindings(10)[Shortcut(0x39)].profile_index, 9)
