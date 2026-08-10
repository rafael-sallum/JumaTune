"""Persist and coordinate favorites and recent playback history."""

import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Generic, List, Optional, Sequence, Type, TypeVar

from .config import ConfigStore
from .json_storage import JsonStorageError, atomic_write_json, read_json
from .media import is_temporary_googlevideo_url


LIBRARY_FORMAT_VERSION = 1


class LibraryStoreError(RuntimeError):
    """Base class for library storage failures."""


class InvalidLibraryError(LibraryStoreError):
    """Raised when a favorites or history file is invalid."""


@dataclass(frozen=True)
class FavoriteItem:
    url: str
    title: Optional[str] = None
    uploader: Optional[str] = None


@dataclass(frozen=True)
class HistoryItem:
    url: str
    title: Optional[str] = None
    uploader: Optional[str] = None


ItemType = TypeVar("ItemType", FavoriteItem, HistoryItem)


def _config_directory() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME")
    return Path(base).expanduser() if base else Path.home() / ".config"


def default_favorites_path() -> Path:
    return _config_directory() / "jumatune" / "favorites.json"


def default_history_path() -> Path:
    return _config_directory() / "jumatune" / "history.json"


class _ItemsStore(Generic[ItemType]):
    def __init__(
        self,
        path: Path,
        collection_key: str,
        item_type: Type[ItemType],
    ) -> None:
        self.path = path
        self.collection_key = collection_key
        self.item_type = item_type

    def load(self) -> List[ItemType]:
        try:
            payload = read_json(self.path)
        except JsonStorageError as error:
            raise LibraryStoreError(str(error)) from error
        if payload is None:
            return []
        return self._decode(payload)

    def save(self, items: Sequence[ItemType]) -> None:
        payload = {
            "version": LIBRARY_FORMAT_VERSION,
            self.collection_key: [asdict(item) for item in items],
        }
        validated = self._decode(payload)
        payload[self.collection_key] = [asdict(item) for item in validated]
        try:
            atomic_write_json(self.path, payload, ".{}-".format(self.collection_key))
        except JsonStorageError as error:
            raise LibraryStoreError(str(error)) from error

    def _decode(self, payload: Any) -> List[ItemType]:
        if not isinstance(payload, dict):
            raise InvalidLibraryError("{} must contain a JSON object".format(self.path))
        version = payload.get("version", LIBRARY_FORMAT_VERSION)
        if isinstance(version, bool) or not isinstance(version, int):
            raise InvalidLibraryError("library version must be an integer")
        if version != LIBRARY_FORMAT_VERSION:
            raise InvalidLibraryError("unsupported library version: {}".format(version))
        raw_items = payload.get(self.collection_key, [])
        if not isinstance(raw_items, list):
            raise InvalidLibraryError("{} must be a list".format(self.collection_key))
        result: List[ItemType] = []
        urls = set()
        for raw_item in raw_items:
            item = self._decode_item(raw_item)
            if item.url in urls:
                raise InvalidLibraryError("duplicate library URL: {}".format(item.url))
            urls.add(item.url)
            result.append(item)
        return result

    def _decode_item(self, payload: Any) -> ItemType:
        if not isinstance(payload, dict):
            raise InvalidLibraryError("library items must be JSON objects")
        url = payload.get("url")
        if not isinstance(url, str) or not url.strip():
            raise InvalidLibraryError("library item URL must be a non-empty string")
        if is_temporary_googlevideo_url(url):
            raise InvalidLibraryError("temporary googlevideo URLs cannot be stored")
        title = payload.get("title")
        uploader = payload.get("uploader")
        for key, value in (("title", title), ("uploader", uploader)):
            if value is not None and not isinstance(value, str):
                raise InvalidLibraryError("library item {} must be a string or null".format(key))
        return self.item_type(url=url, title=title, uploader=uploader)


class FavoritesStore(_ItemsStore[FavoriteItem]):
    def __init__(self, path: Optional[Path] = None) -> None:
        super().__init__(path or default_favorites_path(), "favorites", FavoriteItem)


class HistoryStore(_ItemsStore[HistoryItem]):
    def __init__(self, path: Optional[Path] = None) -> None:
        super().__init__(path or default_history_path(), "history", HistoryItem)


class LibraryService:
    """Apply library rules without exposing JSON details to playback or UI."""

    def __init__(
        self,
        config_store: ConfigStore,
        favorites_store: FavoritesStore,
        history_store: HistoryStore,
    ) -> None:
        self.config_store = config_store
        self.favorites_store = favorites_store
        self.history_store = history_store

    def favorites(self) -> List[FavoriteItem]:
        return self.favorites_store.load()

    def history(self) -> List[HistoryItem]:
        limit = self.config_store.load().history_limit
        return self.history_store.load()[:limit]

    def add_favorite(
        self, url: str, title: Optional[str], uploader: Optional[str]
    ) -> FavoriteItem:
        if is_temporary_googlevideo_url(url):
            raise ValueError("temporary googlevideo URLs cannot be favorited")
        item = FavoriteItem(url=url, title=title or url, uploader=uploader)
        existing = [favorite for favorite in self.favorites() if favorite.url != url]
        self.favorites_store.save(existing + [item])
        return item

    def remove_favorite(self, url: str) -> bool:
        favorites = self.favorites()
        updated = [item for item in favorites if item.url != url]
        if len(updated) == len(favorites):
            return False
        self.favorites_store.save(updated)
        return True

    def is_favorite(self, url: str) -> bool:
        return any(item.url == url for item in self.favorites())

    def record_play(
        self, url: str, title: Optional[str], uploader: Optional[str]
    ) -> None:
        if is_temporary_googlevideo_url(url):
            return
        item = HistoryItem(url=url, title=title or url, uploader=uploader)
        existing = [history for history in self.history_store.load() if history.url != url]
        limit = self.config_store.load().history_limit
        self.history_store.save(([item] + existing)[:limit])

    def clear_history(self) -> None:
        self.history_store.save([])


def item_label(item: Any) -> str:
    """Return the preferred compact menu label for a library item."""

    if item.title and item.uploader:
        return "{} — {}".format(item.uploader, item.title)
    return item.title or item.url
