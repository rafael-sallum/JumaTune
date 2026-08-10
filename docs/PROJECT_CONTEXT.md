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

### Later versions

* Display a tray icon.
* Ask for a YouTube URL.
* Show the current title.
* Maintain simple favorites.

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

## Persisted state

Version 0.3-A stores a small, versioned JSON document under `${XDG_CONFIG_HOME}/jumatune/state.json`, or `~/.config/jumatune/state.json` when `XDG_CONFIG_HOME` is unset. Missing fields receive defaults of volume 100 and speed 1.00.

State writes use a temporary file in the same directory followed by an atomic replace. Invalid JSON or unsupported values produce a controlled error instead of silently replacing user data. Direct temporary `googlevideo.com` URLs are not saved; the original URL supplied to `play` is retained after mpv accepts the playback command.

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

`PlaybackService` coordinates original URL resolution, playback, and persistence. `StateStore` owns JSON storage, while `MpvController` remains responsible only for mpv process and IPC control. The public project version remains 0.2.0 until the broader version 0.3 work is complete.

This milestone does not implement the system tray or any graphical integration.
