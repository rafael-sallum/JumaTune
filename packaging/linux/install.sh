#!/usr/bin/env bash
set -euo pipefail

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
project_dir="$(cd -- "$script_dir/../.." && pwd)"

if [[ -z "${HOME:-}" || "$HOME" != /* ]]; then
    echo "JumaTune installer: HOME must be set to an absolute path." >&2
    exit 1
fi

data_home="${XDG_DATA_HOME:-$HOME/.local/share}"
bin_dir="$HOME/.local/bin"
app_dir="$data_home/jumatune"
runtimes_dir="$app_dir/runtimes"
desktop_dir="$data_home/applications"
icon_dir="$data_home/icons/hicolor/scalable/apps"
icon_theme_dir="$data_home/icons/hicolor"
launcher_path="$bin_dir/jumatune"
desktop_path="$desktop_dir/jumatune.desktop"
icon_path="$icon_dir/jumatune.svg"
desktop_template="$script_dir/jumatune.desktop"
icon_source="$script_dir/icons/hicolor/scalable/apps/jumatune.svg"

for required_file in "$project_dir/pyproject.toml" "$project_dir/README.md" \
    "$desktop_template" "$icon_source"; do
    if [[ ! -f "$required_file" ]]; then
        echo "JumaTune installer: required source file is missing: $required_file" >&2
        exit 1
    fi
done
if [[ ! -d "$project_dir/src/jumatune" ]]; then
    echo "JumaTune installer: package source directory is missing." >&2
    exit 1
fi

missing=()
for command_name in python3 mpv yt-dlp; do
    if ! command -v "$command_name" >/dev/null 2>&1; then
        missing+=("$command_name")
    fi
done
if command -v python3 >/dev/null 2>&1; then
    if ! python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 8) else 1)' >/dev/null 2>&1; then
        missing+=("Python 3.8 or newer")
    fi
    if ! python3 -m venv --help >/dev/null 2>&1; then
        missing+=("Python venv support")
    fi
    if ! python3 -c '
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk
try:
    gi.require_version("AyatanaAppIndicator3", "0.1")
    from gi.repository import AyatanaAppIndicator3
except (ImportError, ValueError):
    gi.require_version("AppIndicator3", "0.1")
    from gi.repository import AppIndicator3
' >/dev/null 2>&1; then
        missing+=("PyGObject, GTK 3, and Ayatana/AppIndicator bindings")
    fi
fi

if (( ${#missing[@]} > 0 )); then
    echo "JumaTune installer: missing requirements:" >&2
    for requirement in "${missing[@]}"; do
        echo "  - $requirement" >&2
    done
    if [[ -r /etc/os-release ]] && grep -Eiq '(^ID=(ubuntu|debian)$|ID_LIKE=.*debian)' /etc/os-release; then
        echo >&2
        echo "On Ubuntu/Debian, install the applicable packages manually:" >&2
        echo "  sudo apt install python3-venv mpv yt-dlp python3-gi gir1.2-gtk-3.0 gir1.2-ayatanaappindicator3-0.1" >&2
        echo "GNOME may also require: gnome-shell-extension-appindicator" >&2
    else
        echo "Install these components using your distribution's package manager." >&2
    fi
    exit 1
fi

mkdir -p "$data_home" "$bin_dir" "$desktop_dir" "$icon_dir" "$runtimes_dir"
stage_root="$(mktemp -d "$data_home/.jumatune-install.XXXXXX")"
runtime_dir="$(mktemp -d "$runtimes_dir/0.6.0.XXXXXX")"
runtime_name="${runtime_dir##*/}"
runtime_activated=false

cleanup() {
    status=$?
    if [[ "$runtime_activated" == false && -d "$runtime_dir" ]]; then
        rm -rf -- "$runtime_dir"
    fi
    rm -rf -- "$stage_root"
    if [[ "$status" -ne 0 ]]; then
        echo "JumaTune installer: installation failed; the previous runtime was preserved." >&2
    fi
    exit "$status"
}
trap cleanup EXIT

echo "Creating isolated JumaTune runtime..."
build_source="$stage_root/source"
mkdir -p "$build_source/src"
install -m 0644 "$project_dir/pyproject.toml" "$build_source/pyproject.toml"
install -m 0644 "$project_dir/README.md" "$build_source/README.md"
cp -R -- "$project_dir/src/jumatune" "$build_source/src/jumatune"
python3 -m venv --system-site-packages "$runtime_dir/venv"
build_tools_log="$stage_root/build-tools.log"
if ! "$runtime_dir/venv/bin/python" -m pip install --upgrade --no-cache-dir \
    "pip<25.1" "setuptools>=61,<76" "wheel<0.46" \
    "importlib-metadata==8.0.0" >"$build_tools_log" 2>&1; then
    echo "JumaTune installer: could not prepare Python build tooling." >&2
    cat "$build_tools_log" >&2
    exit 1
fi
"$runtime_dir/venv/bin/python" -m pip install --no-build-isolation \
    --no-deps --no-cache-dir "$build_source"
"$runtime_dir/venv/bin/jumatune" --help >/dev/null

case "$launcher_path" in
    *'"'*|*$'\n'*)
        echo "JumaTune installer: installation path cannot be encoded safely in a desktop entry." >&2
        exit 1
        ;;
