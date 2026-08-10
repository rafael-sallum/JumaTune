# JumaTune

JumaTune is a lightweight Linux audio player designed to play YouTube videos and live streams without keeping a browser open.

The project uses `yt-dlp` to resolve YouTube content and `mpv` as its playback engine.

## Status

JumaTune is currently at version 0.4.0.

Version 0.1 completed the persistent mpv JSON IPC core, version 0.2 added native YouTube resolution, version 0.3 added persisted playback preferences and the GTK/AppIndicator tray, and version 0.4 adds configurable defaults, favorites, recent history, and live-specific buffering.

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
  "live_buffer_seconds": 5,
  "remember_volume": true,
  "remember_speed": true
}
```

`history_limit` accepts 1–100, volume 0–100, live buffering 1–30 seconds, and speed one of 0.50, 0.75, 1.00, 1.25, 1.50, 1.75, or 2.00. The internal volume default remains 100 for backward compatibility. Run `jumatune config-path` to display the exact configuration path. Invalid known values or malformed JSON produce a controlled error.

For a detected YouTube live stream, `live_buffer_seconds` changes mpv's runtime `cache-pause-wait` and ensures `cache-secs` is at least that large. Recorded videos, direct URLs, and unknown live status use the general 3-second/15-second cache settings. On mpv 0.32 this is a packet-cache startup threshold, not a precise guarantee that playback remains exactly N seconds behind the live edge.

## Ubuntu tray requirements

The desktop interface uses the distribution-provided GTK 3, PyGObject, and Ayatana AppIndicator bindings. On Ubuntu, install missing bindings manually with:

```bash
sudo apt install python3-gi gir1.2-gtk-3.0 gir1.2-ayatanaappindicator3-0.1
```

The legacy `gir1.2-appindicator3-0.1` namespace is supported as a fallback. Ubuntu GNOME sessions also need an indicator host, normally provided by the default `gnome-shell-extension-appindicator` package. Do not install PyGObject through pip for this project; its native bindings should come from Ubuntu. `mpv` and the `yt-dlp` executable must also be available on `PATH`.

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
