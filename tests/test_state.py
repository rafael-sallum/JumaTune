import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from jumatune.state import (
    ApplicationState,
    InvalidStateError,
    StateStore,
    default_state_path,
)


class StateStoreTests(unittest.TestCase):
    def test_missing_file_returns_default_state(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            store = StateStore(Path(temporary_directory) / "missing" / "state.json")

            state = store.load()

        self.assertEqual(state, ApplicationState())
        self.assertEqual(state.volume, 100.0)
        self.assertEqual(state.speed, 1.0)
        self.assertIsNone(state.last_url)

    def test_save_creates_directory_and_persists_state(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            state_path = (
                Path(temporary_directory) / "config" / "jumatune" / "state.json"
            )
            store = StateStore(state_path)
            expected_state = ApplicationState(
                last_url="https://youtu.be/abc",
                volume=30.0,
                speed=1.25,
                current_title="Example",
                current_uploader="Channel",
                current_is_live=True,
            )

            store.save(expected_state)

            self.assertTrue(state_path.parent.is_dir())
            self.assertEqual(store.load(), expected_state)
            payload = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["version"], 1)

    def test_missing_fields_use_defaults_and_unknown_fields_are_ignored(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            state_path = Path(temporary_directory) / "state.json"
            state_path.write_text('{"last_url": "https://example.com", "future": 1}')

            state = StateStore(state_path).load()

        self.assertEqual(state.last_url, "https://example.com")
        self.assertEqual(state.volume, 100.0)
        self.assertEqual(state.speed, 1.0)

    def test_invalid_json_raises_controlled_error(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            state_path = Path(temporary_directory) / "state.json"
            state_path.write_text("not JSON", encoding="utf-8")

            with self.assertRaises(InvalidStateError):
                StateStore(state_path).load()

    def test_invalid_persisted_values_raise_controlled_error(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            state_path = Path(temporary_directory) / "state.json"
            state_path.write_text('{"speed": 1.1}', encoding="utf-8")

            with self.assertRaises(InvalidStateError):
                StateStore(state_path).load()

    def test_invalid_live_state_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            state_path = Path(temporary_directory) / "state.json"
            state_path.write_text('{"current_is_live": "yes"}', encoding="utf-8")
            with self.assertRaises(InvalidStateError):
                StateStore(state_path).load()

    def test_default_path_respects_xdg_config_home(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            with patch.dict(
                os.environ, {"XDG_CONFIG_HOME": temporary_directory}, clear=False
            ):
                path = default_state_path()

        self.assertEqual(
            path, Path(temporary_directory) / "jumatune" / "state.json"
        )


if __name__ == "__main__":
    unittest.main()
