import io
import json
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import Mock, patch

from jumatune.cli import main
from jumatune.player import MpvNotRunningError, PlaybackStatus
from jumatune.resolver import MediaExtractionError, ResolvedMedia
from jumatune.state import ApplicationState


class CliTests(unittest.TestCase):
    def run_cli(self, arguments, controller, resolver=None, state_store=None):
        if resolver is None:
            resolver = Mock()
        if state_store is None:
            state_store = Mock()
            state_store.load.return_value = ApplicationState()
        stdout = io.StringIO()
        stderr = io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            exit_code = main(
                arguments,
                controller_factory=lambda: controller,
                resolver_factory=lambda: resolver,
                state_store_factory=lambda: state_store,
            )
        return exit_code, stdout.getvalue(), stderr.getvalue()

    def test_start_prints_process_id(self):
        controller = Mock()
        controller.start.return_value = 1234

        exit_code, stdout, stderr = self.run_cli(["start"], controller)

        self.assertEqual(exit_code, 0)
        self.assertIn("1234", stdout)
        self.assertEqual(stderr, "")
        controller.set_volume.assert_called_once_with(100.0)
        controller.set_speed.assert_called_once_with(1.0)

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

    def test_speed_passes_supported_value_to_controller(self):
        controller = Mock()

        exit_code, _, stderr = self.run_cli(["speed", "1.25"], controller)

        self.assertEqual(exit_code, 0)
        self.assertEqual(stderr, "")
        controller.set_speed.assert_called_once_with(1.25)

    def test_speed_reports_unsupported_value(self):
        controller = Mock()
        controller.set_speed.side_effect = ValueError(
            "speed must be one of: 0.50, 0.75, 1.00, 1.25, 1.50, 1.75, 2.00"
        )

        exit_code, stdout, stderr = self.run_cli(["speed", "1.1"], controller)

        self.assertEqual(exit_code, 1)
        self.assertEqual(stdout, "")
        self.assertIn("speed must be one of", stderr)

    def test_replay_plays_saved_direct_url(self):
        controller = Mock()
        state_store = Mock()
        state_store.load.return_value = ApplicationState(
            last_url="https://media.example/audio"
        )

        exit_code, _, stderr = self.run_cli(
            ["replay"], controller, state_store=state_store
        )

        self.assertEqual(exit_code, 0)
        self.assertEqual(stderr, "")
        controller.play.assert_called_once_with("https://media.example/audio")

    def test_replay_without_saved_url_reports_error(self):
        controller = Mock()

        exit_code, stdout, stderr = self.run_cli(["replay"], controller)

        self.assertEqual(exit_code, 1)
        self.assertEqual(stdout, "")
        self.assertIn("no previously played URL", stderr)

    def test_tray_command_delegates_to_desktop_adapter(self):
        controller = Mock()
        resolver = Mock()
        state_store = Mock()

        with patch("jumatune.gtk_tray.run_tray", return_value=0) as run_tray:
            exit_code, stdout, stderr = self.run_cli(
                ["tray"], controller, resolver, state_store
            )

        self.assertEqual(exit_code, 0)
        self.assertEqual(stdout, "")
        self.assertEqual(stderr, "")
        playback_service = run_tray.call_args.args[1]
        self.assertIs(playback_service.controller, controller)
        self.assertIs(run_tray.call_args.args[2], state_store)

    def test_status_is_json(self):
        controller = Mock()
        controller.get_status.return_value = PlaybackStatus(
            running=True, paused=False, volume=40.0, speed=1.25
        )

        exit_code, stdout, _ = self.run_cli(["status"], controller)

        self.assertEqual(exit_code, 0)
        payload = json.loads(stdout)
        self.assertTrue(payload["running"])
        self.assertFalse(payload["paused"])
        self.assertEqual(payload["volume"], 40.0)
        self.assertEqual(payload["speed"], 1.25)
        self.assertEqual(payload["playback_state"], "playing")
        self.assertIn("last_error", payload)

    def test_status_exposes_original_live_metadata_not_googlevideo_url(self):
        controller = Mock()
        temporary_url = "https://rr.googlevideo.com/videoplayback?secret=long"
        controller.get_status.return_value = PlaybackStatus(
            running=True,
            idle=False,
            paused=False,
            media_url=temporary_url,
            media_title=temporary_url,
            cache_pause_wait=3.0,
            cache_seconds=30.0,
        )
        state_store = Mock()
        state_store.load.return_value = ApplicationState(
            current_url="https://youtu.be/live",
            current_title="Live",
            current_uploader="Channel",
            current_is_live=True,
        )
        exit_code, stdout, stderr = self.run_cli(
            ["status"], controller, state_store=state_store
        )
        self.assertEqual(exit_code, 0)
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertEqual(payload["url"], "https://youtu.be/live")
        self.assertEqual(payload["title"], "Live")
        self.assertTrue(payload["is_live"])
        self.assertNotIn("media_url", payload)
        self.assertNotIn("media_title", payload)
        self.assertNotIn("googlevideo", stdout)

    def test_controller_error_is_clear_and_returns_failure(self):
        controller = Mock()
        controller.pause.side_effect = MpvNotRunningError("start mpv first")

        exit_code, stdout, stderr = self.run_cli(["pause"], controller)

        self.assertEqual(exit_code, 1)
        self.assertEqual(stdout, "")
        self.assertIn("jumatune: start mpv first", stderr)

    def test_headless_status_does_not_import_gi(self):
        controller = Mock()
        controller.get_status.return_value = PlaybackStatus(running=False)

        with patch.dict(sys.modules, {"gi": None}):
            exit_code, stdout, stderr = self.run_cli(["status"], controller)

        self.assertEqual(exit_code, 0)
        self.assertFalse(json.loads(stdout)["running"])
        self.assertEqual(stderr, "")


if __name__ == "__main__":
    unittest.main()
