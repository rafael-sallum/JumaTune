"""Control a persistent mpv process through its JSON IPC socket."""

import errno
import itertools
import json
import os
import socket
import stat
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Sequence

from .constants import ALLOWED_SPEEDS, DEFAULT_CACHE_PAUSE_WAIT, DEFAULT_CACHE_SECONDS
from .playback import PlaybackLoadResult, PlaybackTermination


class MpvError(RuntimeError):
    """Base class for mpv control failures."""


class MpvAlreadyRunningError(MpvError):
    """Raised when trying to start an mpv instance that is already available."""


class MpvNotRunningError(MpvError):
    """Raised when no mpv IPC server is available."""


class MpvStartError(MpvError):
    """Raised when the mpv process cannot be started."""


class MpvConnectionError(MpvError):
    """Raised when communication with the mpv socket fails."""


class MpvProtocolError(MpvError):
    """Raised when mpv sends an invalid or incomplete JSON IPC response."""


class MpvCommandError(MpvError):
    """Raised when mpv rejects a JSON IPC command."""

    def __init__(self, command: Sequence[Any], error: str) -> None:
        super().__init__("mpv rejected command {!r}: {}".format(list(command), error))
        self.command = list(command)
        self.error = error


class MpvPlaybackError(MpvError):
    """Raised when mpv accepts ``loadfile`` but playback is not confirmed."""

    def __init__(self, result: PlaybackLoadResult) -> None:
        messages = {
            PlaybackTermination.TIMEOUT: "mpv timed out while loading the media",
            PlaybackTermination.LOAD_FAILURE: "mpv could not open the media",
            PlaybackTermination.MPV_ERROR: "mpv stopped because of a playback error",
            PlaybackTermination.IMMEDIATE_END: "the media ended before playback started",
            PlaybackTermination.EOF: "the media ended before playback could be confirmed",
            PlaybackTermination.STOP: "media loading was stopped",
            PlaybackTermination.QUIT: "mpv exited while loading the media",
        }
        message = messages.get(result.termination, "mpv did not start playback")
        if result.detail:
            message = "{} ({})".format(message, result.detail)
        super().__init__(message)
        self.result = result


@dataclass(frozen=True)
class PlaybackStatus:
    """Basic state exposed by mpv for the current playback session."""

    running: bool
    paused: Optional[bool] = None
    idle: Optional[bool] = None
    volume: Optional[float] = None
    media_url: Optional[str] = None
    media_title: Optional[str] = None
    position: Optional[float] = None
    duration: Optional[float] = None
    speed: Optional[float] = None
    cache_pause_wait: Optional[float] = None
    cache_seconds: Optional[float] = None
    cache_duration: Optional[float] = None
    paused_for_cache: Optional[bool] = None
    cache_buffering_state: Optional[float] = None


ProcessFactory = Callable[..., subprocess.Popen]
SocketFactory = Callable[..., socket.socket]


def default_socket_path() -> Path:
    """Return a stable, per-user socket path for separate CLI invocations."""

    runtime_directory = os.environ.get("XDG_RUNTIME_DIR")
    if runtime_directory:
        base_directory = Path(runtime_directory)
    else:
        base_directory = Path(tempfile.gettempdir()) / "jumatune-{}".format(os.getuid())
    return base_directory / "jumatune" / "mpv.sock"


