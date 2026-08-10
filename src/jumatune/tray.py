"""Desktop-tray behavior independent from GTK and AppIndicator APIs."""

from dataclasses import dataclass
from typing import Any, Callable, Optional, Tuple

from .application import (
    PlaybackService,
    PlaybackServiceError,
    is_temporary_googlevideo_url,
)
from .config import ConfigStoreError
from .library import FavoriteItem, HistoryItem, LibraryService, LibraryStoreError
from .player import MpvController, MpvError, PlaybackStatus
from .resolver import MediaResolutionError
from .state import ApplicationState, StateStore, StateStoreError


VOLUME_CHOICES: Tuple[float, ...] = tuple(float(value) for value in range(10, 101, 10))


class TrayActionError(RuntimeError):
    """Raised for invalid actions in the current playback state."""


class TrayDependencyError(RuntimeError):
    """Raised when desktop bindings or a graphical session are unavailable."""


@dataclass(frozen=True)
class TrayViewState:
    """Toolkit-independent values needed to render the tray menu."""

    status_label: str
    pause_label: str
    pause_enabled: bool
    stop_enabled: bool
    replay_enabled: bool
    volume: float
    speed: float
    favorite_enabled: bool = False
    remove_favorite_enabled: bool = False
    favorites: Tuple[FavoriteItem, ...] = ()
    recent_items: Tuple[HistoryItem, ...] = ()


ErrorReporter = Callable[[str], None]
QuitHandler = Callable[[], None]
Action = Callable[[], Any]

_EXPECTED_ACTION_ERRORS = (
    MediaResolutionError,
    MpvError,
    PlaybackServiceError,
    StateStoreError,
    ConfigStoreError,
    LibraryStoreError,
    TrayActionError,
    ValueError,
)


def pause_action_label(status: PlaybackStatus) -> str:
    """Return the single pause/resume menu label for a player status."""

    return "Retomar" if status.paused else "Pausar"


def format_status_label(status: PlaybackStatus, state: ApplicationState) -> str:
    """Build a user-facing media label without exposing temporary stream URLs."""

    if not status.running or status.idle is True:
        return "Nada tocando"

    title = state.current_title
    uploader = state.current_uploader
    if not title and not is_temporary_googlevideo_url(status.media_url or ""):
        title = status.media_title

    if title and uploader:
        label = "{} — {}".format(uploader, title)
    elif title:
        label = title
    else:
        label = "Reproduzindo"

    if status.paused:
        return "{} (Pausado)".format(label)
    return label


