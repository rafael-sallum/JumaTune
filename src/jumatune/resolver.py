"""Resolve YouTube pages to playable media URLs using the yt-dlp executable."""

import json
import subprocess
from dataclasses import dataclass
from enum import Enum
from typing import Any, Callable, Mapping, Optional
from urllib.parse import parse_qs, urlparse


class MediaResolutionError(RuntimeError):
    """Base class for failures while resolving a media page."""


class YtDlpNotFoundError(MediaResolutionError):
    """Raised when the configured yt-dlp executable cannot be found."""


class InvalidMediaUrlError(MediaResolutionError):
    """Raised when a URL is not a supported YouTube media URL."""


class MediaExtractionError(MediaResolutionError):
    """Raised when yt-dlp cannot extract media information."""


class NoCompatibleFormatError(MediaResolutionError):
    """Raised when yt-dlp cannot find a playable audio or fallback format."""


class InvalidResolverOutputError(MediaResolutionError):
    """Raised when yt-dlp returns malformed or inconsistent JSON output."""


@dataclass(frozen=True)
class ResolvedMedia:
    """A playable stream URL and the basic metadata reported by yt-dlp."""

    stream_url: str
    title: Optional[str]
    uploader: Optional[str]
    thumbnail: Optional[str]
    is_live: Optional[bool]
    original_url: str
    protocol: Optional[str] = None

    @property
    def is_hls(self) -> bool:
        """Return whether yt-dlp identified the selected stream as HLS."""

        return self.protocol in ("m3u8", "m3u8_native")


RunFactory = Callable[..., subprocess.CompletedProcess]

_YOUTUBE_HOSTS = ("youtube.com", "youtube-nocookie.com")
_VIDEO_PATH_PREFIXES = ("/embed/", "/live/", "/shorts/", "/v/")
_FORMAT_ERROR_MARKERS = (
    "requested format is not available",
    "no video formats found",
    "no suitable formats",
)

class YouTubeResolutionStrategy(str, Enum):
    """Small, explicit set of supported yt-dlp YouTube client strategies."""

    DEFAULT = "default"
    WEB_EMBEDDED = "web_embedded"
    ANDROID = "android"


def is_youtube_url(url: str) -> bool:
    """Return whether a HTTP(S) URL belongs to a recognized YouTube host."""

    try:
        parsed_url = urlparse(url)
        hostname = (parsed_url.hostname or "").lower().rstrip(".")
    except ValueError:
        return False
    if parsed_url.scheme not in ("http", "https"):
        return False
    if hostname == "youtu.be":
        return True
    return any(
        hostname == host or hostname.endswith("." + host) for host in _YOUTUBE_HOSTS
    )


