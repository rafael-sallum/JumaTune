# JumaTune — Development Instructions

## Project goal

JumaTune is a lightweight Linux audio player that plays YouTube videos, live streams, and playlists without opening a web browser.

The application uses:

* `yt-dlp` to resolve YouTube metadata and media URLs.
* `mpv` as the playback engine.
* mpv JSON IPC for playback control.
* Python for the application code.

Linux and Ubuntu are the initial target platforms.

## Core principles

* Keep the application lightweight.
* Avoid Electron, embedded browsers, or web runtimes.
* Keep the playback engine independent from the graphical interface.
* Use clear separation of responsibilities.
* Prefer simple and maintainable solutions.
* Avoid premature abstractions and unnecessary dependencies.
* Do not implement unrelated features.
* Do not modify the user's system configuration without explicit permission.

## Architecture rules

Organize the source code into clear responsibilities:

* Player control.
* YouTube metadata and stream resolution.
* Configuration and persisted state.
* Linux integration.
* User interface.

The core player logic must not depend directly on the tray interface.

Use mpv JSON IPC for:

* Play.
* Pause.
* Resume.
* Stop.
* Volume.
* Playback status.

The application volume must control mpv volume, not the global Linux system volume.

## Development workflow

Implement the project incrementally.

Before making a significant architectural change:

1. Explain the proposed change.
2. Explain why it is needed.
3. Keep the change limited to the current task.

After implementing a task:

1. Run the relevant tests.
2. Report which files were created or modified.
3. Report any assumptions or limitations.
4. Do not commit changes unless explicitly requested.

## Code quality

* Use Python type hints.
* Use descriptive names.
* Keep functions and classes focused.
* Add docstrings where behavior is not obvious.
* Handle subprocess and socket errors clearly.
* Write tests for logic that does not require a real graphical environment.
* Prefer the Python standard library when practical.

## Current development stage

JumaTune has a command-line core, GTK 3/AppIndicator tray, favorites and recent
history, persisted preferences, live-specific HLS buffering, and a user-local
Linux installer. Version 0.7 adds explicit application playback states,
event-confirmed loading, bounded YouTube-live recovery, stale mpv IPC recovery,
tray progress/feedback, and lightweight diagnostics.

Continue to preserve the existing layer boundaries and Linux installation/runtime
behavior. Do not add playlists, MPRIS, media keys, notifications, cloud sync, new
packaging formats, or other unrelated capabilities unless explicitly requested.