esac
escaped_launcher=${launcher_path//\\/\\\\}
escaped_launcher=${escaped_launcher//&/\\&}
escaped_launcher=${escaped_launcher//|/\\|}
staged_desktop="$stage_root/jumatune.desktop"
sed "s|@JUMATUNE_EXECUTABLE@|$escaped_launcher|g" "$desktop_template" > "$staged_desktop"
if command -v desktop-file-validate >/dev/null 2>&1; then
    desktop-file-validate "$staged_desktop"
fi
chmod 0644 "$staged_desktop"
install -m 0644 "$icon_source" "$stage_root/jumatune.svg"

temporary_launcher="$bin_dir/.jumatune.$$"
ln -s -- "$app_dir/current/venv/bin/jumatune" "$temporary_launcher"
mv -f -- "$temporary_launcher" "$launcher_path"

temporary_desktop="$desktop_dir/.jumatune.desktop.$$"
install -m 0644 "$staged_desktop" "$temporary_desktop"
mv -f -- "$temporary_desktop" "$desktop_path"

temporary_icon="$icon_dir/.jumatune.svg.$$"
install -m 0644 "$stage_root/jumatune.svg" "$temporary_icon"
mv -f -- "$temporary_icon" "$icon_path"

temporary_uninstaller="$app_dir/.uninstall.sh.$$"
install -m 0755 "$script_dir/uninstall.sh" "$temporary_uninstaller"
mv -f -- "$temporary_uninstaller" "$app_dir/uninstall.sh"

temporary_current="$app_dir/.current.$$"
ln -s -- "runtimes/$runtime_name" "$temporary_current"
mv -Tf -- "$temporary_current" "$app_dir/current"
runtime_activated=true
trap - EXIT
rm -rf -- "$stage_root"

if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    if ! gtk-update-icon-cache -f -t -q "$icon_theme_dir"; then
        echo "Warning: could not update the JumaTune icon cache." >&2
    fi
fi
if command -v update-desktop-database >/dev/null 2>&1; then
    if ! update-desktop-database -q "$desktop_dir"; then
        echo "Warning: could not update the desktop application database." >&2
    fi
fi

while IFS= read -r -d '' old_runtime; do
    if [[ "$old_runtime" != "$runtime_dir" ]]; then
        rm -rf -- "$old_runtime"
    fi
done < <(find "$runtimes_dir" -mindepth 1 -maxdepth 1 -type d -print0)

echo
echo "JumaTune 0.6.0 installed successfully."
echo "  Command: $launcher_path"
echo "  Runtime: $app_dir/current/venv"
echo "  Launcher: $desktop_path"
echo "  Icon: $icon_path"
if [[ ":${PATH:-}:" != *":$bin_dir:"* ]]; then
    echo
    echo "Warning: $bin_dir is not on PATH. Add it in your shell/session configuration,"
    echo "then start a new terminal. The installer did not modify your shell files."
fi
echo
echo "Run 'jumatune doctor' to verify the installation."
