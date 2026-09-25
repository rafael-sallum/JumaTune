"""Coordinate playback, media resolution, recovery, preferences, and library."""

import logging
import threading
import time
from dataclasses import dataclass, replace
from typing import Any, Callable, Dict, List, Optional

from .config import ApplicationConfig, ConfigStore
from .constants import (
    DEFAULT_CACHE_PAUSE_WAIT,
    DEFAULT_CACHE_SECONDS,
    DEFAULT_SPEED,
    DEFAULT_VOLUME,
)
from .library import LibraryService
from .logging_utils import build_logger, sanitize_diagnostic
from .media import is_temporary_googlevideo_url
from .playback import PlaybackDiagnostic, PlaybackState, PlaybackTermination
from .player import (
    MpvConnectionError,
    MpvController,
    MpvPlaybackError,
    PlaybackStatus,
)
from .resolver import (
    MediaResolutionError,
    ResolvedMedia,
    YouTubeResolutionStrategy,
    YouTubeResolver,
    is_youtube_url,
)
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
    playback_state: PlaybackState = PlaybackState.IDLE
    last_error: Optional[str] = None
    termination: Optional[PlaybackTermination] = None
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


StateListener = Callable[[PlaybackState], None]


class PlaybackService:
    """Own application playback rules without depending on CLI or GTK."""

    LIVE_STALL_SECONDS = 12.0
    LIVE_RECOVERY_MAX_ATTEMPTS = 3
    LIVE_RECOVERY_BACKOFF_SECONDS = (2.0, 5.0, 10.0)
    RECORDED_FALLBACK_TERMINATIONS = frozenset(
        (
            PlaybackTermination.LOAD_FAILURE,
            PlaybackTermination.IMMEDIATE_END,
            PlaybackTermination.EOF,
            PlaybackTermination.TIMEOUT,
        )
    )
    RECORDED_FALLBACK_STRATEGIES = (
        YouTubeResolutionStrategy.DEFAULT,
        YouTubeResolutionStrategy.ANDROID,
    )

    def __init__(
        self,
        controller: MpvController,
        resolver: YouTubeResolver,
        state_store: StateStore,
        config_store: Optional[ConfigStore] = None,
        library_service: Optional[LibraryService] = None,
        clock: Callable[[], float] = time.monotonic,
        logger: Optional[logging.Logger] = None,
    ) -> None:
        self.controller = controller
        self.resolver = resolver
        self.state_store = state_store
        self.config_store = config_store
        self.library_service = library_service
        self._clock = clock
        self._logger = logger
        self._lock = threading.RLock()
        self._playback_state = PlaybackState.IDLE
        self._last_diagnostic: Optional[PlaybackDiagnostic] = None
        self._listeners: List[StateListener] = []
        self._operation_id = 0
        self._expected_stop = False
        self._stall_started_at: Optional[float] = None
        self._next_recovery_at = 0.0
        self._recovery_attempts = 0

    @property
    def playback_state(self) -> PlaybackState:
        with self._lock:
            return self._playback_state

    @property
    def last_diagnostic(self) -> Optional[PlaybackDiagnostic]:
        with self._lock:
            return self._last_diagnostic

    def add_state_listener(self, listener: StateListener) -> None:
        """Register a lightweight callback for immediate UI refresh scheduling."""

        with self._lock:
            self._listeners.append(listener)

    def start(self) -> int:
        state = self.state_store.load()
        config = self._load_config()
        process_id = self.controller.start()
        self._apply_preferences(state, config)
        self._transition(PlaybackState.IDLE)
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
        """Combine mpv diagnostics, confirmed metadata, and application state."""

        player_status = self.controller.get_status()
        state = self.state_store.load()
        self._update_state_from_status(player_status, state)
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
        diagnostic = self.last_diagnostic
        return ApplicationPlaybackStatus(
            running=player_status.running,
            playback_state=self.playback_state,
            last_error=diagnostic.message if diagnostic else None,
            termination=diagnostic.termination if diagnostic else None,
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

    def play(self, original_url: str) -> None:
        state = self.state_store.load()
        operation_id = self._begin_operation(
            PlaybackState.RESOLVING
            if is_youtube_url(original_url)
            else PlaybackState.LOADING
        )
        try:
            self._play_and_persist(original_url, state, operation_id)
        except Exception as error:
            if not self._is_current_operation(operation_id):
                return
            self._fail(error)
            raise

    def replay(self) -> None:
        state = self.state_store.load()
        if not state.last_url:
            raise NoLastUrlError("no previously played URL is available")
        operation_id = self._begin_operation(
            PlaybackState.RESOLVING
            if is_youtube_url(state.last_url)
            else PlaybackState.LOADING
        )
        try:
            self._play_and_persist(state.last_url, state, operation_id)
        except Exception as error:
            if not self._is_current_operation(operation_id):
                return
            self._fail(error)
            raise

    def pause(self) -> None:
        self.controller.pause()
        self._transition(PlaybackState.PAUSED)

    def resume(self) -> None:
        self.controller.resume()
        self._transition(PlaybackState.PLAYING)

    def stop(self) -> None:
        with self._lock:
            self._operation_id += 1
            self._expected_stop = True
            self._stall_started_at = None
        self.controller.stop()
        self._clear_current_media()
        self._transition(PlaybackState.IDLE, clear_error=True)

    def cancel_pending(self) -> None:
        """Prevent an in-flight resolution or recovery from loading more media."""

        with self._lock:
            self._operation_id += 1
            self._stall_started_at = None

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

    def monitor(self) -> ApplicationPlaybackStatus:
        """Refresh state and recover a confirmed YouTube live after a sustained stall."""

        status = self.status()
        now = self._clock()
        stalled = (
            status.is_live is True
            and bool(status.url)
            and is_youtube_url(status.url or "")
            and status.idle is not True
            and status.paused is not True
            and status.paused_for_cache is True
            and (status.cache_duration is None or status.cache_duration <= 0)
            and (
                status.cache_buffering_state is None
                or status.cache_buffering_state <= 0
            )
        )
        if not stalled:
            with self._lock:
                self._stall_started_at = None
            return status

        with self._lock:
            if self._stall_started_at is None:
                self._stall_started_at = now
                should_transition = True
                ready = False
            else:
                should_transition = False
                ready = (
                    now - self._stall_started_at >= self.LIVE_STALL_SECONDS
                    and now >= self._next_recovery_at
                )
        if should_transition:
            self._transition(PlaybackState.BUFFERING)
        elif ready:
            self._recover_live(status.url or "")
        return self.status()

    def handle_mpv_event(self, event: Dict[str, Any]) -> None:
        """Interpret a low-level mpv event without exposing IPC rules to GTK."""

        if event.get("event") != "end-file":
            return
        reason = str(event.get("reason") or "unknown").lower()
        if self.playback_state in (PlaybackState.LOADING, PlaybackState.RECOVERING):
            return
        with self._lock:
            expected_stop = self._expected_stop
            self._expected_stop = False
        if reason == "stop" and expected_stop:
            self._transition(PlaybackState.IDLE, clear_error=True)
            return
        if reason == "eof":
            self._clear_current_media()
            self._transition(PlaybackState.IDLE, clear_error=True)
            return
        if reason in ("stop", "quit"):
            self._clear_current_media()
            self._transition(PlaybackState.IDLE, clear_error=True)
            return
        detail = event.get("file_error", event.get("error"))
        technical_detail = "end-file reason={}".format(reason)
        if detail not in (None, "success"):
            technical_detail = "{}; file_error={}".format(
                technical_detail, detail
            )
        diagnostic = PlaybackDiagnostic(
            PlaybackTermination.MPV_ERROR,
            "Falha durante a reprodução.",
            technical_detail,
        )
        self._set_diagnostic(diagnostic)
        self._clear_current_media()
        self._transition(PlaybackState.ERROR)

    def _play_and_persist(
        self, original_url: str, state: ApplicationState, operation_id: int
    ) -> None:
        media_url = original_url
        resolved_media: Optional[ResolvedMedia] = None
        if is_youtube_url(original_url):
            resolved_media = self.resolver.resolve(original_url)
            if not self._is_current_operation(operation_id):
                return
            media_url = resolved_media.stream_url
            self._transition(PlaybackState.LOADING)

        config = self._load_config()

        def load(media: Optional[ResolvedMedia], url: str) -> None:
            self._configure_buffering(media, config)
            if media is not None and media.is_live is True and media.is_hls:
                self.controller.play(url, config.live_start_segments)
            else:
                self.controller.play(url)

        try:
            self._run_player_operation_once_with_recovery(
                lambda: load(resolved_media, media_url), state, config
            )
        except MpvPlaybackError as error:
            for strategy in self.RECORDED_FALLBACK_STRATEGIES:
                if not self._should_retry_recorded_youtube(
                    original_url, resolved_media, error, operation_id
                ):
                    raise
                self._get_logger().warning(
                    "recorded YouTube playback failed; "
                    "retrying once with {} resolver strategy".format(strategy.value)
                )
                self._transition(PlaybackState.RESOLVING)
                alternate_media = self.resolver.resolve_with_strategy(
                    original_url, strategy
                )
                if not self._is_current_operation(operation_id):
                    return
                if (
                    alternate_media.is_live is not False
                    or alternate_media.stream_url == resolved_media.stream_url
                ):
                    raise error
                resolved_media = alternate_media
                media_url = resolved_media.stream_url
                self._transition(PlaybackState.LOADING)
                try:
                    self._run_player_operation_once_with_recovery(
                        lambda: load(resolved_media, media_url), state, config
                    )
                    break
                except MpvPlaybackError as retry_error:
                    error = retry_error
            else:
                raise error
        if not self._is_current_operation(operation_id):
            return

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
        with self._lock:
            self._recovery_attempts = 0
            self._stall_started_at = None
            self._expected_stop = False
        self._transition(PlaybackState.PLAYING, clear_error=True)

    def _should_retry_recorded_youtube(
        self,
        original_url: str,
        resolved_media: Optional[ResolvedMedia],
        error: MpvPlaybackError,
        operation_id: int,
    ) -> bool:
        """Return whether one fresh default-client attempt is appropriate."""

        return (
            self._is_current_operation(operation_id)
            and is_youtube_url(original_url)
            and resolved_media is not None
            and resolved_media.is_live is False
            and error.result.termination in self.RECORDED_FALLBACK_TERMINATIONS
        )

    def _run_player_operation_once_with_recovery(
        self,
        operation: Callable[[], None],
        state: ApplicationState,
        config: ApplicationConfig,
    ) -> None:
        try:
            operation()
        except MpvConnectionError:
            recover = getattr(self.controller, "recover_stale_socket", None)
            if recover is None or not recover():
                raise
            self._apply_preferences(state, config)
            operation()

    def _recover_live(self, original_url: str) -> None:
        with self._lock:
            if self._recovery_attempts >= self.LIVE_RECOVERY_MAX_ATTEMPTS:
                return
            self._recovery_attempts += 1
            attempt = self._recovery_attempts
            operation_id = self._operation_id
        self._transition(PlaybackState.RECOVERING)
        self._get_logger().warning(
            "recovering stalled YouTube live (attempt %s)", attempt
        )
        try:
            resolved = self.resolver.resolve(original_url)
            if not self._is_current_operation(operation_id):
                return
            config = self._load_config()
            self._configure_buffering(resolved, config)
            if resolved.is_live is True and resolved.is_hls:
                self.controller.play(resolved.stream_url, config.live_start_segments)
            else:
                self.controller.play(resolved.stream_url)
            with self._lock:
                self._recovery_attempts = 0
                self._next_recovery_at = 0.0
                self._stall_started_at = None
            self._transition(PlaybackState.PLAYING, clear_error=True)
        except Exception as error:
            diagnostic = self._diagnostic_for_error(error)
            self._set_diagnostic(diagnostic)
            if attempt >= self.LIVE_RECOVERY_MAX_ATTEMPTS:
                self._transition(PlaybackState.ERROR)
                return
            backoff = self.LIVE_RECOVERY_BACKOFF_SECONDS[attempt - 1]
            with self._lock:
                now = self._clock()
                self._next_recovery_at = now + backoff
                self._stall_started_at = now - self.LIVE_STALL_SECONDS
            self._transition(PlaybackState.BUFFERING)

    def _update_state_from_status(
        self, player_status: PlaybackStatus, state: ApplicationState
    ) -> None:
        current = self.playback_state
        if current == PlaybackState.ERROR:
            return
        if current in (
            PlaybackState.RESOLVING,
            PlaybackState.LOADING,
            PlaybackState.RECOVERING,
        ):
            return
        if not player_status.running:
            if current != PlaybackState.ERROR:
                if state.current_url:
                    self._clear_current_media(state)
                self._transition(PlaybackState.IDLE)
            return
        if player_status.idle is True:
            if current in (
                PlaybackState.PLAYING,
                PlaybackState.PAUSED,
                PlaybackState.BUFFERING,
            ) and state.current_url:
                self._set_diagnostic(
                    PlaybackDiagnostic(
                        PlaybackTermination.UNKNOWN,
                        "A reprodução terminou inesperadamente.",
                    )
                )
                self._clear_current_media(state)
                self._transition(PlaybackState.ERROR)
            elif current != PlaybackState.ERROR:
                if state.current_url:
                    self._clear_current_media(state)
                self._transition(PlaybackState.IDLE)
            return
        if player_status.paused_for_cache is True and player_status.paused is not True:
            self._transition(PlaybackState.BUFFERING)
        elif player_status.paused is True:
            self._transition(PlaybackState.PAUSED)
        else:
            self._transition(PlaybackState.PLAYING)

    def _begin_operation(self, state: PlaybackState) -> int:
        with self._lock:
            self._operation_id += 1
            operation_id = self._operation_id
            self._expected_stop = False
            self._recovery_attempts = 0
            self._next_recovery_at = 0.0
            self._stall_started_at = None
        self._transition(state, clear_error=True)
        return operation_id

    def _is_current_operation(self, operation_id: int) -> bool:
        with self._lock:
            return operation_id == self._operation_id

    def _fail(self, error: BaseException) -> None:
        diagnostic = self._diagnostic_for_error(error)
        self._set_diagnostic(diagnostic)
        self._clear_current_media()
        with self._lock:
            self._expected_stop = False
            self._stall_started_at = None
            self._next_recovery_at = 0.0
            self._recovery_attempts = 0
        self._transition(PlaybackState.ERROR)

    def _diagnostic_for_error(self, error: BaseException) -> PlaybackDiagnostic:
        if isinstance(error, MpvPlaybackError):
            result = error.result
            termination = result.termination
            if termination in (PlaybackTermination.NONE, PlaybackTermination.UNKNOWN):
                termination = PlaybackTermination.LOAD_FAILURE
            detail = result.detail or "mpv returned to idle before playback started"
            return PlaybackDiagnostic(
                termination,
                "Falha ao reproduzir.",
                detail,
            )
        if isinstance(error, MediaResolutionError):
            detail = sanitize_diagnostic(
                str(error).strip() or error.__class__.__name__
            )
            return PlaybackDiagnostic(
                PlaybackTermination.RESOLVER_FAILURE,
                "Falha ao reproduzir.",
                detail,
            )
        detail = sanitize_diagnostic(str(error).strip() or error.__class__.__name__)
        return PlaybackDiagnostic(
            PlaybackTermination.LOAD_FAILURE,
            "Falha ao reproduzir: {}".format(detail),
            detail,
        )

    def _set_diagnostic(self, diagnostic: PlaybackDiagnostic) -> None:
        safe_detail = sanitize_diagnostic(diagnostic.technical_detail or "")
        safe = replace(diagnostic, technical_detail=safe_detail or None)
        with self._lock:
            self._last_diagnostic = safe
        self._get_logger().error(
            "%s: %s", safe.termination.value, safe.technical_detail or safe.message
        )

    def _transition(self, state: PlaybackState, clear_error: bool = False) -> None:
        with self._lock:
            if clear_error:
                self._last_diagnostic = None
            changed = state != self._playback_state
            self._playback_state = state
            listeners = tuple(self._listeners) if changed else ()
        for listener in listeners:
            try:
                listener(state)
            except Exception:
                self._get_logger().exception("playback state listener failed")

    def _get_logger(self) -> logging.Logger:
        if self._logger is None:
            self._logger = build_logger()
        return self._logger

    def _clear_current_media(self, state: Optional[ApplicationState] = None) -> None:
        current = state or self.state_store.load()
        if not any(
            (
                current.current_url,
                current.current_title,
                current.current_uploader,
                current.current_is_live is not None,
            )
        ):
            return
        self.state_store.save(
            replace(
                current,
                current_url=None,
                current_title=None,
                current_uploader=None,
                current_is_live=None,
            )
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