class YouTubeResolver:
    """Use the system yt-dlp process to resolve one YouTube video or live stream."""

    def __init__(
        self,
        executable: str = "yt-dlp",
        timeout: float = 30.0,
        run_factory: RunFactory = subprocess.run,
    ) -> None:
        self.executable = executable
        self.timeout = timeout
        self._run_factory = run_factory

    def resolve(self, url: str) -> ResolvedMedia:
        """Resolve YouTube media, refining recordings with ``web_embedded``."""

        initial_media = self.resolve_with_strategy(
            url, YouTubeResolutionStrategy.DEFAULT
        )
        if initial_media.is_live is False:
            try:
                recorded_media = self.resolve_with_strategy(
                    url, YouTubeResolutionStrategy.WEB_EMBEDDED
                )
            except NoCompatibleFormatError:
                return initial_media
            return ResolvedMedia(
                stream_url=recorded_media.stream_url,
                title=recorded_media.title or initial_media.title,
                uploader=recorded_media.uploader or initial_media.uploader,
                thumbnail=recorded_media.thumbnail or initial_media.thumbnail,
                is_live=False,
                original_url=recorded_media.original_url,
                protocol=recorded_media.protocol,
            )
        return initial_media

    def resolve_with_strategy(
        self, url: str, strategy: YouTubeResolutionStrategy
    ) -> ResolvedMedia:
        """Resolve once using one named strategy, for bounded playback fallback."""

        self._validate_media_url(url)
        if not isinstance(strategy, YouTubeResolutionStrategy):
            raise ValueError(
                "unsupported YouTube resolution strategy: {!r}".format(strategy)
            )
        if strategy is YouTubeResolutionStrategy.WEB_EMBEDDED:
            player_client = "web_embedded"
        elif strategy is YouTubeResolutionStrategy.ANDROID:
            player_client = "android"
        else:
            player_client = None
        return self._extract(url, player_client=player_client)

    def _extract(
        self, url: str, player_client: Optional[str] = None
    ) -> ResolvedMedia:
        """Run one bounded yt-dlp extraction with an optional YouTube client."""

        command = [
            self.executable,
            "--no-playlist",
            "--no-warnings",
        ]
        if player_client is not None:
            command.extend(
                [
                    "--extractor-args",
                    "youtube:player_client={}".format(player_client),
                ]
            )
        command.extend(
            [
                "--format",
                "bestaudio/worst",
                "--dump-single-json",
                "--no-download",
                url,
            ]
        )
        try:
            completed_process = self._run_factory(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=self.timeout,
                check=False,
            )
        except FileNotFoundError as error:
            raise YtDlpNotFoundError(
                "yt-dlp executable was not found: {}".format(self.executable)
            ) from error
        except subprocess.TimeoutExpired as error:
            raise MediaExtractionError(
                "yt-dlp timed out after {:.1f} seconds".format(self.timeout)
            ) from error
        except OSError as error:
            raise MediaExtractionError(
                "could not run yt-dlp: {}".format(error)
            ) from error

        if completed_process.returncode != 0:
            self._raise_process_error(
                completed_process.returncode, completed_process.stderr
            )

        return self._parse_output(completed_process.stdout, url)

    def _validate_media_url(self, url: str) -> None:
        if not is_youtube_url(url):
            raise InvalidMediaUrlError(
                "invalid or unsupported YouTube URL: {}".format(url)
            )

        parsed_url = urlparse(url)
        hostname = (parsed_url.hostname or "").lower().rstrip(".")
        path = parsed_url.path
        if hostname == "youtu.be":
            has_video_identifier = bool(path.strip("/").split("/", 1)[0])
        elif path.rstrip("/") == "/watch":
            has_video_identifier = bool(parse_qs(parsed_url.query).get("v", [""])[0])
        else:
            has_video_identifier = any(
                path.startswith(prefix) and bool(path[len(prefix) :].split("/", 1)[0])
                for prefix in _VIDEO_PATH_PREFIXES
            )
        if not has_video_identifier:
            raise InvalidMediaUrlError(
                "YouTube URL does not identify a video or live stream: {}".format(url)
            )

    def _raise_process_error(self, return_code: int, stderr: str) -> None:
        detail = (stderr or "").strip()
        normalized_detail = detail.lower()
        if any(marker in normalized_detail for marker in _FORMAT_ERROR_MARKERS):
            raise NoCompatibleFormatError(
                "yt-dlp found no compatible audio or fallback format"
            )
        if detail:
            raise MediaExtractionError("yt-dlp extraction failed: {}".format(detail))
        raise MediaExtractionError(
            "yt-dlp extraction failed with exit code {}".format(return_code)
        )

    def _parse_output(self, stdout: str, requested_url: str) -> ResolvedMedia:
        try:
            payload = json.loads(stdout)
        except (TypeError, ValueError) as error:
            raise InvalidResolverOutputError(
                "yt-dlp returned invalid JSON output"
            ) from error
        if not isinstance(payload, dict):
            raise InvalidResolverOutputError("yt-dlp JSON output must be an object")

        stream_url = payload.get("url")
        if stream_url is None or stream_url == "":
            raise NoCompatibleFormatError(
                "yt-dlp output contains no compatible media URL"
            )
        if not isinstance(stream_url, str) or urlparse(stream_url).scheme not in (
            "http",
            "https",
        ):
            raise InvalidResolverOutputError(
                "yt-dlp returned an invalid resolved media URL"
            )

        return ResolvedMedia(
            stream_url=stream_url,
            title=self._optional_string(payload, "title"),
            uploader=self._optional_string(payload, "channel")
            or self._optional_string(payload, "uploader"),
            thumbnail=self._optional_string(payload, "thumbnail"),
            is_live=self._live_status(payload),
            original_url=self._optional_string(payload, "webpage_url")
            or self._optional_string(payload, "original_url")
            or requested_url,
            protocol=self._optional_string(payload, "protocol"),
        )

    def _optional_string(self, payload: Mapping[str, Any], key: str) -> Optional[str]:
        value = payload.get(key)
        if value is None:
            return None
        if not isinstance(value, str):
            raise InvalidResolverOutputError(
                "yt-dlp field {!r} must be a string or null".format(key)
            )
        return value

    def _live_status(self, payload: Mapping[str, Any]) -> Optional[bool]:
        value = payload.get("is_live")
        if value is not None:
            if not isinstance(value, bool):
                raise InvalidResolverOutputError(
                    "yt-dlp field 'is_live' must be a boolean or null"
                )
            return value

        live_status = payload.get("live_status")
        if live_status is None:
            return None
        if not isinstance(live_status, str):
            raise InvalidResolverOutputError(
                "yt-dlp field 'live_status' must be a string or null"
            )
        return live_status == "is_live"
