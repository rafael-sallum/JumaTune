"""Persist JumaTune application state in a per-user JSON file."""

import json
import math
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Optional

from .constants import ALLOWED_SPEEDS, DEFAULT_SPEED, DEFAULT_VOLUME


STATE_FORMAT_VERSION = 1


class StateStoreError(RuntimeError):
    """Base class for application-state storage failures."""


class InvalidStateError(StateStoreError):
    """Raised when the persisted state cannot be decoded safely."""


class StateWriteError(StateStoreError):
    """Raised when application state cannot be written atomically."""


@dataclass(frozen=True)
class ApplicationState:
    """Small persisted state needed across separate CLI invocations."""

    last_url: Optional[str] = None
    volume: float = DEFAULT_VOLUME
    speed: float = DEFAULT_SPEED
    current_url: Optional[str] = None
    current_title: Optional[str] = None
    current_uploader: Optional[str] = None
    current_is_live: Optional[bool] = None
    volume_persisted: bool = field(default=False, compare=False, repr=False)
    speed_persisted: bool = field(default=False, compare=False, repr=False)


def default_state_path() -> Path:
    """Return the XDG-compatible per-user state file location."""

    config_home = os.environ.get("XDG_CONFIG_HOME")
    if config_home:
        base_directory = Path(config_home).expanduser()
    else:
        base_directory = Path.home() / ".config"
    return base_directory / "jumatune" / "state.json"


class StateStore:
    """Load and atomically save versioned application state as JSON."""

    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = path or default_state_path()

    def load(self) -> ApplicationState:
        """Load state, returning defaults when the file does not exist."""

        try:
            serialized_state = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return ApplicationState()
        except (OSError, UnicodeError) as error:
            raise StateStoreError(
                "could not read application state {}: {}".format(self.path, error)
            ) from error

        try:
            payload = json.loads(serialized_state)
        except ValueError as error:
            raise InvalidStateError(
                "application state contains invalid JSON: {}".format(self.path)
            ) from error
        return self._decode(payload)

    def save(self, state: ApplicationState) -> None:
        """Save state with a same-directory temporary file and atomic replace."""

        raw_state = {
                "version": STATE_FORMAT_VERSION,
                "last_url": state.last_url,
                "current_url": state.current_url,
                "current_title": state.current_title,
                "current_uploader": state.current_uploader,
                "current_is_live": state.current_is_live,
            }
        if state.volume_persisted or state.volume != DEFAULT_VOLUME:
            raw_state["volume"] = state.volume
        if state.speed_persisted or state.speed != DEFAULT_SPEED:
            raw_state["speed"] = state.speed
        validated_state = self._decode(raw_state)
        payload = {
            "version": STATE_FORMAT_VERSION,
            "last_url": validated_state.last_url,
            "current_url": validated_state.current_url,
            "current_title": validated_state.current_title,
            "current_uploader": validated_state.current_uploader,
            "current_is_live": validated_state.current_is_live,
        }
        if validated_state.volume_persisted:
            payload["volume"] = validated_state.volume
        if validated_state.speed_persisted:
            payload["speed"] = validated_state.speed

        temporary_path = None
        try:
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=str(self.path.parent),
                prefix=".state-",
                suffix=".tmp",
                delete=False,
            ) as temporary_file:
                temporary_path = Path(temporary_file.name)
                os.chmod(temporary_file.name, 0o600)
                json.dump(payload, temporary_file, sort_keys=True)
                temporary_file.write("\n")
                temporary_file.flush()
                os.fsync(temporary_file.fileno())
            os.replace(str(temporary_path), str(self.path))
        except (OSError, UnicodeError) as error:
            if temporary_path is not None:
                try:
                    temporary_path.unlink()
                except FileNotFoundError:
                    pass
                except OSError:
                    pass
            raise StateWriteError(
                "could not write application state {}: {}".format(self.path, error)
            ) from error

    def _decode(self, payload: Any) -> ApplicationState:
        if not isinstance(payload, dict):
            raise InvalidStateError("application state must be a JSON object")

        version = payload.get("version", STATE_FORMAT_VERSION)
        if isinstance(version, bool) or not isinstance(version, int):
            raise InvalidStateError("application state version must be an integer")
        if version != STATE_FORMAT_VERSION:
            raise InvalidStateError(
                "unsupported application state version: {}".format(version)
            )

        last_url = payload.get("last_url")
        self._validate_optional_string(last_url, "last_url")

        current_title = payload.get("current_title")
        self._validate_optional_string(current_title, "current_title")

        current_uploader = payload.get("current_uploader")
        self._validate_optional_string(current_uploader, "current_uploader")

        current_url = payload.get("current_url")
        self._validate_optional_string(current_url, "current_url")

        current_is_live = payload.get("current_is_live")
        if current_is_live is not None and not isinstance(current_is_live, bool):
            raise InvalidStateError(
                "application state current_is_live must be a boolean or null"
            )

        volume_persisted = "volume" in payload and payload.get("volume") is not None
        volume = self._optional_number(payload, "volume")
        if volume is None:
            volume = DEFAULT_VOLUME
        if not 0 <= volume <= 100:
            raise InvalidStateError(
                "application state volume must be between 0 and 100"
            )

        speed_persisted = "speed" in payload and payload.get("speed") is not None
        speed = self._optional_number(payload, "speed")
        if speed is None:
            speed = DEFAULT_SPEED
        if speed not in ALLOWED_SPEEDS:
            raise InvalidStateError("application state contains an unsupported speed")

        return ApplicationState(
            last_url=last_url,
            volume=volume,
            speed=speed,
            current_url=current_url,
            current_title=current_title,
            current_uploader=current_uploader,
            current_is_live=current_is_live,
            volume_persisted=volume_persisted,
            speed_persisted=speed_persisted,
        )

    def _validate_optional_string(self, value: Any, key: str) -> None:
        if value is not None and not isinstance(value, str):
            raise InvalidStateError(
                "application state {} must be a string or null".format(key)
            )

    def _optional_number(
        self, payload: Mapping[str, Any], key: str
    ) -> Optional[float]:
        value = payload.get(key)
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise InvalidStateError(
                "application state {} must be a number".format(key)
            )
        numeric_value = float(value)
        if not math.isfinite(numeric_value):
            raise InvalidStateError(
                "application state {} must be finite".format(key)
            )
        return numeric_value
