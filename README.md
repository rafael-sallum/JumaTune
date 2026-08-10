# JumaTune

JumaTune is a lightweight Linux audio player designed to play YouTube videos and live streams without keeping a browser open.

The project uses `yt-dlp` to resolve YouTube content and `mpv` as its playback engine.

## Status

JumaTune is currently at version 0.2.0.

Version 0.1 completed the Python command-line core that controls a persistent mpv process through JSON IPC. Version 0.2 adds native YouTube URL resolution through the system `yt-dlp` executable.

Available commands include:

* Play.
* Pause.
* Resume.
* Stop.
* Independent player volume.
* Playback status.
* Shutdown.

YouTube videos and live streams can be played directly:

```bash
jumatune start
jumatune play "https://www.youtube.com/watch?v=..."
jumatune play "https://youtu.be/..."
```

Direct media URLs remain supported and bypass `yt-dlp`. Both `mpv` and `yt-dlp` must be installed and available on `PATH` for their respective operations.

A Linux system tray interface will be added after the playback core is stable.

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
