# JumaTune

JumaTune is a lightweight Linux audio player designed to play YouTube videos, live streams, and playlists without keeping a browser open.

The project uses `yt-dlp` to resolve YouTube content and `mpv` as its playback engine.

## Status

JumaTune is currently in the initial development stage.

The first milestone is a Python command-line core capable of controlling mpv through its JSON IPC interface.

Planned controls include:

* Play.
* Pause.
* Resume.
* Stop.
* Independent player volume.
* Playback status.

A Linux system tray interface will be added after the playback core is stable.

## Initial platform

Ubuntu Linux.

## Planned technologies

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
