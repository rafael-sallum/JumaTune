"""Coordinate playback, media resolution, preferences, and library updates."""

from dataclasses import dataclass, replace
from typing import Optional

from .config import ApplicationConfig, ConfigStore
from .constants import (
    DEFAULT_CACHE_PAUSE_WAIT,
    DEFAULT_CACHE_SECONDS,
    DEFAULT_SPEED,
    DEFAULT_VOLUME,
)
from .library import LibraryService
from .media import is_temporary_googlevideo_url
from .player import MpvController
from .resolver import ResolvedMedia, YouTubeResolver, is_youtube_url
from .state import ApplicationState, StateStore


class PlaybackServiceError(RuntimeError):
    """Base class for playback workflow failures."""


class NoLastUrlError(PlaybackServiceError):
    """Raised when replay is requested before any URL has been saved."""


@dataclass(frozen=True)
class PlaybackPreferences:
    """Effective values after applying state/config/default precedence."""

    volume: float
    speed: float


@dataclass(frozen=True)
class ApplicationPlaybackStatus:
    """User-facing status without exposing temporary resolved stream URLs."""

    running: bool
    paused: Optional[bool] = None
    idle: Optional[bool] = None
    url: Optional[str] = None
    title: Optional[str] = None
    uploader: Optional[str] = None
    is_live: Optional[bool] = None
    position: Optional[float] = None
    duration: Optional[float] = None
    volume: Optional[float] = None
    speed: Optional[float] = None
    cache_pause_wait: Optional[float] = None
    cache_seconds: Optional[float] = None
    cache_duration: Optional[float] = None
    paused_for_cache: Optional[bool] = None
    cache_buffering_state: Optional[float] = None


class PlaybackService:
    """Run stateful playback workflows without putting rules in CLI or tray."""

    def __init__(
        self,
        controller: MpvController,
        resolver: YouTubeResolver,
        state_store: StateStore,
        config_store: Optional[ConfigStore] = None,
        library_service: Optional[LibraryService] = None,
    ) -> None:
        self.controller = controller
        self.resolver = resolver
        self.state_store = state_store
        self.config_store = config_store
        self.library_service = library_service

    def start(self) -> int:
        state = self.state_store.load()
        config = self._load_config()
        process_id = self.controller.start()
        self._apply_preferences(state, config)
        return process_id

    def ensure_started(self) -> bool:
        state = self.state_store.load()
        config = self._load_config()
        started = False
        if not self.controller.is_running():
            self.controller.start()
            started = True
        self._apply_preferences(state, config)
        return started

    def preferences(self) -> PlaybackPreferences:
        return self._effective_preferences(self.state_store.load(), self._load_config())

    def status(self) -> ApplicationPlaybackStatus:
        """Combine mpv diagnostics with safe original media metadata."""

        player_status = self.controller.get_status()
        state = self.state_store.load()
        active = player_status.running and player_status.idle is not True
        fallback_url = player_status.media_url or ""
        safe_fallback_url = (
            fallback_url
            if active and not is_temporary_googlevideo_url(fallback_url)
            else None
        )
        fallback_title = player_status.media_title or ""
        safe_fallback_title = (
            fallback_title
            if active and not is_temporary_googlevideo_url(fallback_title)
            else None
        )
        return ApplicationPlaybackStatus(
            running=player_status.running,
            paused=player_status.paused,
            idle=player_status.idle,
            url=(state.current_url if active else None) or safe_fallback_url,
            title=(state.current_title if active else None) or safe_fallback_title,
            uploader=state.current_uploader if active else None,
            is_live=state.current_is_live if active else None,
            position=player_status.position,
            duration=player_status.duration,
            volume=player_status.volume,
            speed=player_status.speed,
            cache_pause_wait=player_status.cache_pause_wait,
            cache_seconds=player_status.cache_seconds,
            cache_duration=player_status.cache_duration,
            paused_for_cache=player_status.paused_for_cache,
            cache_buffering_state=player_status.cache_buffering_state,
        )

    def _apply_preferences(
        self, state: ApplicationState, config: ApplicationConfig
    ) -> None:
        preferences = self._effective_preferences(state, config)
        self.controller.set_volume(preferences.volume)
        self.controller.set_speed(preferences.speed)

    def _effective_preferences(
        self, state: ApplicationState, config: ApplicationConfig
    ) -> PlaybackPreferences:
        volume = (
            state.volume
            if config.remember_volume
            and (state.volume_persisted or state.volume != DEFAULT_VOLUME)
            else config.default_volume
        )
        speed = (
            state.speed
            if config.remember_speed
            and (state.speed_persisted or state.speed != DEFAULT_SPEED)
            else config.default_speed
        )
        return PlaybackPreferences(volume=volume, speed=speed)

    def play(self, original_url: str) -> None:
        state = self.state_store.load()
        self._play_and_persist(original_url, state)

    def replay(self) -> None:
        state = self.state_store.load()
        if not state.last_url:
            raise NoLastUrlError("no previously played URL is available")
        self._play_and_persist(state.last_url, state)

    def set_volume(self, value: float) -> None:
        state = self.state_store.load()
        config = self._load_config()
        self.controller.set_volume(value)
        if config.remember_volume:
            self.state_store.save(
                replace(state, volume=float(value), volume_persisted=True)
            )

    def set_speed(self, value: float) -> None:
        state = self.state_store.load()
        config = self._load_config()
        self.controller.set_speed(value)
        if config.remember_speed:
            self.state_store.save(
                replace(state, speed=float(value), speed_persisted=True)
            )

    def _play_and_persist(self, original_url: str, state: ApplicationState) -> None:
        media_url = original_url
        resolved_media: Optional[ResolvedMedia] = None
        if is_youtube_url(original_url):
            resolved_media = self.resolver.resolve(original_url)
            media_url = resolved_media.stream_url

        config = self._load_config()
        self._configure_buffering(resolved_media, config)
        if resolved_media is not None and resolved_media.is_live is True and resolved_media.is_hls:
            self.controller.play(media_url, config.live_start_segments)
        else:
            self.controller.play(media_url)

        temporary_url = is_temporary_googlevideo_url(original_url)
        title = resolved_media.title if resolved_media else None
        uploader = resolved_media.uploader if resolved_media else None
        if self.library_service is not None:
            self.library_service.record_play(original_url, title, uploader)
        self.state_store.save(
            replace(
                state,
                last_url=state.last_url if temporary_url else original_url,
                current_url=None if temporary_url else original_url,
                current_title=title,
                current_uploader=uploader,
                current_is_live=(resolved_media.is_live if resolved_media else None),
            )
        )

    def _configure_buffering(
        self,
        resolved_media: Optional[ResolvedMedia],
        config: ApplicationConfig,
    ) -> None:
        if resolved_media is not None and resolved_media.is_live is True:
            pause_wait = config.live_resume_buffer_seconds
            cache_seconds = config.live_cache_seconds
        else:
            pause_wait = DEFAULT_CACHE_PAUSE_WAIT
            cache_seconds = DEFAULT_CACHE_SECONDS
        self.controller.configure_buffering(pause_wait, cache_seconds)

    def _load_config(self) -> ApplicationConfig:
        return self.config_store.load() if self.config_store else ApplicationConfig()


__all__ = [
    "ApplicationPlaybackStatus",
    "NoLastUrlError",
    "PlaybackPreferences",
    "PlaybackService",
    "PlaybackServiceError",
    "is_temporary_googlevideo_url",
]
