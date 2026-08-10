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

## Persisted state

Version 0.3-A stores a small, versioned JSON document under `${XDG_CONFIG_HOME}/jumatune/state.json`, or `~/.config/jumatune/state.json` when `XDG_CONFIG_HOME` is unset. Missing fields receive defaults of volume 100 and speed 1.00.

State writes use a temporary file in the same directory followed by an atomic replace. Invalid JSON or unsupported values produce a controlled error instead of silently replacing user data. Direct temporary `googlevideo.com` URLs are not saved; the original URL supplied to `play` is retained after mpv accepts the playback command.

Version 0.3-B adds optional current title and uploader fields. `PlaybackService` obtains them from `YouTubeResolver` and persists them after mpv accepts playback. This lets separate CLI and tray processes share display metadata without coupling either the resolver or state store to GTK.

Version 0.4 also persists the current original URL for favorite eligibility. Preference fields record whether they were explicitly saved, allowing `config.json` defaults to apply when no remembered value exists. If `remember_volume` or `remember_speed` is false, changes affect the current mpv process but do not overwrite the previous state value; startup uses the configured default until remembering is enabled again.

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

The tray delegates playback workflows to `PlaybackService` and direct pause/resume/stop/status operations to `MpvController`. `TrayController` reads display preferences through `StateStore`; the GTK adapter itself does not execute yt-dlp or access files. The included `packaging/jumatune.desktop` is a development template only and is never copied into the user's profile automatically.

Version 0.3.0 does not include playlists, favorites, MPRIS, multimedia keys, notifications, reconnection, packaging, or autostart.

## Version 0.4.0

Version 0.4.0 adds optional JSON configuration, favorites, recent history, and live-specific cache adjustment. The tray remains a GTK/AppIndicator adapter: menu actions call `PlaybackService` and `LibraryService`, while file access stays outside GTK. Selecting a favorite or recent item enters the normal playback flow and is recorded as the new most-recent item only after successful playback.

This version does not add playlists, a queue, repeat/shuffle, MPRIS, multimedia keys, automatic reconnection, autostart, packaging, cloud synchronization, or a graphical configuration editor.
