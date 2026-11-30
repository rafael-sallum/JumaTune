import unittest
from unittest.mock import Mock, call

from jumatune.application import NoLastUrlError, PlaybackService
from jumatune.config import ApplicationConfig
from jumatune.player import (
    MpvCommandError,
    MpvConnectionError,
    MpvPlaybackError,
    PlaybackStatus,
)
from jumatune.playback import PlaybackLoadResult, PlaybackState, PlaybackTermination
from jumatune.resolver import (
    MediaExtractionError,
    ResolvedMedia,
    YouTubeResolutionStrategy,
)
from jumatune.state import ApplicationState


class PlaybackServiceTests(unittest.TestCase):
    def setUp(self):
        self.controller = Mock()
        self.resolver = Mock()
        self.state_store = Mock()
        self.state_store.load.return_value = ApplicationState()
        self.service = PlaybackService(
            self.controller, self.resolver, self.state_store, logger=Mock()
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
        self.resolver.resolve_with_strategy.assert_not_called()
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
        self.resolver.resolve_with_strategy.assert_not_called()

    def test_recorded_loadfile_ack_followed_by_idle_is_not_success(self):
        failure = PlaybackLoadResult(
            loaded=False,
            termination=PlaybackTermination.LOAD_FAILURE,
            detail="loading failed",
        )
        self.controller.play.side_effect = MpvPlaybackError(failure)

        with self.assertRaises(MpvPlaybackError):
            self.service.play("https://media.example/recorded")

        self.assertEqual(self.service.playback_state, PlaybackState.ERROR)
        self.state_store.save.assert_not_called()

    def test_known_load_failure_does_not_become_unknown_diagnostic(self):
        self.controller.play.side_effect = MpvPlaybackError(
            PlaybackLoadResult(loaded=False)
        )

        with self.assertRaises(MpvPlaybackError):
            self.service.play("https://media.example/recorded")

        diagnostic = self.service.last_diagnostic
        self.assertEqual(diagnostic.termination, PlaybackTermination.LOAD_FAILURE)
        self.assertEqual(
            diagnostic.technical_detail,
            "mpv returned to idle before playback started",
        )
        self.assertEqual(diagnostic.message, "Falha ao reproduzir.")

    def test_resolver_failure_has_specific_internal_classification(self):
        self.resolver.resolve.side_effect = MediaExtractionError("video unavailable")

        with self.assertRaises(MediaExtractionError):
            self.service.play("https://youtu.be/unavailable")

        diagnostic = self.service.last_diagnostic
        self.assertEqual(
            diagnostic.termination, PlaybackTermination.RESOLVER_FAILURE
        )
        self.assertEqual(diagnostic.technical_detail, "video unavailable")
        self.assertEqual(diagnostic.message, "Falha ao reproduzir.")

    def test_error_diagnostic_never_exposes_temporary_media_url(self):
        temporary_url = "https://rr.googlevideo.com/videoplayback?secret=long"
        self.controller.play.side_effect = MpvCommandError(
            ["loadfile", temporary_url, "replace"], "error"
        )

        with self.assertRaises(MpvCommandError):
            self.service.play(temporary_url)

        self.assertNotIn("googlevideo", self.service.last_diagnostic.message)
        self.assertNotIn(
            "googlevideo", self.service.last_diagnostic.technical_detail or ""
        )

    def test_state_transitions_cover_resolving_loading_and_playing(self):
        url = "https://youtu.be/abc"
        self.resolver.resolve.return_value = ResolvedMedia(
            "https://stream.example/audio", "Title", "Channel", None, False, url
        )
        transitions = []
        self.service.add_state_listener(transitions.append)

        self.service.play(url)

        self.assertEqual(
            transitions,
            [PlaybackState.RESOLVING, PlaybackState.LOADING, PlaybackState.PLAYING],
        )

    def test_recorded_youtube_load_failure_retries_once_with_fresh_default_url(self):
        original_url = "https://www.youtube.com/watch?v=recorded"
        primary = ResolvedMedia(
            "https://web-embedded.googlevideo.com/first",
            "Primary title",
            "Primary channel",
            None,
            False,
            original_url,
        )
        alternate = ResolvedMedia(
            "https://default.googlevideo.com/second",
            "Final title",
            "Final channel",
            None,
            False,
            original_url,
        )
        self.resolver.resolve.return_value = primary
        self.resolver.resolve_with_strategy.return_value = alternate
        self.service.library_service = Mock()
        self.controller.play.side_effect = [
            MpvPlaybackError(
                PlaybackLoadResult(
                    loaded=False,
                    termination=PlaybackTermination.LOAD_FAILURE,
                    detail="end-file reason=error",
                )
            ),
            None,
        ]
        transitions = []
        self.service.add_state_listener(transitions.append)

        self.service.play(original_url)

        self.assertEqual(
            self.controller.play.call_args_list,
            [call(primary.stream_url), call(alternate.stream_url)],
        )
        self.resolver.resolve.assert_called_once_with(original_url)
        self.resolver.resolve_with_strategy.assert_called_once_with(
            original_url, YouTubeResolutionStrategy.DEFAULT
        )
        self.state_store.save.assert_called_once()
        self.service.library_service.record_play.assert_called_once_with(
            original_url, "Final title", "Final channel"
        )
        saved = self.state_store.save.call_args.args[0]
        self.assertEqual(saved.last_url, original_url)
        self.assertEqual(saved.current_url, original_url)
        self.assertEqual(saved.current_title, "Final title")
        self.assertNotIn("googlevideo", repr(saved))
        self.assertEqual(self.service.playback_state, PlaybackState.PLAYING)
        warning = self.service._logger.warning.call_args
        self.assertIn("default", warning.args[0])
        self.assertNotIn("googlevideo", repr(warning))
        self.assertEqual(
            transitions,
            [
                PlaybackState.RESOLVING,
                PlaybackState.LOADING,
                PlaybackState.RESOLVING,
                PlaybackState.LOADING,
                PlaybackState.PLAYING,
            ],
        )

    def test_recorded_youtube_load_failure_falls_back_to_android_after_default_fails(
        self,
    ):
        original_url = "https://www.youtube.com/watch?v=recorded"
        primary = ResolvedMedia(
            "https://web-embedded.googlevideo.com/first",
            "Primary title",
            "Primary channel",
            None,
            False,
            original_url,
        )
        default_alternate = ResolvedMedia(
            "https://default.googlevideo.com/second",
            "Default title",
            "Default channel",
            None,
            False,
            original_url,
        )
        android_alternate = ResolvedMedia(
            "https://android.googlevideo.com/third",
            "Final title",
            "Final channel",
            None,
            False,
            original_url,
        )
        self.resolver.resolve.return_value = primary
        self.resolver.resolve_with_strategy.side_effect = [
            default_alternate,
            android_alternate,
        ]
        self.service.library_service = Mock()
        self.controller.play.side_effect = [
            MpvPlaybackError(
                PlaybackLoadResult(
                    False, PlaybackTermination.LOAD_FAILURE, "end-file reason=error"
                )
            ),
            MpvPlaybackError(
                PlaybackLoadResult(
                    False, PlaybackTermination.LOAD_FAILURE, "end-file reason=error"
                )
            ),
            None,
        ]

        self.service.play(original_url)

        self.assertEqual(
            self.controller.play.call_args_list,
            [
                call(primary.stream_url),
                call(default_alternate.stream_url),
                call(android_alternate.stream_url),
            ],
        )
        self.assertEqual(
            self.resolver.resolve_with_strategy.call_args_list,
            [
                call(original_url, YouTubeResolutionStrategy.DEFAULT),
                call(original_url, YouTubeResolutionStrategy.ANDROID),
            ],
        )
        self.service.library_service.record_play.assert_called_once_with(
            original_url, "Final title", "Final channel"
        )
        saved = self.state_store.save.call_args.args[0]
        self.assertEqual(saved.current_title, "Final title")
        self.assertEqual(self.service.playback_state, PlaybackState.PLAYING)
        warning_messages = [
            entry.args[0] for entry in self.service._logger.warning.call_args_list
        ]
        self.assertTrue(any("default" in message for message in warning_messages))
        self.assertTrue(any("android" in message for message in warning_messages))

    def test_recorded_youtube_fallback_failure_stops_after_three_attempts(self):
        original_url = "https://youtu.be/recorded"
        primary = ResolvedMedia(
            "https://web.googlevideo.com/first",
            "Title",
            "Channel",
            None,
            False,
            original_url,
        )
        default_alternate = ResolvedMedia(
            "https://default.googlevideo.com/second",
            "Title",
            "Channel",
            None,
            False,
            original_url,
        )
        android_alternate = ResolvedMedia(
            "https://android.googlevideo.com/third",
            "Title",
            "Channel",
            None,
            False,
            original_url,
        )
        first_failure = MpvPlaybackError(
            PlaybackLoadResult(
                False, PlaybackTermination.LOAD_FAILURE, "end-file reason=error"
            )
        )
        second_failure = MpvPlaybackError(
            PlaybackLoadResult(
                False, PlaybackTermination.LOAD_FAILURE, "end-file reason=error"
            )
        )
        final_failure = MpvPlaybackError(
            PlaybackLoadResult(
                False, PlaybackTermination.TIMEOUT, "playback-restart was not observed"
            )
        )
        self.resolver.resolve.return_value = primary
        self.resolver.resolve_with_strategy.side_effect = [
            default_alternate,
            android_alternate,
        ]
        self.service.library_service = Mock()
        self.controller.play.side_effect = [
            first_failure,
            second_failure,
            final_failure,
        ]

        with self.assertRaises(MpvPlaybackError) as context:
            self.service.play(original_url)

        self.assertIs(context.exception, final_failure)
        self.assertEqual(self.controller.play.call_count, 3)
        self.assertEqual(self.resolver.resolve_with_strategy.call_count, 2)
        self.state_store.save.assert_not_called()
        self.service.library_service.record_play.assert_not_called()
        self.assertEqual(self.service.playback_state, PlaybackState.ERROR)
        self.assertEqual(
            self.service.last_diagnostic.termination,
            PlaybackTermination.TIMEOUT,
        )

    def test_failed_recorded_playback_is_clean_and_next_play_reuses_mpv(self):
        previous_url = "https://youtu.be/previous"
        recorded_url = "https://youtu.be/failing"
        next_url = "https://media.example/next.mp3"
        stored_state = [
            ApplicationState(
                last_url=previous_url,
                current_url=previous_url,
                current_title="Previous title",
                current_uploader="Previous channel",
                current_is_live=False,
            )
        ]

        def load_state():
            return stored_state[0]

        def save_state(state):
            stored_state[0] = state

        self.state_store.load.side_effect = load_state
        self.state_store.save.side_effect = save_state
        self.service.library_service = Mock()
        primary = ResolvedMedia(
            "https://primary.googlevideo.com/audio",
            "Failed title",
            "Failed channel",
            None,
            False,
            recorded_url,
        )
        alternate = ResolvedMedia(
            "https://alternate.googlevideo.com/audio",
            "Failed title",
            "Failed channel",
            None,
            False,
            recorded_url,
        )
        self.resolver.resolve.return_value = primary
        self.resolver.resolve_with_strategy.return_value = alternate
        load_failure = MpvPlaybackError(
            PlaybackLoadResult(
                False,
                PlaybackTermination.LOAD_FAILURE,
                "end-file reason=error",
            )
        )
        self.controller.play.side_effect = [load_failure, load_failure, None]

        with self.assertRaises(MpvPlaybackError):
            self.service.play(recorded_url)

        self.assertEqual(self.service.playback_state, PlaybackState.ERROR)
        self.assertEqual(stored_state[0].last_url, previous_url)
        self.assertIsNone(stored_state[0].current_url)
        self.assertIsNone(stored_state[0].current_title)
        self.assertIsNone(stored_state[0].current_uploader)
        self.assertIsNone(stored_state[0].current_is_live)
        self.assertNotIn("googlevideo", repr(stored_state[0]))
        self.assertEqual(self.service._recovery_attempts, 0)
        self.assertIsNone(self.service._stall_started_at)
        self.assertEqual(self.state_store.save.call_count, 1)
        self.service.library_service.record_play.assert_not_called()
        self.controller.shutdown.assert_not_called()
        self.controller.start.assert_not_called()
        self.controller.get_status.return_value = PlaybackStatus(
            running=True, idle=True
        )
        failed_status = self.service.status()
        self.assertTrue(failed_status.running)
        self.assertTrue(failed_status.idle)
        self.assertEqual(failed_status.playback_state, PlaybackState.ERROR)

        self.service.play(next_url)

        self.assertEqual(self.service.playback_state, PlaybackState.PLAYING)
        self.assertIsNone(self.service.last_diagnostic)
        self.assertEqual(
            self.controller.play.call_args_list,
            [
                call(primary.stream_url),
                call(alternate.stream_url),
                call(next_url),
            ],
        )
        self.service.library_service.record_play.assert_called_once_with(
            next_url, None, None
        )
        self.assertEqual(stored_state[0].last_url, next_url)
        self.assertEqual(stored_state[0].current_url, next_url)
        self.assertEqual(self.state_store.save.call_count, 2)

    def test_recorded_fallback_does_not_reuse_identical_temporary_url(self):
        original_url = "https://youtu.be/recorded"
        media = ResolvedMedia(
            "https://same.googlevideo.com/audio",
            None,
            None,
            None,
            False,
            original_url,
        )
        failure = MpvPlaybackError(
            PlaybackLoadResult(False, PlaybackTermination.LOAD_FAILURE)
        )
        self.resolver.resolve.return_value = media
        self.resolver.resolve_with_strategy.return_value = media
        self.controller.play.side_effect = failure

        with self.assertRaises(MpvPlaybackError):
            self.service.play(original_url)

        self.controller.play.assert_called_once_with(media.stream_url)
        self.state_store.save.assert_not_called()

    def test_stop_termination_does_not_trigger_recorded_fallback(self):
        original_url = "https://youtu.be/recorded"
        self.resolver.resolve.return_value = ResolvedMedia(
            "https://stream.example/recorded",
            None,
            None,
            None,
            False,
            original_url,
        )
        self.controller.play.side_effect = MpvPlaybackError(
            PlaybackLoadResult(False, PlaybackTermination.STOP)
        )

        with self.assertRaises(MpvPlaybackError):
            self.service.play(original_url)

        self.resolver.resolve_with_strategy.assert_not_called()
        self.controller.play.assert_called_once()

    def test_unrelated_recorded_error_does_not_trigger_fallback(self):
        original_url = "https://youtu.be/recorded"
        self.resolver.resolve.return_value = ResolvedMedia(
            "https://stream.example/recorded",
            None,
            None,
            None,
            False,
            original_url,
        )
        self.controller.play.side_effect = ValueError("unrelated")

        with self.assertRaises(ValueError):
            self.service.play(original_url)

        self.resolver.resolve_with_strategy.assert_not_called()

    def test_recorded_stale_socket_recovery_does_not_use_source_fallback(self):
        original_url = "https://youtu.be/recorded"
        self.resolver.resolve.return_value = ResolvedMedia(
            "https://stream.example/recorded",
            None,
            None,
            None,
            False,
            original_url,
        )
        self.controller.configure_buffering.side_effect = [
            MpvConnectionError("connection refused"),
            None,
        ]
        self.controller.recover_stale_socket.return_value = True

        self.service.play(original_url)

        self.controller.recover_stale_socket.assert_called_once_with()
        self.controller.play.assert_called_once_with(
            "https://stream.example/recorded"
        )
        self.resolver.resolve_with_strategy.assert_not_called()

    def test_live_load_failure_does_not_use_recorded_fallback(self):
        original_url = "https://youtu.be/live"
        self.resolver.resolve.return_value = ResolvedMedia(
            "https://stream.example/live",
            None,
            None,
            None,
            True,
            original_url,
            "m3u8_native",
        )
        self.controller.play.side_effect = MpvPlaybackError(
            PlaybackLoadResult(False, PlaybackTermination.LOAD_FAILURE)
        )

        with self.assertRaises(MpvPlaybackError):
            self.service.play(original_url)

        self.resolver.resolve_with_strategy.assert_not_called()

    def test_normal_eof_and_user_stop_are_not_playback_errors(self):
        self.service._transition(PlaybackState.PLAYING)
        self.service.handle_mpv_event({"event": "end-file", "reason": "eof"})
        self.assertEqual(self.service.playback_state, PlaybackState.IDLE)
        self.assertIsNone(self.service.last_diagnostic)

    def test_stop_cancels_resolution_before_it_can_load(self):
        url = "https://youtu.be/slow"

        def resolve(_url):
            self.service.stop()
            return ResolvedMedia(
                "https://stream.example/audio", None, None, None, False, url
            )

        self.resolver.resolve.side_effect = resolve

        self.service.play(url)

        self.controller.stop.assert_called_once_with()
        self.controller.play.assert_not_called()
        self.resolver.resolve_with_strategy.assert_not_called()
        self.assertEqual(self.service.playback_state, PlaybackState.IDLE)

        self.service._transition(PlaybackState.PLAYING)
        self.controller.stop.reset_mock()
        self.service.stop()
        self.service.handle_mpv_event({"event": "end-file", "reason": "stop"})
        self.assertEqual(self.service.playback_state, PlaybackState.IDLE)
        self.assertIsNone(self.service.last_diagnostic)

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
            logger=Mock(),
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

    def test_stale_socket_restarts_restores_preferences_and_retries_once(self):
        calls = []

        def configure(*_args):
            calls.append("configure")
            if len(calls) == 1:
                raise MpvConnectionError("connection refused")

        self.controller.configure_buffering.side_effect = configure
        self.controller.recover_stale_socket.return_value = True

        self.service.play("https://media.example/audio")

        self.assertEqual(calls, ["configure", "configure"])
        self.controller.recover_stale_socket.assert_called_once_with()
        self.controller.set_volume.assert_called_once_with(100.0)
        self.controller.set_speed.assert_called_once_with(1.0)
        self.controller.play.assert_called_once_with("https://media.example/audio")

    def test_unrelated_mpv_error_does_not_restart_or_loop(self):
        self.controller.configure_buffering.side_effect = MpvCommandError(
            ["set_property"], "invalid parameter"
        )

        with self.assertRaises(MpvCommandError):
            self.service.play("https://media.example/audio")

        self.controller.recover_stale_socket.assert_not_called()

    def test_stale_socket_retry_is_attempted_only_once(self):
        self.controller.configure_buffering.side_effect = MpvConnectionError(
            "connection refused"
        )
        self.controller.recover_stale_socket.return_value = True

        with self.assertRaises(MpvConnectionError):
            self.service.play("https://media.example/audio")

        self.assertEqual(self.controller.configure_buffering.call_count, 2)
        self.controller.recover_stale_socket.assert_called_once_with()


class LiveRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.now = [0.0]
        self.url = "https://www.youtube.com/watch?v=live"
        self.state = ApplicationState(
            last_url=self.url,
            current_url=self.url,
            current_title="Live",
            current_uploader="Channel",
            current_is_live=True,
        )
        self.state_store = Mock()
        self.state_store.load.return_value = self.state
        self.controller = Mock()
        self.controller.get_status.return_value = PlaybackStatus(
            running=True,
            idle=False,
            paused=False,
            paused_for_cache=True,
            cache_duration=0.0,
            cache_buffering_state=0.0,
        )
        self.resolver = Mock()
        self.resolver.resolve.return_value = ResolvedMedia(
            "https://fresh.googlevideo.com/audio",
            "Live",
            "Channel",
            None,
            True,
            self.url,
            "m3u8_native",
        )
        self.service = PlaybackService(
            self.controller,
            self.resolver,
            self.state_store,
            clock=lambda: self.now[0],
            logger=Mock(),
        )
        self.service._transition(PlaybackState.PLAYING)

        def confirm_recovery(*_args):
            self.controller.get_status.return_value = PlaybackStatus(
                running=True,
                idle=False,
                paused=False,
                paused_for_cache=False,
                cache_duration=4.0,
                cache_buffering_state=100.0,
            )

        self.controller.play.side_effect = confirm_recovery

    def test_sustained_empty_live_cache_re_resolves_original_url(self):
        self.service.monitor()
        self.assertEqual(self.service.playback_state, PlaybackState.BUFFERING)
        self.now[0] = 13.0

        self.service.monitor()

        self.resolver.resolve.assert_called_once_with(self.url)
        self.controller.play.assert_called_once_with(
            "https://fresh.googlevideo.com/audio", 3
        )
        self.assertEqual(self.service.playback_state, PlaybackState.PLAYING)

    def test_recovers_before_twelve_seconds_of_dead_air(self):
        self.service.monitor()
        self.assertEqual(self.service.playback_state, PlaybackState.BUFFERING)
        self.now[0] = 7.0

        self.service.monitor()

        self.resolver.resolve.assert_called_once_with(self.url)
        self.assertEqual(self.service.playback_state, PlaybackState.PLAYING)

    def test_successful_recovery_resets_consecutive_failure_count(self):
        fresh_media = self.resolver.resolve.return_value
        self.resolver.resolve.side_effect = [
            MediaExtractionError("temporary failure"),
            fresh_media,
            fresh_media,
        ]
        self.service.monitor()
        self.now[0] = 13.0
        self.service.monitor()
        self.assertEqual(self.service._recovery_attempts, 1)
        self.assertEqual(self.service.playback_state, PlaybackState.BUFFERING)

        self.now[0] = 16.0
        self.service.monitor()
        self.assertEqual(self.service._recovery_attempts, 0)
        self.assertEqual(self.service._next_recovery_at, 0.0)
        self.assertEqual(self.service.playback_state, PlaybackState.PLAYING)

        self.controller.get_status.return_value = PlaybackStatus(
            running=True,
            idle=False,
            paused=False,
            paused_for_cache=True,
            cache_duration=0.0,
            cache_buffering_state=0.0,
        )
        self.now[0] = 17.0
        self.service.monitor()
        self.now[0] = 30.0
        self.service.monitor()

        self.assertEqual(self.resolver.resolve.call_count, 3)
        attempts = [call.args[1] for call in self.service._logger.warning.call_args_list]
        self.assertEqual(attempts, [1, 2, 1])
        self.assertEqual(self.service.playback_state, PlaybackState.PLAYING)

    def test_momentary_buffering_does_not_trigger_recovery(self):
        self.service.monitor()
        self.now[0] = 5.0
        self.controller.get_status.return_value = PlaybackStatus(
            running=True,
            idle=False,
            paused=False,
            paused_for_cache=False,
            cache_duration=4.0,
            cache_buffering_state=100.0,
        )
        self.service.monitor()
        self.now[0] = 20.0
        self.controller.get_status.return_value = PlaybackStatus(
            running=True,
            idle=False,
            paused=False,
            paused_for_cache=True,
            cache_duration=0.0,
            cache_buffering_state=0.0,
        )

        self.service.monitor()

        self.resolver.resolve.assert_not_called()

    def test_consecutive_live_recovery_failures_are_bounded(self):
        self.resolver.resolve.side_effect = MediaExtractionError("unavailable")
        self.controller.play.side_effect = None
        self.service.monitor()
        for moment in (13.0, 16.0, 22.0, 40.0):
            self.now[0] = moment
            self.service.monitor()

        self.assertEqual(self.resolver.resolve.call_count, 3)
        self.assertEqual(self.service._recovery_attempts, 3)
        self.assertEqual(self.service.playback_state, PlaybackState.ERROR)


if __name__ == "__main__":
    unittest.main()
