# JumaTune

JumaTune is a lightweight Linux audio player designed to play YouTube videos and live streams without keeping a browser open.

The project uses `yt-dlp` to resolve YouTube content and `mpv` as its playback engine.

## Status

JumaTune is currently at version 0.7.0.

Version 0.1 completed the persistent mpv JSON IPC core, version 0.2 added native YouTube resolution, version 0.3 added persisted playback preferences and the GTK/AppIndicator tray, version 0.4 added configurable defaults and the media library, version 0.5 improved live buffering and diagnostics, version 0.6 provided a user-local Linux installation, and version 0.7 makes loading, playback state, recovery, and user feedback reliable.

Available commands include:

* Play.
* Pause.
* Resume.
* Stop.
* Independent player volume.
* Playback speed from 0.50x to 2.00x.
* Playback status.
* Shutdown.
* Replay of the last saved URL.
* Ubuntu system tray controls and native URL dialog.
* Favorites and a configurable MRU recent-history list in the tray.

YouTube videos and live streams can be played directly:

```bash
jumatune start
jumatune play "https://www.youtube.com/watch?v=..."
jumatune play "https://youtu.be/..."
jumatune replay
jumatune volume 30
jumatune speed 1.25
jumatune tray
jumatune config-path
jumatune doctor
```

Direct media URLs remain supported and bypass `yt-dlp`. Both `mpv` and `yt-dlp` must be installed and available on `PATH` for their respective operations.

The `start` and `tray` commands restore the effective volume and speed. With `remember_volume` or `remember_speed` enabled, a value stored in `state.json` wins over the corresponding configured default. With remembering disabled, changes affect only the current mpv session and the configured default is used on the next start.

The tray menu provides dynamic pause/resume, stop, URL entry, favorites, recent history, volume, playback speed, current title/progress, and exit. The ambiguous tray replay item was removed; `jumatune replay` remains available for command-line compatibility. Favorites and recent items use their original URLs and the same `PlaybackService` path as CLI playback. Temporary direct `googlevideo.com` URLs are never stored. Exiting the tray also shuts down the persistent mpv process.

## Playback reliability and feedback

Recorded YouTube videos are the primary supported use case in version 0.7. YouTube live playback remains available on a best-effort, experimental basis: current YouTube HLS manifests can play their initial segments and then return HTTP 403 for later segments, including when opened directly with mpv outside JumaTune. The application can detect the resulting empty-cache stall and reconnect, but cannot guarantee continued live delivery when the upstream segments are rejected.

JumaTune uses explicit application states: `IDLE`, `RESOLVING`, `LOADING`, `PLAYING`, `PAUSED`, `BUFFERING`, `RECOVERING`, and `ERROR`. These rules live in `PlaybackService`, outside GTK, and `jumatune status` exposes the current `playback_state` plus a safe `last_error` when one is available in the current process.

An accepted mpv `loadfile` command is no longer considered successful by itself. JumaTune waits up to 20 seconds for mpv 0.32-compatible `start-file`, `file-loaded`, and `playback-restart` events, and distinguishes timeout, immediate EOF, stop, and mpv/open errors. History and current-media metadata are written only after confirmed playback. The original YouTube page URL remains the persisted identity; signed Googlevideo URLs are neither persisted nor shown in diagnostics.

YouTube resolution first obtains live-status metadata with yt-dlp's default client selection. Confirmed recorded media is then resolved with `youtube:player_client=web_embedded`, avoiding the Android VR signed URLs observed returning HTTP 403 in mpv. If mpv cannot confirm that recorded URL because of a load failure, immediate end, early EOF, or load timeout, JumaTune performs exactly one fresh resolution with yt-dlp's default strategy and tries that new URL once. Identical temporary URLs are not retried. Confirmed live streams and media with unknown live status keep yt-dlp's default client selection and never enter this recorded-only fallback, so HLS detection and live recovery are unchanged. Direct media URLs continue to bypass yt-dlp.

For a confirmed YouTube live, sustained cache pause with an empty cache is treated as a stall after 12 seconds. JumaTune then resolves the original YouTube URL again, preserving the existing HLS profile. Recovery is limited to three consecutive failed attempts with bounded backoff. A recovery confirmed by mpv resets that failure count; a new stall must again remain empty for 12 seconds before another attempt. Momentary buffering does not reconnect, and Stop/Sair cancels pending resolution or recovery.

