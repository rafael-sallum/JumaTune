"""Command-line interface for the JumaTune playback core."""

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Callable, Optional, Sequence

from .application import PlaybackService, PlaybackServiceError
from .config import ConfigStore, ConfigStoreError
from .library import FavoritesStore, HistoryStore, LibraryService, LibraryStoreError
from .player import MpvController, MpvError
from .resolver import MediaResolutionError, YouTubeResolver
from .state import StateStore, StateStoreError
from .tray import TrayDependencyError
from . import __version__


ControllerFactory = Callable[[], MpvController]
ResolverFactory = Callable[[], YouTubeResolver]
StateStoreFactory = Callable[[], StateStore]


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line parser."""

    parser = argparse.ArgumentParser(
        prog="jumatune", description="Control a persistent mpv process"
    )
    parser.add_argument(
        "--version", action="version", version="JumaTune {}".format(__version__)
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("start", help="start the persistent mpv process")

    play_parser = subparsers.add_parser(
        "play", help="load a YouTube or direct media URL"
    )
    play_parser.add_argument("url", help="YouTube or direct media URL to load")
    subparsers.add_parser("replay", help="replay the last saved URL")
    subparsers.add_parser("tray", help="run the Linux system tray interface")
    subparsers.add_parser("config-path", help="print the user config.json path")
    subparsers.add_parser("doctor", help="check runtime and desktop dependencies")

    subparsers.add_parser("pause", help="pause playback")
    subparsers.add_parser("resume", help="resume playback")
    subparsers.add_parser("stop", help="stop the current media")

    volume_parser = subparsers.add_parser("volume", help="set mpv volume")
    volume_parser.add_argument("value", type=float, help="volume from 0 to 100")

    speed_parser = subparsers.add_parser("speed", help="set playback speed")
    speed_parser.add_argument(
        "value",
        type=float,
        help="one of: 0.50, 0.75, 1.00, 1.25, 1.50, 1.75, 2.00",
    )

    subparsers.add_parser("status", help="print basic playback status as JSON")
    subparsers.add_parser("shutdown", help="terminate the persistent mpv process")
    return parser


def main(
    argv: Optional[Sequence[str]] = None,
    controller_factory: ControllerFactory = MpvController,
    resolver_factory: ResolverFactory = YouTubeResolver,
    state_store_factory: StateStoreFactory = StateStore,
) -> int:
    """Run the requested command and return a process exit code."""

    parser = build_parser()
    arguments = parser.parse_args(argv)
    if arguments.command == "doctor":
        from .diagnostics import run_doctor

        return run_doctor()

    controller = controller_factory()
    state_store = state_store_factory()
    state_path = getattr(state_store, "path", None)
    if isinstance(state_path, Path):
        config_store = ConfigStore(state_path.parent / "config.json")
        library_service = LibraryService(
            config_store,
            FavoritesStore(state_path.parent / "favorites.json"),
            HistoryStore(state_path.parent / "history.json"),
        )
    else:
        config_store = None
        library_service = None
    service = PlaybackService(
        controller, resolver_factory(), state_store, config_store, library_service
    )

    try:
        if arguments.command == "start":
            process_id = service.start()
            print("mpv started (pid {})".format(process_id))
        elif arguments.command == "play":
            service.play(arguments.url)
        elif arguments.command == "replay":
            service.replay()
        elif arguments.command == "tray":
            from .gtk_tray import run_tray

            return run_tray(controller, service, state_store, library_service)
        elif arguments.command == "config-path":
            print(config_store.path if config_store else ConfigStore().path)
        elif arguments.command == "pause":
            controller.pause()
        elif arguments.command == "resume":
            controller.resume()
        elif arguments.command == "stop":
            controller.stop()
        elif arguments.command == "volume":
            service.set_volume(arguments.value)
        elif arguments.command == "speed":
            service.set_speed(arguments.value)
        elif arguments.command == "status":
            print(json.dumps(asdict(service.status()), sort_keys=True))
        elif arguments.command == "shutdown":
            controller.shutdown()
    except (
        MediaResolutionError,
        MpvError,
        PlaybackServiceError,
        StateStoreError,
        ConfigStoreError,
        LibraryStoreError,
        TrayDependencyError,
        ValueError,
    ) as error:
        print("jumatune: {}".format(error), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
