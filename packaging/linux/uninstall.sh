#!/usr/bin/env bash
set -euo pipefail

purge=false
case "${1:-}" in
    "") ;;
    --purge) purge=true ;;
    -h|--help)
        echo "Usage: $0 [--purge]"
        echo "Without --purge, user configuration and library data are preserved."
        exit 0
        ;;
    *)
        echo "Usage: $0 [--purge]" >&2
        exit 2
        ;;
esac
if (( $# > 1 )); then
    echo "Usage: $0 [--purge]" >&2
    exit 2
fi
if [[ -z "${HOME:-}" || "$HOME" != /* ]]; then
    echo "JumaTune uninstaller: HOME must be set to an absolute path." >&2
    exit 1
fi

data_home="${XDG_DATA_HOME:-$HOME/.local/share}"
config_home="${XDG_CONFIG_HOME:-$HOME/.config}"
state_home="${XDG_STATE_HOME:-$HOME/.local/state}"
app_dir="$data_home/jumatune"
config_dir="$config_home/jumatune"
state_dir="$state_home/jumatune"
launcher_path="$HOME/.local/bin/jumatune"
desktop_path="$data_home/applications/jumatune.desktop"
icon_path="$data_home/icons/hicolor/scalable/apps/jumatune.svg"

if [[ "$app_dir" != "$data_home/jumatune" || "$app_dir" == "/" ]]; then
    echo "JumaTune uninstaller: refusing unsafe application path." >&2
    exit 1
fi

rm -f -- "$launcher_path" "$desktop_path" "$icon_path"
rm -rf -- "$app_dir"

if [[ "$purge" == true ]]; then
    if [[ "$config_dir" != "$config_home/jumatune" || "$config_dir" == "/" ]]; then
        echo "JumaTune uninstaller: refusing unsafe configuration path." >&2
        exit 1
    fi
    if [[ "$state_dir" != "$state_home/jumatune" || "$state_dir" == "/" ]]; then
        echo "JumaTune uninstaller: refusing unsafe state path." >&2
        exit 1
    fi
    rm -rf -- "$config_dir" "$state_dir"
    echo "JumaTune removed, including configuration, library data, and logs (--purge)."
else
    echo "JumaTune removed. User data was preserved in: $config_dir"
    echo "Run this script with --purge only if you also want to delete that data."
fi
