# JumaTune

JumaTune is a lightweight Linux audio player designed to play YouTube videos and live streams without keeping a browser open.

The project uses `yt-dlp` to resolve YouTube content and `mpv` as its playback engine.

## Status

JumaTune is currently at version 0.5.0.

Version 0.1 completed the persistent mpv JSON IPC core, version 0.2 added native YouTube resolution, version 0.3 added persisted playback preferences and the GTK/AppIndicator tray, version 0.4 added configurable defaults and the media library, and version 0.5 separates HLS live margin, cache capacity, and resume buffering while improving playback diagnostics.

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
```

Direct media URLs remain supported and bypass `yt-dlp`. Both `mpv` and `yt-dlp` must be installed and available on `PATH` for their respective operations.

The `start` and `tray` commands restore the effective volume and speed. With `remember_volume` or `remember_speed` enabled, a value stored in `state.json` wins over the corresponding configured default. With remembering disabled, changes affect only the current mpv session and the configured default is used on the next start.

The tray menu provides replay, dynamic pause/resume, stop, URL entry, favorites, recent history, volume, playback speed, current title, and exit. Favorites and recent items use their original URLs and the same `PlaybackService` path as CLI playback. Temporary direct `googlevideo.com` URLs are never stored. Exiting the tray also shuts down the persistent mpv process.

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

`jumatune status` reports the original URL, safe title/uploader, live indicator, playback position, and available mpv cache diagnostics. Temporary resolved `googlevideo.com` URLs are intentionally omitted. `demuxer-cache-duration` is an estimate and can be unavailable or inaccurate on some streams.

## Ubuntu tray requirements

The desktop interface uses the distribution-provided GTK 3, PyGObject, and Ayatana AppIndicator bindings. On Ubuntu, install missing bindings manually with:

```bash
sudo apt install python3-gi gir1.2-gtk-3.0 gir1.2-ayatanaappindicator3-0.1
```

The legacy `gir1.2-appindicator3-0.1` namespace is supported as a fallback. Ubuntu GNOME sessions also need an indicator host, normally provided by the default `gnome-shell-extension-appindicator` package. Do not install PyGObject through pip for this project; its native bindings should come from Ubuntu. `mpv` and the `yt-dlp` executable must also be available on `PATH`.

JumaTune defines Favorites, Recent, Volume, and Speed as real GTK child submenus using `set_submenu()`. Some GNOME AppIndicator hosts render exported submenus inline instead of as lateral menus. That presentation and its geometry are controlled by the shell extension; JumaTune does not attempt fragile host-specific positioning workarounds.

Create the development environment with access to those system bindings:

```bash
python3 -m venv --system-site-packages .venv
. .venv/bin/activate
python -m pip install -e .
```

Run the tray from a graphical desktop session:

```bash
jumatune tray
```

The repository includes [packaging/jumatune.desktop](packaging/jumatune.desktop) as a development desktop-entry template. Validate and test it manually after ensuring `jumatune` is on the graphical session's `PATH`:

```bash
desktop-file-validate packaging/jumatune.desktop
mkdir -p ~/.local/share/applications
cp packaging/jumatune.desktop ~/.local/share/applications/jumatune.desktop
gtk-launch jumatune
```

Copying the template is an explicit development step; JumaTune does not install it or configure autostart automatically.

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