If an mpv IPC socket exists but refuses connections, a playback operation safely starts one fresh persistent mpv process, restores volume and speed, and retries once. Other mpv command errors do not trigger restart loops.

The tray refreshes immediately on state changes and monitors active playback every two seconds, falling back to its ten-second idle cadence. Recorded media shows elapsed/total time, while live media shows `LIVE` instead of treating mpv's rolling live-window duration as a broadcast duration. The Nova URL dialog is centered, kept visible, starts at 520 pixels wide, focuses the URL field, and uses Enter as the Reproduzir action.

Playback failures are logged with the Python standard library to `${XDG_STATE_HOME:-~/.local/state}/jumatune/jumatune.log`. The log rotates at 256 KiB with two backups and removes temporary signed Googlevideo URLs from diagnostic text. Internal categories include `resolver_failure`, `load_failure`, `load_timeout`, and `mpv_error`, with details such as the `end-file` reason or a missing `playback-restart`; GTK continues to show a concise failure message.

## Configuration and user data

All paths respect `XDG_CONFIG_HOME` and fall back to `~/.config`:

```text
jumatune/config.json     user-editable configuration
jumatune/state.json      dynamic playback state
jumatune/favorites.json  saved favorites
jumatune/history.json    most-recent-first playback history
```

`config.json` is optional. Missing fields use internal defaults and unknown fields are ignored. A complete example is:

```json
{
  "version": 1,
  "history_limit": 20,
  "default_volume": 60,
  "default_speed": 1.0,
  "live_start_segments": 3,
  "live_resume_buffer_seconds": 3,
  "live_cache_seconds": 30,
  "remember_volume": true,
  "remember_speed": true
}
```

`history_limit` accepts 1–100, volume 0–100, `live_start_segments` 1–20, resume buffering 1–30 seconds, live cache 1–300 seconds, and speed one of 0.50, 0.75, 1.00, 1.25, 1.50, 1.75, or 2.00. The live cache must not be smaller than its resume threshold. The internal volume default remains 100 for backward compatibility. Run `jumatune config-path` to display the exact configuration path. Invalid known values or malformed JSON produce a controlled error.

The live settings have distinct meanings:

* `live_start_segments` asks FFmpeg's HLS demuxer to begin that many segments from the end of the available playlist. It applies only when `yt-dlp` identifies both a live and an HLS protocol. Segment durations vary, so this is deliberately not expressed as seconds and does not guarantee an exact live-edge delay.
* `live_resume_buffer_seconds` maps to mpv's `cache-pause-wait`: how much packet cache is requested before starting or resuming after an underrun.
* `live_cache_seconds` maps to `cache-secs`: the desired prefetch limit, still constrained by mpv's byte limits and the segments currently available from the server.

Recorded videos, direct URLs, and unknown live status restore the general 3-second resume/15-second cache profile. A version 0.4 config containing only `live_buffer_seconds: N` remains valid and maps to resume `N`, cache `max(15, N)`, and the default three-segment HLS start.

`jumatune status` reports the explicit playback state, last in-process playback error, original URL, safe title/uploader, live indicator, playback position, and available mpv cache diagnostics. Temporary resolved `googlevideo.com` URLs are intentionally omitted. `demuxer-cache-duration` is an estimate and can be unavailable or inaccurate on some streams.

## Installation

### Linux (Ubuntu/Debian and derivatives)

Version 0.6 provides an official user-local Linux installation. It does not use `sudo pip`, modify the system Python, edit shell startup files, or depend on the repository after installation. Ubuntu/Debian and derivatives are the primary validated target.

Install the system runtime requirements first when they are absent:

```bash
sudo apt install python3-venv mpv yt-dlp python3-gi gir1.2-gtk-3.0 gir1.2-ayatanaappindicator3-0.1
```

Ubuntu GNOME normally also provides an indicator host through `gnome-shell-extension-appindicator`. Package names differ on other distributions; the required components are Python 3.8 or newer with `venv`, mpv, the external `yt-dlp` executable, PyGObject, GTK 3, and either AyatanaAppIndicator3 or AppIndicator3. The installer detects missing components and prints guidance, but never invokes a package manager.

From a release/source directory, run:

```bash
./packaging/linux/install.sh
```

The installer builds a non-editable package in a dedicated virtual environment created with `--system-site-packages`. That flag lets the isolated application see the distribution-provided native GTK bindings without attempting to install PyGObject through pip. On Python 3.8 it also installs compatible pip/setuptools/wheel build tooling inside that private environment; this normally requires access to the Python package index on first installation but does not modify the system Python. It installs:

