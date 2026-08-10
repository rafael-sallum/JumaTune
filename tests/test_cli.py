import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import Mock

from jumatune.cli import main
from jumatune.player import MpvNotRunningError, PlaybackStatus
from jumatune.resolver import MediaExtractionError, ResolvedMedia


class CliTests(unittest.TestCase):
    def run_cli(self, arguments, controller, resolver=None):
        resolver = resolver or Mock()
        stdout = io.StringIO()
        stderr = io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            exit_code = main(
                arguments,
                controller_factory=lambda: controller,
                resolver_factory=lambda: resolver,
            )
        return exit_code, stdout.getvalue(), stderr.getvalue()

    def test_start_prints_process_id(self):
        controller = Mock()
        controller.start.return_value = 1234

        exit_code, stdout, stderr = self.run_cli(["start"], controller)

        self.assertEqual(exit_code, 0)
        self.assertIn("1234", stdout)
        self.assertEqual(stderr, "")

    def test_play_passes_url_to_controller(self):
        controller = Mock()
        resolver = Mock()

        exit_code, _, _ = self.run_cli(
            ["play", "https://media.example/audio"], controller, resolver
        )

        self.assertEqual(exit_code, 0)
        controller.play.assert_called_once_with("https://media.example/audio")
        resolver.resolve.assert_not_called()

    def test_play_resolves_youtube_url_before_passing_it_to_controller(self):
        controller = Mock()
        resolver = Mock()
        resolver.resolve.return_value = ResolvedMedia(
            stream_url="https://stream.example/audio",
            title="Example",
            uploader=None,
            thumbnail=None,
            is_live=False,
            original_url="https://www.youtube.com/watch?v=abc",
        )

        exit_code, _, stderr = self.run_cli(
            ["play", "https://www.youtube.com/watch?v=abc"], controller, resolver
        )

        self.assertEqual(exit_code, 0)
        self.assertEqual(stderr, "")
        resolver.resolve.assert_called_once_with(
            "https://www.youtube.com/watch?v=abc"
        )
        controller.play.assert_called_once_with("https://stream.example/audio")

    def test_play_reports_resolver_failure(self):
        controller = Mock()
        resolver = Mock()
        resolver.resolve.side_effect = MediaExtractionError("video unavailable")

        exit_code, stdout, stderr = self.run_cli(
            ["play", "https://youtu.be/abc"], controller, resolver
        )

        self.assertEqual(exit_code, 1)
        self.assertEqual(stdout, "")
        self.assertIn("jumatune: video unavailable", stderr)
        controller.play.assert_not_called()

    def test_volume_passes_numeric_value_to_controller(self):
        controller = Mock()

        exit_code, _, _ = self.run_cli(["volume", "27.5"], controller)

        self.assertEqual(exit_code, 0)
        controller.set_volume.assert_called_once_with(27.5)

    def test_status_is_json(self):
        controller = Mock()
        controller.get_status.return_value = PlaybackStatus(
            running=True, paused=False, volume=40.0
        )

        exit_code, stdout, _ = self.run_cli(["status"], controller)

        self.assertEqual(exit_code, 0)
        payload = json.loads(stdout)
        self.assertTrue(payload["running"])
        self.assertFalse(payload["paused"])
        self.assertEqual(payload["volume"], 40.0)

    def test_controller_error_is_clear_and_returns_failure(self):
        controller = Mock()
        controller.pause.side_effect = MpvNotRunningError("start mpv first")

        exit_code, stdout, stderr = self.run_cli(["pause"], controller)

        self.assertEqual(exit_code, 1)
        self.assertEqual(stdout, "")
        self.assertIn("jumatune: start mpv first", stderr)


if __name__ == "__main__":
    unittest.main()
