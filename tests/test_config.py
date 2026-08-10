import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from jumatune.config import (
    ApplicationConfig,
    ConfigStore,
    ConfigStoreError,
    InvalidConfigError,
    default_config_path,
)


class ConfigStoreTests(unittest.TestCase):
    def test_missing_file_uses_internal_defaults(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(
                ConfigStore(Path(directory) / "config.json").load(),
                ApplicationConfig(),
            )

    def test_valid_partial_config_and_unknown_fields(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text(
                json.dumps({"history_limit": 7, "default_volume": 60, "future": 1}),
                encoding="utf-8",
            )
            config = ConfigStore(path).load()
        self.assertEqual(config.history_limit, 7)
        self.assertEqual(config.default_volume, 60.0)
        self.assertEqual(config.default_speed, 1.0)

    def test_invalid_json_is_controlled(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text("invalid", encoding="utf-8")
            with self.assertRaises(ConfigStoreError):
                ConfigStore(path).load()

    def test_each_known_field_is_validated(self):
        invalid_payloads = (
            {"history_limit": 0},
            {"history_limit": 101},
            {"default_volume": -1},
            {"default_volume": 101},
            {"default_speed": 1.1},
            {"live_buffer_seconds": 0},
            {"live_buffer_seconds": 31},
            {"live_start_segments": 0},
            {"live_start_segments": 21},
            {"live_resume_buffer_seconds": 0},
            {"live_resume_buffer_seconds": 31},
            {"live_cache_seconds": 0},
            {"live_cache_seconds": 301},
            {
                "live_resume_buffer_seconds": 10,
                "live_cache_seconds": 5,
            },
            {"remember_volume": 1},
            {"remember_speed": "yes"},
        )
        for payload in invalid_payloads:
            with self.subTest(payload=payload), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "config.json"
                path.write_text(json.dumps(payload), encoding="utf-8")
                with self.assertRaises(InvalidConfigError):
                    ConfigStore(path).load()

    def test_new_live_configuration_is_parsed(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text(
                json.dumps(
                    {
                        "live_start_segments": 5,
                        "live_resume_buffer_seconds": 2.5,
                        "live_cache_seconds": 45,
                    }
                ),
                encoding="utf-8",
            )
            config = ConfigStore(path).load()
        self.assertEqual(config.live_start_segments, 5)
        self.assertEqual(config.live_resume_buffer_seconds, 2.5)
        self.assertEqual(config.live_cache_seconds, 45.0)

    def test_v04_live_buffer_migrates_to_legacy_equivalent_profile(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text('{"live_buffer_seconds": 5}', encoding="utf-8")
            config = ConfigStore(path).load()
        self.assertEqual(config.live_start_segments, 3)
        self.assertEqual(config.live_resume_buffer_seconds, 5.0)
        self.assertEqual(config.live_cache_seconds, 15.0)

    def test_explicit_new_fields_override_v04_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text(
                json.dumps(
                    {
                        "live_buffer_seconds": 15,
                        "live_resume_buffer_seconds": 3,
                        "live_cache_seconds": 30,
                    }
                ),
                encoding="utf-8",
            )
            config = ConfigStore(path).load()
        self.assertEqual(config.live_resume_buffer_seconds, 3.0)
        self.assertEqual(config.live_cache_seconds, 30.0)

    def test_xdg_config_home_is_respected(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {"XDG_CONFIG_HOME": directory}):
                path = default_config_path()
        self.assertEqual(path, Path(directory) / "jumatune" / "config.json")

    def test_save_creates_directory_atomically(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "nested" / "config.json"
            store = ConfigStore(path)
            store.save(ApplicationConfig(default_volume=55.0))
            self.assertEqual(store.load().default_volume, 55.0)
            self.assertEqual(json.loads(path.read_text())["version"], 1)


if __name__ == "__main__":
    unittest.main()
