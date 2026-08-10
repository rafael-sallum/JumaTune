"""Persist JumaTune application state in a per-user JSON file."""

import json
import math
import os
import tempfile
from dataclasses import dataclass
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

        validated_state = self._decode(
            {
                "version": STATE_FORMAT_VERSION,
                "last_url": state.last_url,
                "volume": state.volume,
                "speed": state.speed,
            }
        )
        payload = {
            "version": STATE_FORMAT_VERSION,
            "last_url": validated_state.last_url,
            "volume": validated_state.volume,
            "speed": validated_state.speed,
        }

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
        if last_url is not None and not isinstance(last_url, str):
            raise InvalidStateError(
                "application state last_url must be a string or null"
            )

        volume = self._number(payload, "volume", DEFAULT_VOLUME)
        if not 0 <= volume <= 100:
            raise InvalidStateError(
                "application state volume must be between 0 and 100"
            )

        speed = self._number(payload, "speed", DEFAULT_SPEED)
        if speed not in ALLOWED_SPEEDS:
            raise InvalidStateError("application state contains an unsupported speed")

        return ApplicationState(last_url=last_url, volume=volume, speed=speed)

    def _number(
        self, payload: Mapping[str, Any], key: str, default: float
    ) -> float:
        value = payload.get(key, default)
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
