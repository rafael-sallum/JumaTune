import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from jumatune.config import ApplicationConfig, ConfigStore
from jumatune.library import (
    FavoriteItem,
    FavoritesStore,
    HistoryStore,
    InvalidLibraryError,
    LibraryService,
    default_favorites_path,
    default_history_path,
)


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        directory = Path(self.temporary.name)
        self.config_store = ConfigStore(directory / "config.json")
        self.favorites_store = FavoritesStore(directory / "favorites.json")
        self.history_store = HistoryStore(directory / "history.json")
        self.service = LibraryService(
            self.config_store, self.favorites_store, self.history_store
        )

    def tearDown(self):
        self.temporary.cleanup()

    def test_add_replace_without_duplicate_and_remove_favorite(self):
        self.service.add_favorite("https://youtu.be/a", "A", "Channel")
        self.service.add_favorite("https://youtu.be/a", "New A", None)
        favorites = self.service.favorites()
        self.assertEqual(favorites, [FavoriteItem("https://youtu.be/a", "New A")])
        self.assertTrue(self.service.remove_favorite("https://youtu.be/a"))
        self.assertEqual(self.service.favorites(), [])

    def test_favorites_persist_and_unknown_fields_are_tolerated(self):
        self.favorites_store.path.write_text(
            json.dumps({
                "version": 1,
                "favorites": [{"url": "https://example/a", "title": "A", "future": 1}],
                "future": True,
            }),
            encoding="utf-8",
        )
        self.assertEqual(self.service.favorites()[0].title, "A")

    def test_googlevideo_is_rejected_by_favorites_and_store(self):
        with self.assertRaises(ValueError):
            self.service.add_favorite("https://rr.googlevideo.com/x", "x", None)
        self.favorites_store.path.write_text(
            '{"favorites":[{"url":"https://rr.googlevideo.com/x"}]}',
            encoding="utf-8",
        )
        with self.assertRaises(InvalidLibraryError):
            self.favorites_store.load()

    def test_history_is_mru_deduplicated_and_limited(self):
        self.config_store.save(ApplicationConfig(history_limit=2))
        self.service.record_play("https://example/a", "A", None)
        self.service.record_play("https://example/b", "B", None)
        self.service.record_play("https://example/a", "New A", None)
        self.service.record_play("https://example/c", "C", None)
        self.assertEqual(
            [item.url for item in self.service.history()],
            ["https://example/c", "https://example/a"],
        )

    def test_history_ignores_googlevideo_and_can_be_cleared(self):
        self.service.record_play("https://example/a", "A", None)
        self.service.record_play("https://rr.googlevideo.com/x", "Temp", None)
        self.assertEqual(len(self.service.history()), 1)
        self.service.clear_history()
        self.assertEqual(self.service.history(), [])

    def test_xdg_paths(self):
        with patch.dict(os.environ, {"XDG_CONFIG_HOME": self.temporary.name}):
            self.assertEqual(
                default_favorites_path(),
                Path(self.temporary.name) / "jumatune" / "favorites.json",
            )
            self.assertEqual(
                default_history_path(),
                Path(self.temporary.name) / "jumatune" / "history.json",
            )


if __name__ == "__main__":
    unittest.main()
