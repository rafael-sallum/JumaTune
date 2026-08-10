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
    def test_resolves_stream_and_metadata_without_downloading(self):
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
        self.assertIn("bestaudio/best", command)
        self.assertIn("--no-download", command)
        self.assertIn("--no-playlist", command)
        self.assertTrue(run_factory.call_args.kwargs["text"])

    def test_accepts_short_url_and_falls_back_to_uploader_and_requested_url(self):
        payload = {
            "url": "https://stream.example/audio",
            "uploader": "Uploader",
            "live_status": "not_live",
        }
        resolver = YouTubeResolver(
            run_factory=Mock(return_value=completed_process(json.dumps(payload)))
        )

        result = resolver.resolve("https://youtu.be/abc")

        self.assertEqual(result.uploader, "Uploader")
        self.assertFalse(result.is_live)
        self.assertEqual(result.original_url, "https://youtu.be/abc")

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