```text
${XDG_DATA_HOME:-~/.local/share}/jumatune/current/venv
${XDG_DATA_HOME:-~/.local/share}/jumatune/uninstall.sh
~/.local/bin/jumatune
${XDG_DATA_HOME:-~/.local/share}/applications/jumatune.desktop
${XDG_DATA_HOME:-~/.local/share}/icons/hicolor/scalable/apps/jumatune.svg
```

The command path is a stable symbolic link to the private runtime. If `~/.local/bin` is not on `PATH`, the installer reports that condition without modifying `.bashrc`, `.zshrc`, or equivalent files. After the desktop session notices the installed entry, search for **JumaTune** in the application launcher, or run from any directory:

```bash
jumatune --help
jumatune doctor
jumatune status
jumatune tray
```

When available, the installer refreshes the user `hicolor` icon cache and desktop application database after activation. These refreshes are best-effort: unavailable tools or cache failures do not invalidate an otherwise successful installation.

To update or reinstall, run `install.sh` from the newer release. A complete new runtime is built and checked in a staging directory before it replaces the active runtime; a build or desktop-entry validation failure preserves the previous runtime. Configuration, state, favorites, and history live under `${XDG_CONFIG_HOME:-~/.config}/jumatune` and are not part of that replacement.

To uninstall while preserving all user data:

```bash
"${XDG_DATA_HOME:-$HOME/.local/share}/jumatune/uninstall.sh"
```

To explicitly delete configuration, playback state, favorites, and history as well:

```bash
"${XDG_DATA_HOME:-$HOME/.local/share}/jumatune/uninstall.sh" --purge
```

`--purge` is destructive. It removes configuration/library files and the XDG state log. A normal uninstall deliberately keeps them so a later reinstall restores the user's library and preferences and retains diagnostics.

On other Linux distributions the same XDG installation layout is used, but dependency package names and AppIndicator host availability are distribution-specific. Windows and macOS do not yet have official desktop installation support. The playback/configuration core remains independent from the Ubuntu packaging layer.

## Ubuntu tray requirements

The desktop interface uses the distribution-provided GTK 3, PyGObject, and Ayatana AppIndicator bindings. On Ubuntu, install missing bindings manually with:

```bash
sudo apt install python3-gi gir1.2-gtk-3.0 gir1.2-ayatanaappindicator3-0.1
```

The legacy `gir1.2-appindicator3-0.1` namespace is supported as a fallback. Ubuntu GNOME sessions also need an indicator host, normally provided by the default `gnome-shell-extension-appindicator` package. Do not install PyGObject through pip for this project; its native bindings should come from Ubuntu. `mpv` and the `yt-dlp` executable must also be available on `PATH`.

JumaTune defines Favorites, Recent, Volume, and Speed as real GTK child submenus using `set_submenu()`. Some GNOME AppIndicator hosts render exported submenus inline instead of as lateral menus. That presentation and its geometry are controlled by the shell extension; JumaTune does not attempt fragile host-specific positioning workarounds.

## Development installation

Development continues to use a repository-local editable environment, independently from the installed application runtime:

```bash
python3 -m venv --system-site-packages .venv
. .venv/bin/activate
python -m pip install -e .
```

Run the tray from a graphical desktop session:

```bash
jumatune tray
```

The installable desktop-entry template is [packaging/linux/jumatune.desktop](packaging/linux/jumatune.desktop). Its executable placeholder is intentionally resolved by the installer. Validate the installed copy in an isolated test prefix or validate the template syntax with:

```bash
desktop-file-validate packaging/linux/jumatune.desktop
```

Automated packaging tests override `HOME`, `XDG_DATA_HOME`, and `XDG_CONFIG_HOME`; they never install into the developer's real profile. Autostart is not configured.

## Initial platform

Ubuntu Linux.

## Technologies

* Python.
* mpv.
* yt-dlp.
* mpv JSON IPC.
* Linux AppIndicator or equivalent tray integration.

## Project principles

* Lightweight.
* No embedded browser.
* No Electron.
* Native Linux integration.
* Clear separation between playback logic and user interface.

## Development

Development instructions are available in:

```text
AGENTS.md
```

The project background and roadmap are available in:

```text
docs/PROJECT_CONTEXT.md
```

## License

A license has not yet been selected.
