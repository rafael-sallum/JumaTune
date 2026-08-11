# JumaTune — Project Context

## Origin

JumaTune started as a small shell script created to listen to YouTube content without keeping a browser or terminal window open.

The original use case was listening to YouTube live streams, especially channels such as Lofi Girl, while working on Ubuntu.

The existing solution uses:

1. `yt-dlp` to obtain the direct audio stream URL.
2. `mpv` to reproduce the audio without rendering video.
3. A shell script launched through a `.desktop` file.
4. Zenity to ask the user for a YouTube URL.
5. A PID file to stop the current mpv process when the application icon is clicked again.

The prototype works, but it has limited controls.

## Problem to solve

The current prototype can:

* Ask for a URL.
* Start audio playback.
* Stop playback when launched again.
* Run without leaving a terminal window open.

However, it cannot:

* Pause and resume playback.
* Remember and replay the last URL.
* Control player volume independently from system volume.
* Show the current title or channel.
* Maintain favorites.
* Control playlists.
* Reconnect to interrupted live streams.
* Expose a system tray menu.

JumaTune will evolve this prototype into a small Linux desktop application.

## Initial target

The initial target is Ubuntu Linux.

The architecture should keep the core reasonably independent from the desktop environment, allowing future support for other Linux environments.

Cross-platform support for Windows or macOS is not an initial requirement.

## Technology decisions

### Python

Python will be used for the application because it provides simple integration with:

* Processes.
* Unix sockets.
* JSON.
* Linux desktop APIs.
* mpv.
* yt-dlp.

### mpv

mpv remains responsible for playback.

JumaTune must not implement its own audio decoder.

The application will start a persistent mpv process using an IPC socket similar to:

```bash
mpv \
  --no-video \
  --idle=yes \
  --input-ipc-server=/tmp/jumatune-mpv.sock
```

JumaTune will send JSON commands through that socket.

Example pause command:

```json
{"command": ["set_property", "pause", true]}
```

Example resume command:

```json
{"command": ["set_property", "pause", false]}
```

Example volume command:

```json
{"command": ["set_property", "volume", 30]}
```

### yt-dlp

yt-dlp will be responsible for:

* Resolving YouTube media URLs.
* Reading video and live-stream metadata.
* Reading playlist metadata.
* Obtaining title, channel, thumbnail, and live status.

Native yt-dlp integration was added in version 0.2. It runs the system executable as a subprocess, selects `bestaudio/best`, and does not download media files.

## Planned capabilities

### Version 0.1 (completed)

* Start and manage mpv.
* Play a media URL.
* Pause playback.
* Resume playback.
* Stop playback.
* Set player volume.
* Read basic playback status.
* Shut down mpv.

### Version 0.2

* Accept standard `youtube.com` and short `youtu.be` video URLs.
* Resolve recorded videos and live streams through the system `yt-dlp` executable.
* Prefer audio with a `bestaudio/best` fallback without downloading files.
* Read title, channel/uploader, thumbnail, live status, and original URL when available.
* Preserve direct media URL playback without invoking yt-dlp.

### Version 0.3-A (internal milestone)

* Control playback speed with the fixed values 0.50, 0.75, 1.00, 1.25, 1.50, 1.75, and 2.00.
* Persist the preferred volume, preferred speed, and last original media URL.
* Replay the last saved URL through the same resolution and playback workflow.
* Restore volume and speed when starting the persistent mpv process.
* Improve initial network buffering while remaining compatible with mpv 0.32.0.
* Prepare reusable state and service layers for a future tray interface without implementing that interface.

### Version 0.3-B / Version 0.3.0

* Run a GTK 3 system tray interface with `jumatune tray`.
* Integrate with Ayatana AppIndicator on Ubuntu, with legacy AppIndicator fallback.
* Reuse `PlaybackService` for replay, URL playback, volume, speed, and startup.
* Offer dynamic pause/resume, stop, replay, URL entry, volume, speed, and exit actions.
* Show the current title/uploader without exposing temporary Googlevideo URLs.
* Reuse an existing mpv process or start one and restore persisted preferences.
* Shut down mpv when the user exits the tray.
* Provide a development `.desktop` template without installing it automatically.

### Version 0.4.0

* Load validated, user-editable defaults from an optional `config.json`.
* Keep configuration, dynamic state, favorites, and history in separate XDG-compatible JSON files.
* Maintain deduplicated favorites and a configurable most-recent-first history.
* Expose favorites and recent playback in the existing tray without duplicating media resolution.
* Apply a configurable, more conservative cache threshold to streams identified as live by `YouTubeResolver`.

### Version 0.5.0

