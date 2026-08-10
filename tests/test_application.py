import unittest
from unittest.mock import Mock, call

from jumatune.application import NoLastUrlError, PlaybackService
from jumatune.config import ApplicationConfig
from jumatune.player import MpvCommandError, PlaybackStatus
from jumatune.resolver import ResolvedMedia
from jumatune.state import ApplicationState


class PlaybackServiceTests(unittest.TestCase):
    def setUp(self):
        self.controller = Mock()
        self.resolver = Mock()
        self.state_store = Mock()
        self.state_store.load.return_value = ApplicationState()
        self.service = PlaybackService(
            self.controller, self.resolver, self.state_store
        )

    def test_start_applies_persisted_volume_and_speed(self):
        self.state_store.load.return_value = ApplicationState(
            volume=32.0, speed=1.25
        )
        self.controller.start.return_value = 1234

        process_id = self.service.start()

        self.assertEqual(process_id, 1234)
        self.controller.set_volume.assert_called_once_with(32.0)
        self.controller.set_speed.assert_called_once_with(1.25)

    def test_ensure_started_reuses_running_mpv_and_restores_preferences(self):
        self.state_store.load.return_value = ApplicationState(
            volume=42.0, speed=0.75
        )
        self.controller.is_running.return_value = True

        started = self.service.ensure_started()

        self.assertFalse(started)
        self.controller.start.assert_not_called()
        self.controller.set_volume.assert_called_once_with(42.0)
        self.controller.set_speed.assert_called_once_with(0.75)

    def test_ensure_started_starts_missing_mpv_and_restores_preferences(self):
        self.controller.is_running.return_value = False

        started = self.service.ensure_started()

        self.assertTrue(started)
        self.controller.start.assert_called_once_with()
        self.controller.set_volume.assert_called_once_with(100.0)
        self.controller.set_speed.assert_called_once_with(1.0)

    def test_play_persists_original_youtube_url_after_resolved_url_plays(self):
        original_url = "https://www.youtube.com/watch?v=abc"
        self.resolver.resolve.return_value = ResolvedMedia(
            stream_url="https://rr.example.googlevideo.com/audio",
            title="Example",
            uploader="Channel",
            thumbnail=None,
            is_live=False,
            original_url=original_url,
        )

        self.service.play(original_url)

        self.controller.play.assert_called_once_with(
            "https://rr.example.googlevideo.com/audio"
        )
        saved_state = self.state_store.save.call_args.args[0]
        self.assertEqual(saved_state.last_url, original_url)
        self.assertEqual(saved_state.current_title, "Example")
        self.assertEqual(saved_state.current_uploader, "Channel")

    def test_direct_media_replaces_display_metadata_without_resolution(self):
        direct_url = "https://media.example/audio"
        self.state_store.load.return_value = ApplicationState(
            last_url="https://youtu.be/previous",
            current_title="Previous",
            current_uploader="Channel",
        )

        self.service.play(direct_url)

        self.resolver.resolve.assert_not_called()
        saved_state = self.state_store.save.call_args.args[0]
        self.assertEqual(saved_state.last_url, direct_url)
        self.assertIsNone(saved_state.current_title)
        self.assertIsNone(saved_state.current_uploader)

    def test_play_does_not_persist_direct_googlevideo_url(self):
        temporary_url = "https://rr1.googlevideo.com/videoplayback?expire=123"
        self.state_store.load.return_value = ApplicationState(
            last_url="https://youtu.be/previous",
            current_title="Previous",
            current_uploader="Channel",
        )

        self.service.play(temporary_url)

        self.controller.play.assert_called_once_with(temporary_url)
        saved_state = self.state_store.save.call_args.args[0]
        self.assertEqual(saved_state.last_url, "https://youtu.be/previous")
        self.assertNotEqual(saved_state.last_url, temporary_url)
        self.assertIsNone(saved_state.current_title)
        self.assertIsNone(saved_state.current_uploader)

    def test_failed_playback_does_not_persist_url(self):
        self.controller.play.side_effect = MpvCommandError(["loadfile"], "error")

        with self.assertRaises(MpvCommandError):
            self.service.play("https://media.example/audio")

        self.state_store.save.assert_not_called()

    def test_replay_uses_the_same_resolution_flow(self):
        original_url = "https://youtu.be/abc"
        self.state_store.load.return_value = ApplicationState(last_url=original_url)
        self.resolver.resolve.return_value = ResolvedMedia(
            stream_url="https://stream.example/audio",
            title=None,
            uploader=None,
            thumbnail=None,
            is_live=True,
            original_url=original_url,
        )

        self.service.replay()

        self.resolver.resolve.assert_called_once_with(original_url)
        self.controller.play.assert_called_once_with("https://stream.example/audio")

    def test_replay_without_saved_url_raises_clear_error(self):
        with self.assertRaises(NoLastUrlError):
            self.service.replay()

        self.controller.play.assert_not_called()

    def test_set_volume_applies_and_persists_preference(self):
        self.service.set_volume(30.0)

        self.controller.set_volume.assert_called_once_with(30.0)
        saved_state = self.state_store.save.call_args.args[0]
        self.assertEqual(saved_state.volume, 30.0)

    def test_set_speed_applies_and_persists_preference(self):
        self.service.set_speed(1.5)

        self.controller.set_speed.assert_called_once_with(1.5)
        saved_state = self.state_store.save.call_args.args[0]
        self.assertEqual(saved_state.speed, 1.5)