class MpvController:
    """Start and control one persistent mpv instance using JSON IPC."""

    _UNAVAILABLE_PROPERTY_ERRORS = {"property unavailable", "property not found"}

    def __init__(
        self,
        socket_path: Optional[Path] = None,
        mpv_executable: str = "mpv",
        connection_timeout: float = 2.0,
        startup_timeout: float = 5.0,
        load_timeout: float = 20.0,
        process_factory: ProcessFactory = subprocess.Popen,
        socket_factory: SocketFactory = socket.socket,
    ) -> None:
        self.socket_path = socket_path or default_socket_path()
        self.mpv_executable = mpv_executable
        self.connection_timeout = connection_timeout
        self.startup_timeout = startup_timeout
        self.load_timeout = load_timeout
        self._process_factory = process_factory
        self._socket_factory = socket_factory
        self._request_ids = itertools.count(1)

    def start(self) -> int:
        """Start a detached mpv process and wait until its IPC socket responds."""

        if self.is_running():
            raise MpvAlreadyRunningError(
                "mpv is already running at {}".format(self.socket_path)
            )

        self._prepare_socket_directory()
        self._remove_stale_socket()
        command = [
            self.mpv_executable,
            "--no-video",
            "--idle=yes",
            "--no-terminal",
            "--cache=yes",
            "--cache-pause=yes",
            "--cache-pause-initial=yes",
            "--cache-pause-wait={:g}".format(DEFAULT_CACHE_PAUSE_WAIT),
            "--cache-secs={:g}".format(DEFAULT_CACHE_SECONDS),
            "--input-ipc-server={}".format(self.socket_path),
        ]
        try:
            process = self._process_factory(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except FileNotFoundError as error:
            raise MpvStartError(
                "mpv executable was not found: {}".format(self.mpv_executable)
            ) from error
        except OSError as error:
            raise MpvStartError("could not start mpv: {}".format(error)) from error

        deadline = time.monotonic() + self.startup_timeout
        while time.monotonic() < deadline:
            return_code = process.poll()
            if return_code is not None:
                raise MpvStartError(
                    "mpv exited before IPC became available (exit code {})".format(
                        return_code
                    )
                )
            if self.is_running():
                return process.pid
            time.sleep(0.05)

        try:
            process.terminate()
        except OSError:
            pass
        raise MpvStartError(
            "mpv did not create a responsive IPC socket within {:.1f} seconds".format(
                self.startup_timeout
            )
        )

    def is_running(self) -> bool:
        """Return whether a process is accepting connections on the IPC socket."""

        if not self.socket_path.exists():
            return False
        try:
            connection = self._connect()
        except (MpvConnectionError, MpvNotRunningError):
            return False
        connection.close()
        return True

    def recover_stale_socket(self) -> bool:
        """Replace an unusable IPC socket with one fresh persistent mpv process."""

        if not self.socket_path.exists() or self.is_running():
            return False
        if not self.socket_path.is_socket():
            return False
        self.start()
        return True

    def send_command(self, command: Sequence[Any]) -> Any:
        """Send one JSON IPC command and return the response data field."""

        if not command:
            raise ValueError("command must not be empty")

        request_id = next(self._request_ids)
        payload = json.dumps(
            {"command": list(command), "request_id": request_id},
            separators=(",", ":"),
        ).encode("utf-8") + b"\n"

        connection = self._connect()
        try:
            connection.sendall(payload)
            return self._read_response(connection, request_id, command)
        except MpvError:
            raise
        except OSError as error:
            raise MpvConnectionError(
                "communication with mpv failed: {}".format(error)
            ) from error
        finally:
            connection.close()

    def play(
        self, media_url: str, hls_start_segments: Optional[int] = None
    ) -> PlaybackLoadResult:
        """Replace the current item and wait until mpv actually starts playback."""

        if not media_url.strip():
            raise ValueError("media URL must not be empty")
        command = ["loadfile", media_url, "replace"]
        if hls_start_segments is not None:
            if (
                isinstance(hls_start_segments, bool)
                or not isinstance(hls_start_segments, int)
                or hls_start_segments < 1
            ):
                raise ValueError("HLS start segments must be a positive integer")
            command.append(
                "demuxer-lavf-o=live_start_index=-{}".format(hls_start_segments)
            )
        result = self._send_load_and_confirm(command)
        if not result.loaded:
            raise MpvPlaybackError(result)
        return result

    def _send_load_and_confirm(self, command: Sequence[Any]) -> PlaybackLoadResult:
        """Observe mpv events until the requested item starts, ends, or times out."""

        request_id = next(self._request_ids)
        payload = json.dumps(
            {"command": list(command), "request_id": request_id},
            separators=(",", ":"),
        ).encode("utf-8") + b"\n"
        connection = self._connect()
        deadline = time.monotonic() + self.load_timeout
        buffer = b""
        acknowledged = False
        start_seen = False
        file_loaded = False
        playback_restarted = False
        end_result: Optional[PlaybackLoadResult] = None
        try:
            connection.sendall(payload)
            while time.monotonic() < deadline:
                remaining = max(0.01, deadline - time.monotonic())
                connection.settimeout(min(self.connection_timeout, remaining))
                try:
                    chunk = connection.recv(65536)
                except socket.timeout:
                    continue
                if not chunk:
                    raise MpvProtocolError(
                        "mpv closed the connection while loading media"
                    )
                buffer += chunk
                while b"\n" in buffer:
                    raw_message, buffer = buffer.split(b"\n", 1)
                    if not raw_message:
                        continue
                    message = self._decode_message(raw_message)
                    if message.get("request_id") == request_id:
                        error_name = message.get("error")
                        if error_name != "success":
                            raise MpvCommandError(
                                command, str(error_name or "unknown error")
                            )
                        acknowledged = True
                        if playback_restarted:
                            return PlaybackLoadResult(
                                loaded=True,
                                file_loaded=file_loaded,
                                playback_started=True,
                            )
                        if end_result is not None:
                            return end_result
                        continue
                    event = message.get("event")
                    if event == "start-file":
                        start_seen = True
                    elif event == "file-loaded" and start_seen:
                        file_loaded = True
                    elif event == "playback-restart" and (start_seen or file_loaded):
                        playback_restarted = True
                        if acknowledged:
                            return PlaybackLoadResult(
                                loaded=True,
                                file_loaded=file_loaded,
                                playback_started=True,
                            )
                    elif event == "end-file" and start_seen:
                        end_result = PlaybackLoadResult.from_end_file(
                            message, file_loaded
                        )
                        if acknowledged:
                            return end_result
            detail = (
                "playback-restart was not observed"
                if acknowledged
                else "loadfile acknowledgement was not observed"
            )
            return PlaybackLoadResult(
                loaded=False,
                termination=PlaybackTermination.TIMEOUT,
                detail=detail,
                file_loaded=file_loaded,
            )
        except MpvError:
            raise
        except OSError as error:
            raise MpvConnectionError(
                "communication with mpv failed while loading media: {}".format(error)
            ) from error
        finally:
            connection.close()

    def pause(self) -> None:
        """Pause playback."""

        self.send_command(["set_property", "pause", True])

    def resume(self) -> None:
        """Resume playback."""

        self.send_command(["set_property", "pause", False])

    def stop(self) -> None:
        """Stop the current item while keeping mpv alive."""

        self.send_command(["stop"])

    def set_volume(self, value: float) -> None:
        """Set mpv's own volume in the inclusive range from 0 to 100."""

        if not 0 <= value <= 100:
            raise ValueError("volume must be between 0 and 100")
        self.send_command(["set_property", "volume", value])

    def set_speed(self, value: float) -> None:
        """Set playback speed to one of JumaTune's supported values."""

        if isinstance(value, bool) or value not in ALLOWED_SPEEDS:
            allowed_values = ", ".join("{:.2f}".format(item) for item in ALLOWED_SPEEDS)
            raise ValueError("speed must be one of: {}".format(allowed_values))
        self.send_command(["set_property", "speed", value])

    def configure_buffering(self, pause_wait: float, cache_seconds: float) -> None:
        """Adjust mpv 0.32-compatible cache properties for the next load."""

        if pause_wait < 0 or cache_seconds < 0:
            raise ValueError("buffer values must not be negative")
        self.send_command(["set_property", "cache-pause-wait", pause_wait])
        self.send_command(["set_property", "cache-secs", cache_seconds])

    def get_status(self) -> PlaybackStatus:
        """Read a compact snapshot of player and current-media state."""

        if not self.is_running():
            return PlaybackStatus(running=False)

        return PlaybackStatus(
            running=True,
            paused=self._get_optional_property("pause"),
            idle=self._get_optional_property("idle-active"),
            volume=self._get_optional_property("volume"),
            speed=self._get_optional_property("speed"),
            media_url=self._get_optional_property("path"),
            media_title=self._get_optional_property("media-title"),
            position=self._get_optional_property("time-pos"),
            duration=self._get_optional_property("duration"),
            cache_pause_wait=self._get_optional_property("cache-pause-wait"),
            cache_seconds=self._get_optional_property("cache-secs"),
            cache_duration=self._get_optional_property("demuxer-cache-duration"),
            paused_for_cache=self._get_optional_property("paused-for-cache"),
            cache_buffering_state=self._get_optional_property(
                "cache-buffering-state"
            ),
        )

    def shutdown(self) -> None:
        """Stop mpv or safely discard an unresponsive stale IPC socket."""

        socket_identity = self._shutdown_socket_identity()
        if socket_identity is None:
            return
        try:
            self.send_command(["quit"])
        except MpvNotRunningError:
            return
        except MpvConnectionError as error:
            cause = error.__cause__
            if not isinstance(cause, OSError) or cause.errno != errno.ECONNREFUSED:
                raise
        self._remove_shutdown_socket(socket_identity)

    def listen_events(
        self, handler: Callable[[Dict[str, Any]], None], stop_event: Any
    ) -> None:
        """Forward mpv events on one connection until cancellation or disconnect."""

        connection = self._connect()
        buffer = b""
        try:
            connection.settimeout(1.0)
            while not stop_event.is_set():
                try:
                    chunk = connection.recv(65536)
                except socket.timeout:
                    continue
                if not chunk:
                    raise MpvConnectionError("mpv event connection was closed")
                buffer += chunk
                while b"\n" in buffer:
                    raw_message, buffer = buffer.split(b"\n", 1)
                    if not raw_message:
                        continue
                    message = self._decode_message(raw_message)
                    if "event" in message:
                        handler(message)
        finally:
            connection.close()

    def _get_optional_property(self, name: str) -> Any:
        try:
            return self.send_command(["get_property", name])
        except MpvCommandError as error:
            if error.error.lower() in self._UNAVAILABLE_PROPERTY_ERRORS:
                return None
            raise

    def _connect(self) -> socket.socket:
        connection = self._socket_factory(socket.AF_UNIX, socket.SOCK_STREAM)
        connection.settimeout(self.connection_timeout)
        try:
            connection.connect(str(self.socket_path))
        except OSError as error:
            connection.close()
            if not self.socket_path.exists():
                raise MpvNotRunningError(
                    "mpv is not running; use 'jumatune start' first"
                ) from error
            raise MpvConnectionError(
                "could not connect to mpv at {}: {}".format(self.socket_path, error)
            ) from error
        return connection

    def _read_response(
        self,
        connection: socket.socket,
        request_id: int,
        command: Sequence[Any],
    ) -> Any:
        buffer = b""
        while True:
            try:
                chunk = connection.recv(65536)
            except socket.timeout as error:
                raise MpvConnectionError("timed out waiting for mpv response") from error
            if not chunk:
                raise MpvProtocolError("mpv closed the connection without a response")
            buffer += chunk
            while b"\n" in buffer:
                raw_message, buffer = buffer.split(b"\n", 1)
                if not raw_message:
                    continue
                message = self._decode_message(raw_message)
                if message.get("request_id") != request_id:
                    continue
                error_name = message.get("error")
                if error_name != "success":
                    raise MpvCommandError(command, str(error_name or "unknown error"))
                return message.get("data")

    def _decode_message(self, raw_message: bytes) -> Dict[str, Any]:
        try:
            message = json.loads(raw_message.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as error:
            raise MpvProtocolError("mpv returned invalid JSON") from error
        if not isinstance(message, dict):
            raise MpvProtocolError("mpv returned a non-object JSON message")
        return message

    def _prepare_socket_directory(self) -> None:
        try:
            self.socket_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        except OSError as error:
            raise MpvStartError(
                "could not create IPC directory {}: {}".format(
                    self.socket_path.parent, error
                )
            ) from error

    def _remove_stale_socket(self) -> None:
        if not self.socket_path.exists():
            return
        if not self.socket_path.is_socket():
            raise MpvStartError(
                "refusing to remove non-socket path {}".format(self.socket_path)
            )
        try:
            self.socket_path.unlink()
        except OSError as error:
            raise MpvStartError(
                "could not remove stale IPC socket {}: {}".format(
                    self.socket_path, error
                )
            ) from error

    def _shutdown_socket_identity(self) -> Optional[Sequence[int]]:
        try:
            socket_stat = self.socket_path.lstat()
        except FileNotFoundError:
            return None
        except OSError as error:
            raise MpvConnectionError(
                "could not inspect mpv IPC socket {}: {}".format(
                    self.socket_path, error
                )
            ) from error
        if not stat.S_ISSOCK(socket_stat.st_mode):
            return None
        return (socket_stat.st_dev, socket_stat.st_ino)

    def _remove_shutdown_socket(self, expected_identity: Sequence[int]) -> None:
        try:
            current_stat = self.socket_path.lstat()
        except FileNotFoundError:
            return
        except OSError as error:
            raise MpvConnectionError(
                "could not inspect mpv IPC socket {}: {}".format(
                    self.socket_path, error
                )
            ) from error
        current_identity = (current_stat.st_dev, current_stat.st_ino)
        if (
            not stat.S_ISSOCK(current_stat.st_mode)
            or current_identity != tuple(expected_identity)
        ):
            return
        try:
            self.socket_path.unlink()
        except FileNotFoundError:
            return
        except OSError as error:
            raise MpvConnectionError(
                "could not remove stale IPC socket {}: {}".format(
                    self.socket_path, error
                )
            ) from error
