"""Command-line interface for the JumaTune playback core."""

import argparse
import json
import sys
from dataclasses import asdict
from typing import Callable, Optional, Sequence

from .player import MpvController, MpvError
from .resolver import MediaResolutionError, YouTubeResolver, is_youtube_url


ControllerFactory = Callable[[], MpvController]
ResolverFactory = Callable[[], YouTubeResolver]


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line parser."""

    parser = argparse.ArgumentParser(
        prog="jumatune", description="Control a persistent mpv process"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("start", help="start the persistent mpv process")

    play_parser = subparsers.add_parser(
        "play", help="load a YouTube or direct media URL"
    )
    play_parser.add_argument("url", help="YouTube or direct media URL to load")

    subparsers.add_parser("pause", help="pause playback")
    subparsers.add_parser("resume", help="resume playback")
    subparsers.add_parser("stop", help="stop the current media")

    volume_parser = subparsers.add_parser("volume", help="set mpv volume")
    volume_parser.add_argument("value", type=float, help="volume from 0 to 100")

    subparsers.add_parser("status", help="print basic playback status as JSON")
    subparsers.add_parser("shutdown", help="terminate the persistent mpv process")
    return parser


def main(
    argv: Optional[Sequence[str]] = None,
    controller_factory: ControllerFactory = MpvController,
    resolver_factory: ResolverFactory = YouTubeResolver,
) -> int:
    """Run the requested command and return a process exit code."""

    parser = build_parser()
    arguments = parser.parse_args(argv)
    controller = controller_factory()

    try:
        if arguments.command == "start":
            process_id = controller.start()
            print("mpv started (pid {})".format(process_id))
        elif arguments.command == "play":
            media_url = arguments.url
            if is_youtube_url(media_url):
                media_url = resolver_factory().resolve(media_url).stream_url
            controller.play(media_url)
        elif arguments.command == "pause":
            controller.pause()
        elif arguments.command == "resume":
            controller.resume()
        elif arguments.command == "stop":
            controller.stop()
        elif arguments.command == "volume":
            controller.set_volume(arguments.value)
        elif arguments.command == "status":
            print(json.dumps(asdict(controller.get_status()), sort_keys=True))
        elif arguments.command == "shutdown":
            controller.shutdown()
    except (MediaResolutionError, MpvError, ValueError) as error:
        print("jumatune: {}".format(error), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