class ConfiguredPlaybackServiceTests(unittest.TestCase):
    def setUp(self):
        self.controller = Mock()
        self.resolver = Mock()
        self.state_store = Mock()
        self.state_store.load.return_value = ApplicationState()
        self.config_store = Mock()
        self.config_store.load.return_value = ApplicationConfig()
        self.library = Mock()
        self.service = PlaybackService(
            self.controller,
            self.resolver,
            self.state_store,
            self.config_store,
            self.library,
        )

    def test_config_defaults_apply_when_state_has_no_remembered_values(self):
        self.config_store.load.return_value = ApplicationConfig(
            default_volume=60.0, default_speed=1.25
        )
        self.controller.start.return_value = 1
        self.service.start()
        self.controller.set_volume.assert_called_once_with(60.0)
        self.controller.set_speed.assert_called_once_with(1.25)

    def test_remembered_state_has_precedence_over_config(self):
        self.state_store.load.return_value = ApplicationState(
            volume=30.0, speed=0.75, volume_persisted=True, speed_persisted=True
        )
        self.config_store.load.return_value = ApplicationConfig(
            default_volume=60.0, default_speed=1.25
        )
        self.service.ensure_started()
        self.controller.set_volume.assert_called_once_with(30.0)
        self.controller.set_speed.assert_called_once_with(0.75)

    def test_disabled_remember_flags_do_not_overwrite_state(self):
        self.config_store.load.return_value = ApplicationConfig(
            remember_volume=False, remember_speed=False
        )
        self.service.set_volume(40.0)
        self.service.set_speed(1.5)
        self.state_store.save.assert_not_called()

    def test_successful_play_records_original_metadata_once(self):
        url = "https://youtu.be/live"
        self.resolver.resolve.return_value = ResolvedMedia(
            "https://rr.googlevideo.com/audio", "Live", "Channel", None, True, url
        )
        self.service.play(url)
        self.library.record_play.assert_called_once_with(url, "Live", "Channel")

    def test_failed_play_does_not_record_history(self):
        self.controller.play.side_effect = MpvCommandError(["loadfile"], "error")
        with self.assertRaises(MpvCommandError):
            self.service.play("https://example/audio")
        self.library.record_play.assert_not_called()

    def test_live_uses_configured_runtime_buffer(self):
        url = "https://youtu.be/live"
        self.config_store.load.return_value = ApplicationConfig(
            live_start_segments=5,
            live_resume_buffer_seconds=2.0,
            live_cache_seconds=40.0,
        )
        self.resolver.resolve.return_value = ResolvedMedia(
            "https://stream", None, None, None, True, url, "m3u8_native"
        )
        self.service.play(url)
        self.controller.configure_buffering.assert_called_once_with(2.0, 40.0)
        self.controller.play.assert_called_once_with("https://stream", 5)

    def test_non_hls_live_uses_cache_profile_without_hls_start_option(self):
        url = "https://youtu.be/live"
        self.config_store.load.return_value = ApplicationConfig(
            live_resume_buffer_seconds=2.0, live_cache_seconds=40.0
        )
        self.resolver.resolve.return_value = ResolvedMedia(
            "https://stream", None, None, None, True, url, "https"
        )
        self.service.play(url)
        self.controller.configure_buffering.assert_called_once_with(2.0, 40.0)
        self.controller.play.assert_called_once_with("https://stream")

    def test_recorded_unknown_and_direct_media_use_general_buffer(self):
        for is_live in (False, None):
            self.controller.reset_mock()
            url = "https://youtu.be/item"
            self.resolver.resolve.return_value = ResolvedMedia(
                "https://stream", None, None, None, is_live, url
            )
            self.service.play(url)
            self.controller.configure_buffering.assert_called_once_with(3.0, 15.0)
        self.controller.reset_mock()
        self.service.play("https://example/audio")
        self.controller.configure_buffering.assert_called_once_with(3.0, 15.0)

    def test_recorded_video_restores_normal_profile_after_live(self):
        live_url = "https://youtu.be/live"
        recorded_url = "https://youtu.be/recorded"
        self.resolver.resolve.side_effect = [
            ResolvedMedia(
                "https://live", None, None, None, True, live_url, "m3u8_native"
            ),
            ResolvedMedia(
                "https://recorded", None, None, None, False, recorded_url, "https"
            ),
        ]
        self.service.play(live_url)
        self.service.play(recorded_url)
        self.assertEqual(
            self.controller.configure_buffering.call_args_list,
            [call(3.0, 30.0), call(3.0, 15.0)],
        )

    def test_status_uses_original_metadata_and_live_diagnostics(self):
        self.state_store.load.return_value = ApplicationState(
            current_url="https://youtu.be/live",
            current_title="Live title",
            current_uploader="Channel",
            current_is_live=True,
        )
        self.controller.get_status.return_value = PlaybackStatus(
            running=True,
            idle=False,
            paused=False,
            media_url="https://rr.googlevideo.com/videoplayback?long=secret",
            media_title="https://rr.googlevideo.com/videoplayback?long=secret",
            position=48.9,
            duration=59.9,
            volume=60.0,
            speed=1.0,
            cache_pause_wait=3.0,
            cache_seconds=30.0,
            cache_duration=8.5,
            paused_for_cache=False,
            cache_buffering_state=100.0,
        )
        status = self.service.status()
        self.assertEqual(status.url, "https://youtu.be/live")
        self.assertEqual(status.title, "Live title")
        self.assertEqual(status.uploader, "Channel")
        self.assertTrue(status.is_live)
        self.assertEqual(status.cache_duration, 8.5)
        self.assertNotIn("googlevideo", repr(status))

    def test_status_never_falls_back_to_temporary_googlevideo_url(self):
        temporary = "https://rr.googlevideo.com/videoplayback?long=secret"
        self.controller.get_status.return_value = PlaybackStatus(
            running=True, idle=False, media_url=temporary, media_title=temporary
        )
        status = self.service.status()
        self.assertIsNone(status.url)
        self.assertIsNone(status.title)


if __name__ == "__main__":
    unittest.main()
