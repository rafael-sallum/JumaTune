"""Coordinate playback, media resolution, and persisted preferences."""

from dataclasses import replace
from typing import Optional
from urllib.parse import urlparse

from .player import MpvController
from .resolver import YouTubeResolver, is_youtube_url
from .state import ApplicationState, StateStore


class PlaybackServiceError(RuntimeError):
    """Base class for playback workflow failures."""


class NoLastUrlError(PlaybackServiceError):
    """Raised when replay is requested before any URL has been saved."""


def is_temporary_googlevideo_url(url: str) -> bool:
    """Return whether a URL points directly to YouTube's temporary media CDN."""

    try:
        hostname = (urlparse(url).hostname or "").lower().rstrip(".")
    except ValueError:
        return False
    return hostname == "googlevideo.com" or hostname.endswith(".googlevideo.com")


class PlaybackService:
    """Run stateful playback workflows without putting rules in the CLI."""

    def __init__(
        self,
        controller: MpvController,
        resolver: YouTubeResolver,
        state_store: StateStore,
    ) -> None:
        self.controller = controller
        self.resolver = resolver
        self.state_store = state_store

    def start(self) -> int:
        """Start mpv and apply the persisted volume and speed preferences."""

        state = self.state_store.load()
        process_id = self.controller.start()
        self.controller.set_volume(state.volume)
        self.controller.set_speed(state.speed)
        return process_id

    def play(self, original_url: str) -> None:
        """Resolve and play a URL, then remember its non-temporary original form."""

        state: Optional[ApplicationState] = None
        if not is_temporary_googlevideo_url(original_url):
            state = self.state_store.load()
        self._play_and_persist(original_url, state)

    def replay(self) -> None:
        """Replay the last saved URL through the normal resolution workflow."""

        state = self.state_store.load()
        if not state.last_url:
            raise NoLastUrlError("no previously played URL is available")
        persisted_state: Optional[ApplicationState]
        if is_temporary_googlevideo_url(state.last_url):
            persisted_state = None
        else:
            persisted_state = state
        self._play_and_persist(state.last_url, persisted_state)

    def set_volume(self, value: float) -> None:
        """Apply and persist mpv's application-specific volume."""

        state = self.state_store.load()
        self.controller.set_volume(value)
        self.state_store.save(replace(state, volume=float(value)))

    def set_speed(self, value: float) -> None:
        """Apply and persist the preferred playback speed."""

        state = self.state_store.load()
        self.controller.set_speed(value)
        self.state_store.save(replace(state, speed=float(value)))

    def _play_and_persist(
        self, original_url: str, state: Optional[ApplicationState]
    ) -> None:
        media_url = original_url
        if is_youtube_url(original_url):
            media_url = self.resolver.resolve(original_url).stream_url
        self.controller.play(media_url)
        if state is not None:
            self.state_store.save(replace(state, last_url=original_url))
