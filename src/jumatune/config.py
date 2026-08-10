"""Load and validate user-editable JumaTune configuration."""

import math
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Mapping, Optional

from .constants import ALLOWED_SPEEDS, DEFAULT_SPEED, DEFAULT_VOLUME
from .json_storage import JsonStorageError, atomic_write_json, read_json


CONFIG_FORMAT_VERSION = 1


class ConfigStoreError(RuntimeError):
    """Base class for configuration failures."""


class InvalidConfigError(ConfigStoreError):
    """Raised when a known config field is invalid."""


@dataclass(frozen=True)
class ApplicationConfig:
    """Validated user preferences with internal defaults."""

    history_limit: int = 20
    default_volume: float = DEFAULT_VOLUME
    default_speed: float = DEFAULT_SPEED
    live_start_segments: int = 3
    live_resume_buffer_seconds: float = 3.0
    live_cache_seconds: float = 30.0
    remember_volume: bool = True
    remember_speed: bool = True


def default_config_path() -> Path:
    """Return the XDG-compatible user configuration path."""

    base = os.environ.get("XDG_CONFIG_HOME")
    directory = Path(base).expanduser() if base else Path.home() / ".config"
    return directory / "jumatune" / "config.json"


class ConfigStore:
    """Read and optionally write a versioned ``config.json``."""

    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = path or default_config_path()

    def load(self) -> ApplicationConfig:
        try:
            payload = read_json(self.path)
        except JsonStorageError as error:
            raise ConfigStoreError(str(error)) from error
        if payload is None:
            return ApplicationConfig()
        return self._decode(payload)

    def save(self, config: ApplicationConfig) -> None:
        validated = self._decode(asdict(config))
        payload = {"version": CONFIG_FORMAT_VERSION}
        payload.update(asdict(validated))
        try:
            atomic_write_json(self.path, payload, ".config-")
        except JsonStorageError as error:
            raise ConfigStoreError(str(error)) from error

    def _decode(self, payload: Any) -> ApplicationConfig:
        if not isinstance(payload, dict):
            raise InvalidConfigError("application config must be a JSON object")
        version = payload.get("version", CONFIG_FORMAT_VERSION)
        if isinstance(version, bool) or not isinstance(version, int):
            raise InvalidConfigError("config version must be an integer")
        if version != CONFIG_FORMAT_VERSION:
            raise InvalidConfigError("unsupported config version: {}".format(version))

        defaults = ApplicationConfig()
        history_limit = self._integer(payload, "history_limit", defaults.history_limit)
        if not 1 <= history_limit <= 100:
            raise InvalidConfigError("history_limit must be between 1 and 100")
        volume = self._number(payload, "default_volume", defaults.default_volume)
        if not 0 <= volume <= 100:
            raise InvalidConfigError("default_volume must be between 0 and 100")
        speed = self._number(payload, "default_speed", defaults.default_speed)
        if speed not in ALLOWED_SPEEDS:
            raise InvalidConfigError("default_speed is not supported")
        legacy_live_buffer = self._optional_number(payload, "live_buffer_seconds")
        if legacy_live_buffer is not None and not 1 <= legacy_live_buffer <= 30:
            raise InvalidConfigError("live_buffer_seconds must be between 1 and 30")

        live_start_segments = self._integer(
            payload, "live_start_segments", defaults.live_start_segments
        )
        if not 1 <= live_start_segments <= 20:
            raise InvalidConfigError("live_start_segments must be between 1 and 20")

        resume_default = (
            legacy_live_buffer
            if legacy_live_buffer is not None
            else defaults.live_resume_buffer_seconds
        )
        live_resume_buffer = self._number(
            payload, "live_resume_buffer_seconds", resume_default
        )
        if not 1 <= live_resume_buffer <= 30:
            raise InvalidConfigError(
                "live_resume_buffer_seconds must be between 1 and 30"
            )

        cache_default = (
            max(15.0, legacy_live_buffer)
            if legacy_live_buffer is not None
            else defaults.live_cache_seconds
        )
        live_cache = self._number(payload, "live_cache_seconds", cache_default)
        if not 1 <= live_cache <= 300:
            raise InvalidConfigError("live_cache_seconds must be between 1 and 300")
        if live_cache < live_resume_buffer:
            raise InvalidConfigError(
                "live_cache_seconds must be at least live_resume_buffer_seconds"
            )
        return ApplicationConfig(
            history_limit=history_limit,
            default_volume=volume,
            default_speed=speed,
            live_start_segments=live_start_segments,
            live_resume_buffer_seconds=live_resume_buffer,
            live_cache_seconds=live_cache,
            remember_volume=self._boolean(
                payload, "remember_volume", defaults.remember_volume
            ),
            remember_speed=self._boolean(
                payload, "remember_speed", defaults.remember_speed
            ),
        )

    def _integer(self, payload: Mapping[str, Any], key: str, default: int) -> int:
        value = payload.get(key, default)
        if isinstance(value, bool) or not isinstance(value, int):
            raise InvalidConfigError("{} must be an integer".format(key))
        return value

    def _number(self, payload: Mapping[str, Any], key: str, default: float) -> float:
        value = payload.get(key, default)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise InvalidConfigError("{} must be a number".format(key))
        result = float(value)
        if not math.isfinite(result):
            raise InvalidConfigError("{} must be finite".format(key))
        return result

    def _optional_number(
        self, payload: Mapping[str, Any], key: str
    ) -> Optional[float]:
        if key not in payload:
            return None
        return self._number(payload, key, 0.0)

    def _boolean(self, payload: Mapping[str, Any], key: str, default: bool) -> bool:
        value = payload.get(key, default)
        if not isinstance(value, bool):
            raise InvalidConfigError("{} must be a boolean".format(key))
        return value
