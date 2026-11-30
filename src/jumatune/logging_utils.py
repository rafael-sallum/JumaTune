"""Small XDG-compatible diagnostic log helpers."""

import logging
import os
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Optional


_TEMPORARY_URL = re.compile(
    r"https?://(?:[^\s/'\"]+\.)?googlevideo\.com/[^\s'\"]*", re.IGNORECASE
)


def default_log_path() -> Path:
    """Return the user-state log path without creating it."""

    state_home = os.environ.get("XDG_STATE_HOME")
    base = Path(state_home).expanduser() if state_home else Path.home() / ".local/state"
    return base / "jumatune" / "jumatune.log"


def sanitize_diagnostic(message: str) -> str:
    """Remove temporary signed media URLs from diagnostic text."""

    return _TEMPORARY_URL.sub("<temporary media URL>", message)


def build_logger(path: Optional[Path] = None) -> logging.Logger:
    """Build a compact rotating file logger, falling back to a null logger."""

    log_path = path or default_log_path()
    logger = logging.getLogger("jumatune.playback.{}".format(log_path))
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    logger.propagate = False
    try:
        log_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            str(log_path), maxBytes=256 * 1024, backupCount=2, encoding="utf-8"
        )
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(message)s")
        )
        logger.addHandler(handler)
    except OSError:
        logger.addHandler(logging.NullHandler())
    return logger


__all__ = ["build_logger", "default_log_path", "sanitize_diagnostic"]
