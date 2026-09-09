import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from keys_router.config import load_channels, save_channels
from keys_router.model import Channel


class ConfigTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "nested" / "channels.json"

    def test_round_trip_preserves_per_channel_bpm_and_arbitrary_sheet(self):
        channels = [Channel(name="Mélodie", bpm=91.5, sheet="[aW] \n? ]"), Channel(bpm=146, shortcut="Ctrl+2", sheet="!Q", enabled=False)]
        save_channels(self.path, channels)
        self.assertEqual(load_channels(self.path), channels)
        save_channels(self.path, [])
        self.assertEqual(load_channels(self.path), [])

    def test_missing_config_is_distinct_from_empty_channels(self):
        self.assertIsNone(load_channels(self.path))

    def test_control_overrides_round_trip_and_flags_are_not_persisted(self):
        channel = Channel(shortcut="k", mute_shortcut="Alt+m", pause_shortcut="Ctrl+n", bpm=87)
        save_channels(self.path, [channel])
        self.assertEqual(load_channels(self.path), [channel])
        saved = json.loads(self.path.read_text(encoding="utf-8"))["channels"][0]
        self.assertNotIn("muted", saved)
        self.assertNotIn("paused", saved)

    def test_old_config_loads_without_new_control_fields(self):
        self.path.parent.mkdir()
        channel = Channel(shortcut="F6", bpm=87)
        data = channel.to_dict()
        data.pop("mute_shortcut")
        data.pop("pause_shortcut")
        self.path.write_text(json.dumps({"version": 1, "channels": [data]}), encoding="utf-8")
        self.assertEqual(load_channels(self.path), [channel])

    def test_failed_replace_does_not_damage_existing_config(self):
        channels = [Channel(bpm=72)]
        save_channels(self.path, channels)
        before = self.path.read_bytes()
        with patch("keys_router.config.os.replace", side_effect=PermissionError("locked")), self.assertRaises(PermissionError):
            save_channels(self.path, [Channel(bpm=144)])
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(list(self.path.parent.glob("*.tmp")), [])

    def test_corrupt_or_unknown_config_not_silently_replaced(self):
        self.path.parent.mkdir()
        for text in ("{bad", '{"version":2,"channels":[]}', '{"version":1,"channels":[{}]}'):
            self.path.write_text(text, encoding="utf-8")
            with self.assertRaises(ValueError):
                load_channels(self.path)
            self.assertEqual(self.path.read_text(encoding="utf-8"), text)

    def test_duplicate_ids_are_rejected(self):
        self.path.parent.mkdir()
        item = Channel(id="same").to_dict()
        self.path.write_text(json.dumps({"version": 1, "channels": [item, item]}), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "unique"):
            load_channels(self.path)