class TrayController:
    """Coordinate tray actions while keeping all GTK details outside the core."""

    def __init__(
        self,
        controller: MpvController,
        playback_service: PlaybackService,
        state_store: StateStore,
        error_reporter: ErrorReporter,
        quit_handler: QuitHandler,
        library_service: Optional[LibraryService] = None,
    ) -> None:
        self.controller = controller
        self.playback_service = playback_service
        self.state_store = state_store
        self.error_reporter = error_reporter
        self.quit_handler = quit_handler
        self.library_service = library_service

    def startup(self) -> bool:
        """Ensure mpv is ready without terminating the tray on expected errors."""

        return self._run_action(self.playback_service.ensure_started)

    def snapshot(self, report_errors: bool = True) -> Optional[TrayViewState]:
        """Read a consistent-enough menu snapshot from persisted and mpv state."""

        try:
            state = self.state_store.load()
            status = self.controller.get_status()
            preferences = self.playback_service.preferences()
            preference_volume = getattr(preferences, "volume", state.volume)
            preference_speed = getattr(preferences, "speed", state.speed)
            if not isinstance(preference_volume, (int, float)):
                preference_volume = state.volume
            if not isinstance(preference_speed, (int, float)):
                preference_speed = state.speed
            favorites = tuple(self.library_service.favorites()) if self.library_service else ()
            recent_items = tuple(self.library_service.history()) if self.library_service else ()
        except _EXPECTED_ACTION_ERRORS as error:
            if report_errors:
                self._report_error(error)
            return None

        media_active = status.running and status.idle is not True
        current_url = state.current_url if media_active else None
        current_is_favorite = bool(
            current_url and any(item.url == current_url for item in favorites)
        )
        return TrayViewState(
            status_label=format_status_label(status, state),
            pause_label=pause_action_label(status),
            pause_enabled=media_active,
            stop_enabled=media_active,
            replay_enabled=bool(state.last_url),
            volume=float(preference_volume),
            speed=float(preference_speed),
            favorite_enabled=bool(current_url) and not current_is_favorite,
            remove_favorite_enabled=current_is_favorite,
            favorites=favorites,
            recent_items=recent_items,
        )

    def play_url(self, url: str) -> bool:
        """Play a non-empty URL through the existing application service."""

        normalized_url = url.strip()
        if not normalized_url:
            self.error_reporter("Informe uma URL para reproduzir.")
            return False
        return self._run_action(lambda: self.playback_service.play(normalized_url))

    def replay(self) -> bool:
        """Replay through PlaybackService so resolution is never duplicated."""

        return self._run_action(self.playback_service.replay)

    def toggle_pause(self) -> bool:
        """Pause or resume according to the current mpv status."""

        def action() -> None:
            status = self.controller.get_status()
            if not status.running or status.idle is True:
                raise TrayActionError("Nenhuma mídia está tocando.")
            if status.paused:
                self.controller.resume()
            else:
                self.controller.pause()

        return self._run_action(action)

    def stop(self) -> bool:
        """Stop current media while leaving mpv and persisted replay state alive."""

        return self._run_action(self.controller.stop)

    def select_volume(self, value: float) -> bool:
        """Apply a menu volume through PlaybackService."""

        return self._run_action(lambda: self.playback_service.set_volume(value))

    def select_speed(self, value: float) -> bool:
        """Apply a menu speed through PlaybackService validation and persistence."""

        return self._run_action(lambda: self.playback_service.set_speed(value))

    def add_current_favorite(self) -> bool:
        """Add the identifiable current media through LibraryService."""

        def action() -> None:
            if self.library_service is None:
                raise TrayActionError("Biblioteca indisponível.")
            state = self.state_store.load()
            status = self.controller.get_status()
            if not state.current_url or not status.running or status.idle is True:
                raise TrayActionError("Nenhuma mídia identificável está tocando.")
            title = state.current_title or status.media_title or state.current_url
            self.library_service.add_favorite(
                state.current_url, title, state.current_uploader
            )

        return self._run_action(action)

    def remove_current_favorite(self) -> bool:
        def action() -> None:
            if self.library_service is None:
                raise TrayActionError("Biblioteca indisponível.")
            state = self.state_store.load()
            if not state.current_url or not self.library_service.remove_favorite(
                state.current_url
            ):
                raise TrayActionError("A mídia atual não está nos favoritos.")

        return self._run_action(action)

    def play_favorite(self, item: FavoriteItem) -> bool:
        return self._run_action(lambda: self.playback_service.play(item.url))

    def play_recent(self, item: HistoryItem) -> bool:
        return self._run_action(lambda: self.playback_service.play(item.url))

    def clear_history(self) -> bool:
        if self.library_service is None:
            self.error_reporter("Biblioteca indisponível.")
            return False
        return self._run_action(self.library_service.clear_history)

    def shutdown(self) -> bool:
        """Attempt to stop mpv, then always terminate the tray loop."""

        succeeded = True
        try:
            if self.controller.is_running():
                self.controller.shutdown()
        except _EXPECTED_ACTION_ERRORS as error:
            succeeded = False
            self._report_error(error)
        finally:
            self.quit_handler()
        return succeeded

    def _run_action(self, action: Action) -> bool:
        try:
            action()
        except _EXPECTED_ACTION_ERRORS as error:
            self._report_error(error)
            return False
        return True

    def _report_error(self, error: BaseException) -> None:
        message = str(error).strip() or error.__class__.__name__
        self.error_reporter(message)


__all__ = [
    "TrayActionError",
    "TrayController",
    "TrayDependencyError",
    "TrayViewState",
    "VOLUME_CHOICES",
    "format_status_label",
    "pause_action_label",
]
