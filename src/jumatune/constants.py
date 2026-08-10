"""Application-wide defaults and supported playback values."""

from typing import Tuple


DEFAULT_VOLUME = 100.0
DEFAULT_SPEED = 1.0
ALLOWED_SPEEDS: Tuple[float, ...] = (0.50, 0.75, 1.00, 1.25, 1.50, 1.75, 2.00)
DEFAULT_CACHE_PAUSE_WAIT = 3.0
DEFAULT_CACHE_SECONDS = 15.0