* Separate HLS start margin, cache prefetch, and underrun resume threshold.
* Use an HLS segment offset only when `yt-dlp` confirms the selected live protocol.
* Restore the normal cache profile after live playback.
* Expose safe original media metadata and mpv cache diagnostics through `jumatune status`.
* Preserve hierarchical GTK submenus and document host-controlled GNOME rendering.

### Version 0.6.0

* Install JumaTune for one Linux user without modifying the system Python.
* Provide a command on `~/.local/bin` that works independently of the source checkout.
* Install a desktop launcher and replaceable JumaTune icon in XDG data directories.
* Reuse distribution-provided PyGObject/GTK/AppIndicator bindings from an isolated application virtualenv.
* Support safe reinstall/update, conservative uninstall, and explicit data purge.
* Diagnose command-line and desktop runtime dependencies with `jumatune doctor`.

### Later versions

* Playlist queue.
* Previous and next track.
* Shuffle and repeat.
* Automatic live-stream reconnection.
* MPRIS integration.
* Multimedia keyboard controls.
* Notifications with thumbnail.
* Start automatically with Linux.
* Debian package.
* Support for additional Linux desktop environments.

## Buffering

The current prototype may briefly stutter when starting a live stream because playback begins before enough content is buffered.

The internal v0.3-A milestone enables this mpv 0.32.0-compatible subset:

```text
--cache=yes
--cache-pause=yes
--cache-pause-initial=yes
--cache-pause-wait=3
--cache-secs=15
```

These options were confirmed both in the installed mpv 0.32.0 `--list-options` output and in the official documentation for that release. Initial playback waits for a small packet buffer, and later underruns also wait for three seconds of buffered media when possible.

`--demuxer-readahead-secs` is not set because `--cache-secs` overrides it while the cache is active. Buffer limits can still cause mpv to resume earlier, and buffering behavior varies by stream.

Version 0.4 sets the mpv 0.32 properties `cache-pause-wait` and `cache-secs` through JSON IPC immediately before loading each item. A resolver result with `is_live=true` uses `live_buffer_seconds`; recorded content, direct URLs, and unknown live status reset the general values of 3 and 15 seconds. The persistent mpv process therefore does not need to restart between media types.

`cache-pause-wait` measures the desired packet cache before starting or resuming. It does not set or guarantee an exact distance from the live edge, and mpv may resume early because of cache limits or end-of-stream conditions. The v0.4 behavior is consequently a stability-oriented approximation compatible with mpv 0.32.0.

Version 0.5 separates these concepts. `live_resume_buffer_seconds` controls `cache-pause-wait`, while `live_cache_seconds` controls the desired `cache-secs` prefetch limit. The defaults are 3 and 30 seconds, respectively, so an underrun does not require refilling the entire larger cache before resuming. mpv can still resume before the threshold if the demuxer reaches another limit.

For HLS, the FFmpeg/libavformat version used by the target mpv exposes `live_start_index`, whose negative values select a segment relative to the end of the available live playlist. JumaTune passes `live_start_index=-live_start_segments` as a file-local `loadfile` option only when `YouTubeResolver` reports both `is_live=true` and protocol `m3u8` or `m3u8_native`. The default is three segments, matching FFmpeg 4.2's own default. This is a segment margin, not an exact number of seconds; segment duration and playlist windows vary.

The documented mpv `--start=-N` seek is not used. Although it is relative to a reported file end, mpv 0.32 does not provide a robust guarantee for a moving HLS/DVR window. Non-HLS live streams therefore receive only the live cache profile. Recorded videos, direct URLs, and unknown live status restore the normal 3-second resume and 15-second cache values.

## Persisted state

Version 0.3-A stores a small, versioned JSON document under `${XDG_CONFIG_HOME}/jumatune/state.json`, or `~/.config/jumatune/state.json` when `XDG_CONFIG_HOME` is unset. Missing fields receive defaults of volume 100 and speed 1.00.

State writes use a temporary file in the same directory followed by an atomic replace. Invalid JSON or unsupported values produce a controlled error instead of silently replacing user data. Direct temporary `googlevideo.com` URLs are not saved; the original URL supplied to `play` is retained after mpv accepts the playback command.

Version 0.3-B adds optional current title and uploader fields. `PlaybackService` obtains them from `YouTubeResolver` and persists them after mpv accepts playback. This lets separate CLI and tray processes share display metadata without coupling either the resolver or state store to GTK.

Version 0.4 also persists the current original URL for favorite eligibility. Preference fields record whether they were explicitly saved, allowing `config.json` defaults to apply when no remembered value exists. If `remember_volume` or `remember_speed` is false, changes affect the current mpv process but do not overwrite the previous state value; startup uses the configured default until remembering is enabled again.

