"""Application-level playback states and compact mpv load results."""

from dataclasses import dataclass
from enum import Enum
from typing import Any, Mapping, Optional


class PlaybackState(str, Enum):
    """Transient state of the application playback workflow."""

    IDLE = "idle"
    RESOLVING = "resolving"
    LOADING = "loading"
    PLAYING = "playing"
    PAUSED = "paused"
    BUFFERING = "buffering"
    RECOVERING = "recovering"
    ERROR = "error"


class PlaybackTermination(str, Enum):
    """Reason mpv ended or failed to start an item."""

    NONE = "none"
    EOF = "eof"
    STOP = "stop"
    QUIT = "quit"
    LOAD_FAILURE = "load_failure"
    RESOLVER_FAILURE = "resolver_failure"
    MPV_ERROR = "mpv_error"
    IMMEDIATE_END = "immediate_end"
    TIMEOUT = "load_timeout"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class PlaybackLoadResult:
    """Result of accepting and then confirming an mpv ``loadfile`` command."""

    loaded: bool
    termination: PlaybackTermination = PlaybackTermination.NONE
    detail: Optional[str] = None
    file_loaded: bool = False
    playback_started: bool = False

    @classmethod
    def from_end_file(
        cls, event: Mapping[str, Any], file_loaded: bool
    ) -> "PlaybackLoadResult":
        reason = str(event.get("reason") or "unknown").lower()
        error = event.get("file_error", event.get("error"))
        if reason == "eof":
            termination = (
                PlaybackTermination.IMMEDIATE_END
                if not file_loaded
                else PlaybackTermination.EOF
            )
        elif reason == "stop":
            termination = PlaybackTermination.STOP
        elif reason == "quit":
            termination = PlaybackTermination.QUIT
        elif reason == "error":
            termination = PlaybackTermination.LOAD_FAILURE
        else:
            termination = PlaybackTermination.LOAD_FAILURE
        detail = "end-file reason={}".format(reason)
        if error not in (None, "success"):
            detail = "{}; file_error={}".format(detail, error)
        return cls(
            loaded=False,
            termination=termination,
            detail=detail,
            file_loaded=file_loaded,
        )


@dataclass(frozen=True)
class PlaybackDiagnostic:
    """Safe application diagnostic suitable for status and user interfaces."""

    termination: PlaybackTermination
    message: str
    technical_detail: Optional[str] = None


__all__ = [
    "PlaybackDiagnostic",
    "PlaybackLoadResult",
    "PlaybackState",
    "PlaybackTermination",
]
