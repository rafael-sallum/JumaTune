import json
import subprocess
import unittest
from unittest.mock import Mock

from jumatune.resolver import (
    InvalidMediaUrlError,
    InvalidResolverOutputError,
    MediaExtractionError,
    NoCompatibleFormatError,
    ResolvedMedia,
    YouTubeResolver,
    YouTubeResolutionStrategy,
    YtDlpNotFoundError,
    is_youtube_url,
)


def completed_process(stdout="", stderr="", returncode=0):
    return subprocess.CompletedProcess([], returncode, stdout=stdout, stderr=stderr)


class YouTubeUrlTests(unittest.TestCase):
    def test_recognizes_common_youtube_hosts(self):
        self.assertTrue(is_youtube_url("https://www.youtube.com/watch?v=abc"))
        self.assertTrue(is_youtube_url("https://youtu.be/abc"))
        self.assertTrue(is_youtube_url("https://music.youtube.com/watch?v=abc"))

    def test_does_not_misclassify_direct_or_lookalike_hosts(self):
        self.assertFalse(is_youtube_url("https://media.example/audio.mp3"))
        self.assertFalse(is_youtube_url("https://youtube.com.example/watch?v=abc"))


class YouTubeResolverTests(unittest.TestCase):
    def test_explicit_default_strategy_runs_one_fresh_default_extraction(self):
        url = "https://www.youtube.com/watch?v=abc"
        payload = {
            "url": "https://default.googlevideo.com/fresh-audio",
            "title": "Recorded title",
            "is_live": False,
            "webpage_url": url,
        }
        run_factory = Mock(return_value=completed_process(json.dumps(payload)))

        result = YouTubeResolver(run_factory=run_factory).resolve_with_strategy(
            url, YouTubeResolutionStrategy.DEFAULT
        )

        self.assertEqual(result.stream_url, payload["url"])
        self.assertEqual(result.title, "Recorded title")
        run_factory.assert_called_once()
        self.assertNotIn("--extractor-args", run_factory.call_args.args[0])

    def test_live_uses_default_client_and_preserves_hls_metadata(self):
        payload = {
            "url": "https://stream.example/audio",
            "title": "Example title",
            "channel": "Example channel",
            "thumbnail": "https://image.example/thumb.jpg",
            "is_live": True,
            "protocol": "m3u8_native",
            "webpage_url": "https://www.youtube.com/watch?v=abc",
        }
        run_factory = Mock(return_value=completed_process(json.dumps(payload)))
        resolver = YouTubeResolver(run_factory=run_factory)

        result = resolver.resolve("https://www.youtube.com/watch?v=abc")

        self.assertEqual(
            result,
            ResolvedMedia(
                stream_url="https://stream.example/audio",
                title="Example title",
                uploader="Example channel",
                thumbnail="https://image.example/thumb.jpg",
                is_live=True,
                original_url="https://www.youtube.com/watch?v=abc",
                protocol="m3u8_native",
            ),
        )
        self.assertTrue(result.is_hls)
        command = run_factory.call_args.args[0]
        self.assertEqual(
            command,
            [
                "yt-dlp",
                "--no-playlist",
                "--no-warnings",
                "--format",
                "bestaudio/worst",
                "--dump-single-json",
                "--no-download",
                "https://www.youtube.com/watch?v=abc",
            ],
        )
        self.assertNotIn("--extractor-args", command)
        run_factory.assert_called_once()
        self.assertTrue(run_factory.call_args.kwargs["text"])

    def test_explicit_android_strategy_runs_one_fresh_android_extraction(self):
        url = "https://www.youtube.com/watch?v=abc"
        payload = {
            "url": "https://android.googlevideo.com/fresh-audio",
            "title": "Recorded title",
            "is_live": False,
            "webpage_url": url,
        }
        run_factory = Mock(return_value=completed_process(json.dumps(payload)))

        result = YouTubeResolver(run_factory=run_factory).resolve_with_strategy(
            url, YouTubeResolutionStrategy.ANDROID
        )

        self.assertEqual(result.stream_url, payload["url"])
        run_factory.assert_called_once_with(
            [
                "yt-dlp",
                "--no-playlist",
                "--no-warnings",
                "--extractor-args",
                "youtube:player_client=android",
                "--format",
                "bestaudio/worst",
                "--dump-single-json",
                "--no-download",
                url,
            ],
            stdout=-1,
            stderr=-1,
            text=True,
            timeout=30.0,
            check=False,
        )

    def test_recorded_media_is_reextracted_with_web_embedded(self):
        url = "https://www.youtube.com/watch?v=kbfB07CSOgc"
        initial_payload = {
            "url": "https://android-vr.googlevideo.com/audio",
            "title": "Recorded title",
            "channel": "Recorded channel",
            "is_live": False,
            "protocol": "https",
            "webpage_url": url,
        }
        embedded_payload = {
            "url": "https://web-embedded.googlevideo.com/audio",
            "thumbnail": "https://image.example/recorded.jpg",
            "is_live": False,
            "protocol": "https",
            "webpage_url": url,
        }
        run_factory = Mock(
            side_effect=[
                completed_process(json.dumps(initial_payload)),
                completed_process(json.dumps(embedded_payload)),
            ]
        )

        result = YouTubeResolver(run_factory=run_factory).resolve(url)

        self.assertEqual(result.stream_url, embedded_payload["url"])
        self.assertEqual(result.title, "Recorded title")
        self.assertEqual(result.uploader, "Recorded channel")
        self.assertEqual(result.thumbnail, embedded_payload["thumbnail"])
        self.assertFalse(result.is_live)
        self.assertEqual(result.protocol, "https")
        self.assertEqual(result.original_url, url)
        self.assertEqual(run_factory.call_count, 2)
        initial_command = run_factory.call_args_list[0].args[0]
        recorded_command = run_factory.call_args_list[1].args[0]
        self.assertNotIn("--extractor-args", initial_command)
        self.assertEqual(
            recorded_command,
            [
                "yt-dlp",
                "--no-playlist",
                "--no-warnings",
                "--extractor-args",
                "youtube:player_client=web_embedded",
                "--format",
                "bestaudio/worst",
                "--dump-single-json",
                "--no-download",
                url,
            ],
        )

    def test_recorded_media_falls_back_to_default_when_web_embedded_has_no_format(self):
        url = "https://www.youtube.com/watch?v=abc"
        initial_payload = {
            "url": "https://default.googlevideo.com/audio",
            "title": "Default title",
            "channel": "Default channel",
            "is_live": False,
            "protocol": "https",
            "webpage_url": url,
        }
        run_factory = Mock(
            side_effect=[
                completed_process(json.dumps(initial_payload)),
                completed_process(
                    stderr="ERROR: Requested format is not available",
                    returncode=1,
                ),
            ]
        )

        result = YouTubeResolver(run_factory=run_factory).resolve(url)

        self.assertEqual(result.stream_url, initial_payload["url"])
        self.assertEqual(result.title, "Default title")
        self.assertEqual(result.uploader, "Default channel")
        self.assertFalse(result.is_live)
        self.assertEqual(run_factory.call_count, 2)

    def test_accepts_short_url_and_falls_back_to_uploader_and_requested_url(self):
        payload = {
            "url": "https://stream.example/audio",
            "uploader": "Uploader",
            "live_status": "not_live",
        }
        run_factory = Mock(return_value=completed_process(json.dumps(payload)))
        resolver = YouTubeResolver(run_factory=run_factory)

        result = resolver.resolve("https://youtu.be/abc")

        self.assertEqual(result.uploader, "Uploader")
        self.assertFalse(result.is_live)
        self.assertEqual(result.original_url, "https://youtu.be/abc")
        self.assertEqual(run_factory.call_count, 2)

    def test_unknown_live_status_keeps_default_strategy(self):
        payload = {
            "url": "https://stream.example/audio",
            "title": "Unknown live status",
        }
        run_factory = Mock(return_value=completed_process(json.dumps(payload)))

        result = YouTubeResolver(run_factory=run_factory).resolve(
            "https://youtu.be/abc"
        )

        self.assertIsNone(result.is_live)
        run_factory.assert_called_once()
        self.assertNotIn("--extractor-args", run_factory.call_args.args[0])

    def test_recorded_client_failure_is_not_hidden_by_another_fallback(self):
        initial = completed_process(
            json.dumps(
                {
                    "url": "https://default.googlevideo.com/audio",
                    "is_live": False,
                }
            )
        )
        embedded_failure = completed_process(
            stderr="ERROR: Video unavailable", returncode=1
        )
        run_factory = Mock(side_effect=[initial, embedded_failure])

        with self.assertRaises(MediaExtractionError) as context:
            YouTubeResolver(run_factory=run_factory).resolve("https://youtu.be/abc")

        self.assertIn("Video unavailable", str(context.exception))
        self.assertEqual(run_factory.call_count, 2)

    def test_rejects_url_that_does_not_identify_a_video(self):
        run_factory = Mock()
        resolver = YouTubeResolver(run_factory=run_factory)

        with self.assertRaises(InvalidMediaUrlError):
            resolver.resolve("https://www.youtube.com/")

        run_factory.assert_not_called()

    def test_reports_missing_executable(self):
        resolver = YouTubeResolver(run_factory=Mock(side_effect=FileNotFoundError()))

        with self.assertRaises(YtDlpNotFoundError):
            resolver.resolve("https://youtu.be/abc")

    def test_reports_extraction_failure(self):
        resolver = YouTubeResolver(
            run_factory=Mock(
                return_value=completed_process(
                    stderr="ERROR: Video unavailable", returncode=1
                )
            )
        )

        with self.assertRaises(MediaExtractionError) as context:
            resolver.resolve("https://youtu.be/abc")

        self.assertIn("Video unavailable", str(context.exception))

    def test_reports_missing_compatible_format(self):
        resolver = YouTubeResolver(
            run_factory=Mock(
                return_value=completed_process(
                    stderr="ERROR: Requested format is not available", returncode=1
                )
            )
        )

        with self.assertRaises(NoCompatibleFormatError):
            resolver.resolve("https://youtu.be/abc")

    def test_reports_invalid_json_output(self):
        resolver = YouTubeResolver(
            run_factory=Mock(return_value=completed_process("not JSON"))
        )

        with self.assertRaises(InvalidResolverOutputError):
            resolver.resolve("https://youtu.be/abc")

    def test_reports_output_without_media_url_as_missing_format(self):
        resolver = YouTubeResolver(
            run_factory=Mock(return_value=completed_process('{"title": "Example"}'))
        )

        with self.assertRaises(NoCompatibleFormatError):
            resolver.resolve("https://youtu.be/abc")

    def test_reports_invalid_metadata_type(self):
        payload = {"url": "https://stream.example/audio", "title": 123}
        resolver = YouTubeResolver(
            run_factory=Mock(return_value=completed_process(json.dumps(payload)))
        )

        with self.assertRaises(InvalidResolverOutputError):
            resolver.resolve("https://youtu.be/abc")


if __name__ == "__main__":
    unittest.main()