Version 0.5 persists the resolver's current live indicator alongside the original URL and display metadata. `PlaybackService.status()` combines this safe state with mpv diagnostics including cache thresholds, estimated cache duration, buffering percentage, and whether playback is paused for cache. It never returns a temporary resolved Googlevideo URL through the normal CLI status.

## Configuration and library storage

Version 0.4 uses these independent files under `${XDG_CONFIG_HOME}/jumatune`, falling back to `~/.config/jumatune`:

* `config.json`: optional user choices such as history size, defaults, remember flags, and live buffering.
* `state.json`: dynamic last/current media metadata and remembered playback preferences.
* `favorites.json`: versioned favorite items containing original URL, title, and uploader.
* `history.json`: versioned MRU history containing original URL, title, and uploader.

`ConfigStore`, `FavoritesStore`, and `HistoryStore` validate known data, tolerate unknown fields, create directories automatically, and replace files atomically. `LibraryService` owns favorite deduplication and history MRU/limit rules. `PlaybackService` records history only after mpv accepts playback, reusing metadata from the single resolver call. No store accepts temporary Googlevideo URLs.

## Linux tray integration

Version 0.3.0 uses GTK 3 through PyGObject and prefers the `AyatanaAppIndicator3` introspection namespace, falling back to `AppIndicator3`. These native bindings are system dependencies rather than Python package dependencies. On Ubuntu they are provided by `python3-gi`, `gir1.2-gtk-3.0`, and `gir1.2-ayatanaappindicator3-0.1`. GNOME sessions need an indicator host such as Ubuntu's `gnome-shell-extension-appindicator`.

`TrayController` contains toolkit-independent menu decisions and action handling. `GtkTrayApplication` renders the AppIndicator menu and native dialogs. The GTK bindings are imported only when `jumatune tray` runs, so headless CLI commands retain their existing behavior.

The menu refreshes after its own actions, when shown, and every ten seconds. YouTube resolution and replay run outside the GTK main thread. Errors from user-initiated tray actions are shown in GTK dialogs.

Favorites, Recent, Volume, and Speed are attached with GTK 3 `set_submenu()`, so the application exports a stable hierarchical main menu. Ayatana/AppIndicator hosts can choose how to render that hierarchy. In particular, the GNOME Shell AppIndicator extension may expand submenus inline; the application cannot force lateral geometry through the AppIndicator protocol and intentionally avoids shell-specific hacks.

## Linux installation integration

Version 0.6 keeps installation policy under `packaging/linux` rather than in the playback core. The user installer creates a private virtual environment under a versioned `${XDG_DATA_HOME:-~/.local/share}/jumatune/runtimes` directory, installs the Python package non-editably, and activates it through an atomic `current` symlink. The stable `~/.local/bin/jumatune` command resolves through `current`; the desktop entry and scalable icon are installed in the corresponding XDG data directories.

The application virtualenv is created with `--system-site-packages`. This is a deliberate boundary: ordinary Python application code remains isolated, while native GI bindings supplied and maintained by the Linux distribution remain visible. PyGObject is not added as a pip dependency. Compatible pip/setuptools/wheel build tooling is installed only inside the private runtime because Ubuntu's Python 3.8 bootstrap tooling predates PEP 621 metadata. GTK and AppIndicator continue to be imported only by the tray adapter or explicit diagnostics, so playback CLI commands remain headless-compatible.

The installer checks Python 3.8+, `venv`, mpv, yt-dlp, PyGObject, GTK 3, and AyatanaAppIndicator3/AppIndicator3 before changing the installed runtime. On recognized Debian-family systems it may print an `apt` suggestion, but it never invokes the package manager. Other distributions receive component-level guidance because package names cannot be assumed.

Updates build a new venv directly at its final, unique runtime path because virtualenv shebangs contain absolute paths and a completed environment must not be moved. Only after the new console command and staged desktop entry pass validation does an atomic `current` symlink switch activate it; failure before activation leaves the prior target unchanged. Obsolete runtimes are removed after activation. Desktop entry and icon files are staged and replaced individually. The installer never reads or writes `${XDG_CONFIG_HOME:-~/.config}/jumatune`, so all v0.5 configuration and library data survive installation and updates.

The installed desktop entry keeps the `Exec` path quoted but writes `TryExec` as an unquoted absolute path for reliable GIO/GNOME discovery. After activation, the installer refreshes the user `hicolor` cache with `gtk-update-icon-cache -f -t -q` and the applications database with `update-desktop-database -q` when those tools exist. Both operations are best-effort and use paths derived from `XDG_DATA_HOME`.

