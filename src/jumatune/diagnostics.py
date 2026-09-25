"""Installation diagnostics without imposing desktop imports on the CLI."""

import platform
import shutil
import subprocess
import sys
from dataclasses import dataclass
from typing import List, Optional, Sequence

from . import __version__
from .config import ConfigStore, ConfigStoreError
from .logging_utils import default_log_path
from .player import default_socket_path


@dataclass(frozen=True)
class DiagnosticCheck:
    """One human-readable dependency or path check."""

    name: str
    ok: bool
    detail: str
    required: bool = True


def _command_version(executable: str, arguments: Sequence[str]) -> Optional[str]:
    path = shutil.which(executable)
    if path is None:
        return None
    try:
        result = subprocess.run(
            [path] + list(arguments),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            universal_newlines=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    first_line = result.stdout.strip().splitlines()
    return first_line[0] if first_line else path


def _desktop_checks() -> List[DiagnosticCheck]:
    """Import native desktop bindings only when diagnostics explicitly request it."""

    try:
        import gi
    except ImportError:
        return [
            DiagnosticCheck("PyGObject", False, "missing Python gi bindings"),
            DiagnosticCheck("GTK 3", False, "not checked because gi is missing"),
            DiagnosticCheck(
                "AppIndicator", False, "not checked because gi is missing"
            ),
        ]

    checks = [DiagnosticCheck("PyGObject", True, "gi import succeeded")]
    repository = gi.Repository.get_default()
    try:
        repository.require("Gtk", "3.0", 0)
        checks.append(
            DiagnosticCheck("GTK 3", True, repository.get_version("Gtk"))
        )
    except Exception as error:
        checks.append(DiagnosticCheck("GTK 3", False, str(error)))

    indicator_name = None
    try:
        repository.require("AyatanaAppIndicator3", "0.1", 0)
        indicator_name = "AyatanaAppIndicator3"
    except Exception:
        try:
            repository.require("AppIndicator3", "0.1", 0)
            indicator_name = "AppIndicator3"
        except Exception:
            pass
    checks.append(
        DiagnosticCheck(
            "AppIndicator",
            indicator_name is not None,
            indicator_name or "AyatanaAppIndicator3/AppIndicator3 unavailable",
        )
    )
    return checks


def collect_diagnostics() -> List[DiagnosticCheck]:
    """Collect installation checks without starting mpv or requiring a display."""

    python_ok = sys.version_info >= (3, 8)
    checks = [
        DiagnosticCheck("Python", python_ok, platform.python_version()),
    ]
    mpv_version = _command_version("mpv", ["--version"])
    checks.append(
        DiagnosticCheck("mpv", mpv_version is not None, mpv_version or "not found")
    )
    ytdlp_version = _command_version("yt-dlp", ["--version"])
    checks.append(
        DiagnosticCheck("yt-dlp", ytdlp_version is not None, ytdlp_version or "not found")
    )
    checks.extend(_desktop_checks())

    config_store = ConfigStore()
    try:
        config_store.load()
        checks.append(DiagnosticCheck("Config", True, str(config_store.path)))
    except ConfigStoreError as error:
        checks.append(DiagnosticCheck("Config", False, str(error)))
    checks.append(
        DiagnosticCheck("mpv IPC", True, str(default_socket_path()), required=False)
    )
    checks.append(
        DiagnosticCheck("Playback log", True, str(default_log_path()), required=False)
    )
    return checks


def format_diagnostics(checks: Sequence[DiagnosticCheck]) -> str:
    """Format checks for terminal troubleshooting."""

    lines = ["JumaTune {}".format(__version__)]
    for check in checks:
        marker = "OK" if check.ok else "MISSING"
        lines.append("{:<14} {:<7} {}".format(check.name, marker, check.detail))
    return "\n".join(lines)


def run_doctor() -> int:
    """Print diagnostics and fail when a required dependency is unavailable."""

    checks = collect_diagnostics()
    print(format_diagnostics(checks))
    return 0 if all(check.ok or not check.required for check in checks) else 1
