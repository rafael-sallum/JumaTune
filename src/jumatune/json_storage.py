"""Shared, low-level helpers for small atomic JSON files."""

import json
import os
import tempfile
from pathlib import Path
from typing import Any, Optional


class JsonStorageError(RuntimeError):
    """Raised when a JSON file cannot be read or atomically replaced."""


class InvalidJsonError(JsonStorageError):
    """Raised when a JSON file contains invalid JSON."""


def read_json(path: Path) -> Optional[Any]:
    """Read JSON, returning ``None`` when the file does not exist."""

    try:
        serialized = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeError) as error:
        raise JsonStorageError("could not read {}: {}".format(path, error)) from error
    try:
        return json.loads(serialized)
    except ValueError as error:
        raise InvalidJsonError("{} contains invalid JSON".format(path)) from error


def atomic_write_json(path: Path, payload: Any, prefix: str) -> None:
    """Write JSON through a same-directory temporary file and atomic replace."""

    temporary_path = None
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=str(path.parent),
            prefix=prefix,
            suffix=".tmp",
            delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
            os.chmod(temporary_file.name, 0o600)
            json.dump(payload, temporary_file, indent=2, sort_keys=True)
            temporary_file.write("\n")
            temporary_file.flush()
            os.fsync(temporary_file.fileno())
        os.replace(str(temporary_path), str(path))
    except (OSError, UnicodeError, TypeError, ValueError) as error:
        if temporary_path is not None:
            try:
                temporary_path.unlink()
            except OSError:
                pass
        raise JsonStorageError("could not write {}: {}".format(path, error)) from error