The installed `uninstall.sh` removes the private runtime, command link, desktop entry, and icon. Its default behavior preserves the configuration directory. Only the explicit `--purge` option removes configuration, state, favorites, and history. Automated installation tests set temporary `HOME`, `XDG_DATA_HOME`, and `XDG_CONFIG_HOME` values and do not touch the real profile.

## Reconnection

Direct YouTube media URLs may expire.

When automatic reconnection is implemented, JumaTune should execute yt-dlp again instead of indefinitely reusing an old direct media URL.

Reconnection must have limits and backoff intervals to avoid infinite retry loops.

## First milestone

The first milestone, version 0.1, completed the playback core.

It should provide a Python command-line interface with operations conceptually similar to:

```bash
jumatune start
jumatune play MEDIA_URL
jumatune pause
jumatune resume
jumatune stop
jumatune volume 30
jumatune status
jumatune shutdown
```

For that milestone:

* The URL may be a direct media URL.
* YouTube URL resolution is not required.
* A graphical interface is not required.
* A system tray is not required.
* Favorites are not required.
* Persistent settings are not required.
* Packaging is not required.

The goal is to prove that Python can reliably control a persistent mpv process through JSON IPC.

## Second milestone

Version 0.2 adds native resolution of individual YouTube video and live-stream URLs. The CLI resolves recognized YouTube hosts through `yt-dlp` and sends the resulting direct stream URL to the existing `MpvController`. Direct media URLs continue to bypass the resolver.

This milestone does not add playlists, persistence, a tray interface, MPRIS, automatic reconnection, a graphical interface, or advanced buffering.

## Version 0.3-A internal milestone

Version 0.3-A adds the player and application state needed before tray work: fixed playback-speed choices, persistent volume and speed preferences, replay of the last original URL, and initial buffering settings supported by mpv 0.32.0.

`PlaybackService` coordinates original URL resolution, playback, and persistence. `StateStore` owns JSON storage, while `MpvController` remains responsible only for mpv process and IPC control.

This milestone does not implement the system tray or any graphical integration.

## Version 0.3-B and public version 0.3.0

Version 0.3-B completes the basic version 0.3 desktop experience with a minimal Ubuntu-focused AppIndicator menu. The `jumatune tray` command ensures mpv is available, restores preferences, starts the indicator, and remains active until the user exits.

The tray delegates playback workflows to `PlaybackService` and direct pause/resume/stop/status operations to `MpvController`. `TrayController` reads display preferences through `StateStore`; the GTK adapter itself does not execute yt-dlp or access files. Version 0.3 initially included a development-only desktop-entry template; version 0.6 supersedes it with the installable template under `packaging/linux`.

Version 0.3.0 does not include playlists, favorites, MPRIS, multimedia keys, notifications, reconnection, packaging, or autostart.

## Version 0.4.0

Version 0.4.0 adds optional JSON configuration, favorites, recent history, and live-specific cache adjustment. The tray remains a GTK/AppIndicator adapter: menu actions call `PlaybackService` and `LibraryService`, while file access stays outside GTK. Selecting a favorite or recent item enters the normal playback flow and is recorded as the new most-recent item only after successful playback.

This version does not add playlists, a queue, repeat/shuffle, MPRIS, multimedia keys, automatic reconnection, autostart, packaging, cloud synchronization, or a graphical configuration editor.

## Version 0.5.0

Version 0.5.0 stabilizes live playback without treating the rebuffer threshold as live-edge delay. New configurations use `live_start_segments`, `live_resume_buffer_seconds`, and `live_cache_seconds`. A version 0.4 `live_buffer_seconds` field remains accepted: when the new fields are absent, it maps to the old resume value and to `max(15, value)` for cache size.

The normal status output now favors original URL and resolver metadata and includes useful cache diagnostics supported by mpv 0.32.0. This release does not add automatic reconnection, exact wall-clock live-edge tracking, or GNOME Shell-specific menu rendering code.

## Version 0.6.0

Version 0.6.0 turns the existing application into a user-installable Linux desktop program without changing playback behavior. `packaging/linux/install.sh` creates and validates a self-contained user runtime, installs the launcher integration, and leaves the development `.venv` unrelated to the installed application. Re-running it from a newer source release updates the runtime while preserving user data.

The `jumatune doctor` command reports the package version, Python, mpv, yt-dlp, GTK/PyGObject/AppIndicator availability, configuration path, and mpv IPC path. Its native desktop imports are lazy and therefore do not make non-tray commands depend on GTK.

This release provides source-based user installation for Linux, primarily validated for Ubuntu/Debian derivatives. It is not a `.deb`, Flatpak, autostart mechanism, or Windows/macOS installer, and it adds no playback features.
