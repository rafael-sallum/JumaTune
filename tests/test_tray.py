import unittest
from unittest.mock import Mock

from jumatune.application import ApplicationPlaybackStatus, PlaybackPreferences
from jumatune.library import FavoriteItem, HistoryItem
from jumatune.player import MpvError, PlaybackStatus
from jumatune.playback import PlaybackState
from jumatune.state import ApplicationState
from jumatune.tray import (
    TrayController,
    VOLUME_CHOICES,
    format_status_label,
    format_playback_time,
    pause_action_label,
)


class TrayPresentationTests(unittest.TestCase):
    def test_volume_choices_cover_ten_through_one_hundred_percent(self):
        self.assertEqual(
            VOLUME_CHOICES,
            tuple(float(value) for value in range(10, 101, 10)),
        )

    def test_pause_label_reflects_current_status(self):
        self.assertEqual(
            pause_action_label(PlaybackStatus(running=True, paused=False)), "Pausar"
        )
        self.assertEqual(
            pause_action_label(PlaybackStatus(running=True, paused=True)), "Retomar"
        )

    def test_status_prefers_persisted_youtube_metadata(self):
        status = PlaybackStatus(
            running=True,
            idle=False,
            media_url="https://rr.googlevideo.com/audio",
            media_title="videoplayback",
        )
        state = ApplicationState(
            current_title="lofi hip hop radio", current_uploader="Lofi Girl"
        )

        label = format_status_label(status, state)

        self.assertEqual(label, "Lofi Girl — lofi hip hop radio\n▶ Reproduzindo")
        self.assertNotIn("googlevideo", label)

    def test_status_reports_idle_and_paused_states(self):
        self.assertEqual(
            format_status_label(
                PlaybackStatus(running=True, idle=True), ApplicationState()
            ),
            "Nada tocando",
        )
        self.assertEqual(
            format_status_label(
                PlaybackStatus(
                    running=True, idle=False, paused=True, media_title="Example"
                ),
                ApplicationState(),
            ),
            "Example\n⏸ Pausado",
        )

    def test_status_never_uses_googlevideo_media_title_without_metadata(self):
        label = format_status_label(
            PlaybackStatus(
                running=True,
                idle=False,
                media_url="https://rr.googlevideo.com/audio",
                media_title="https://rr.googlevideo.com/audio",
            ),
            ApplicationState(),
        )

        self.assertEqual(label, "Reproduzindo\n▶ Reproduzindo")

    def test_state_labels_recorded_progress_and_live_formatting(self):
        self.assertEqual(
            format_status_label(
                ApplicationPlaybackStatus(
                    running=True, playback_state=PlaybackState.RESOLVING
                )
            ),
            "Resolvendo URL...",
        )
        recorded = ApplicationPlaybackStatus(
            running=True,
            playback_state=PlaybackState.PLAYING,
            idle=False,
            title="Lofi Beats",
            uploader="Channel",
            position=522,
            duration=1431,
        )
        self.assertEqual(
            format_status_label(recorded),
            "Channel — Lofi Beats\n▶ 08:42 / 23:51",
        )
        live = ApplicationPlaybackStatus(
            running=True,
            playback_state=PlaybackState.PAUSED,
            idle=False,
            paused=True,
            title="Live",
            is_live=True,
            duration=34,
        )
        self.assertEqual(format_status_label(live), "Live\n⏸ LIVE")
        self.assertEqual(format_playback_time(3661), "1:01:01")


class TrayControllerTests(unittest.TestCase):
    def setUp(self):
        self.mpv_controller = Mock()
        self.playback_service = Mock()
        self.playback_service.preferences.return_value = PlaybackPreferences(30.0, 1.25)
        self.library_service = Mock()
        self.library_service.favorites.return_value = []
        self.library_service.history.return_value = []
        self.state_store = Mock()
        self.state_store.load.return_value = ApplicationState(
            last_url="https://youtu.be/abc",
            volume=30.0,
            speed=1.25,
            current_url="https://youtu.be/abc",
            current_title="Example",
        )
        self.mpv_controller.get_status.return_value = PlaybackStatus(
            running=True, idle=False, paused=False, media_title="Example"
        )
        self.playback_service.status.return_value = ApplicationPlaybackStatus(
            running=True,
            playback_state=PlaybackState.PLAYING,
            idle=False,
            paused=False,
            title="Example",
        )
        self.errors = []
        self.quit_handler = Mock()
        self.tray = TrayController(
            self.mpv_controller,
            self.playback_service,
            self.state_store,
            self.errors.append,
            self.quit_handler,
            self.library_service,
        )

    def test_snapshot_enables_new_url_when_no_operation_is_running(self):
        snapshot = self.tray.snapshot()

        self.assertTrue(snapshot.new_url_enabled)
        self.assertEqual(snapshot.volume, 30.0)
        self.assertEqual(snapshot.speed, 1.25)

        self.playback_service.status.return_value = ApplicationPlaybackStatus(
            running=True, playback_state=PlaybackState.LOADING
        )
        snapshot = self.tray.snapshot()

        self.assertFalse(snapshot.new_url_enabled)
        self.assertTrue(snapshot.stop_enabled)

    def test_buffering_and_recovery_labels_have_correct_sensitivity(self):
        self.playback_service.status.return_value = ApplicationPlaybackStatus(
            running=True,
            playback_state=PlaybackState.BUFFERING,
            idle=False,
            paused=False,
            title="Live",
            is_live=True,
        )
        buffering = self.tray.snapshot()
        self.assertIn("Bufferizando", buffering.status_label)
        self.assertTrue(buffering.pause_enabled)
        self.assertTrue(buffering.stop_enabled)

        self.playback_service.status.return_value = ApplicationPlaybackStatus(
            running=True,
            playback_state=PlaybackState.RECOVERING,
            idle=False,
            title="Live",
            is_live=True,
        )
        recovering = self.tray.snapshot()
        self.assertEqual(recovering.status_label, "Reconectando live...")
        self.assertFalse(recovering.pause_enabled)
        self.assertTrue(recovering.stop_enabled)
        self.assertFalse(recovering.new_url_enabled)

    def test_error_keeps_new_url_available_and_disables_playback_actions(self):
        self.playback_service.status.return_value = ApplicationPlaybackStatus(
            running=True,
            playback_state=PlaybackState.ERROR,
            idle=False,
            last_error="Falha ao reproduzir.",
        )

        snapshot = self.tray.snapshot()

        self.assertFalse(snapshot.pause_enabled)
        self.assertFalse(snapshot.stop_enabled)
        self.assertTrue(snapshot.new_url_enabled)

    def test_toggle_pause_pauses_when_playing(self):
        self.assertTrue(self.tray.toggle_pause())

        self.playback_service.pause.assert_called_once_with()
        self.playback_service.resume.assert_not_called()

    def test_toggle_pause_resumes_when_paused(self):
        self.playback_service.status.return_value = ApplicationPlaybackStatus(
            running=True,
            playback_state=PlaybackState.PAUSED,
            idle=False,
            paused=True,
        )

        self.assertTrue(self.tray.toggle_pause())

        self.playback_service.resume.assert_called_once_with()
        self.playback_service.pause.assert_not_called()

    def test_replay_delegates_to_playback_service(self):
        self.assertTrue(self.tray.replay())

        self.playback_service.replay.assert_called_once_with()

    def test_new_url_delegates_to_playback_service(self):
        self.assertTrue(self.tray.play_url("  https://youtu.be/abc  "))

        self.playback_service.play.assert_called_once_with("https://youtu.be/abc")

    def test_empty_url_is_reported_without_calling_service(self):
        self.assertFalse(self.tray.play_url("  "))

        self.playback_service.play.assert_not_called()
        self.assertIn("URL", self.errors[0])

    def test_volume_and_speed_delegate_to_playback_service(self):
        self.assertTrue(self.tray.select_volume(40.0))
        self.assertTrue(self.tray.select_speed(1.5))

        self.playback_service.set_volume.assert_called_once_with(40.0)
        self.playback_service.set_speed.assert_called_once_with(1.5)

    def test_snapshot_contains_favorites_recents_and_add_state(self):
        favorite = FavoriteItem("https://example/f", "Favorite")
        recent = HistoryItem("https://example/r", "Recent")
        self.library_service.favorites.return_value = [favorite]
        self.library_service.history.return_value = [recent]
        snapshot = self.tray.snapshot()
        self.assertEqual(snapshot.favorites, (favorite,))
        self.assertEqual(snapshot.recent_items, (recent,))
        self.assertTrue(snapshot.favorite_enabled)

        self.library_service.favorites.return_value = [
            FavoriteItem("https://youtu.be/abc", "Example")
        ]
        snapshot = self.tray.snapshot()
        self.assertFalse(snapshot.favorite_enabled)
        self.assertTrue(snapshot.remove_favorite_enabled)

    def test_add_and_remove_current_favorite_delegate_to_library(self):
        self.assertTrue(self.tray.add_current_favorite())
        self.library_service.add_favorite.assert_called_once_with(
            "https://youtu.be/abc", "Example", None
        )
        self.library_service.remove_favorite.return_value = True
        self.assertTrue(self.tray.remove_current_favorite())
        self.library_service.remove_favorite.assert_called_once_with(
            "https://youtu.be/abc"
        )

    def test_play_favorite_and_recent_use_normal_playback_flow(self):
        favorite = FavoriteItem("https://youtu.be/f", "F")
        recent = HistoryItem("https://youtu.be/r", "R")
        self.assertTrue(self.tray.play_favorite(favorite))
        self.assertTrue(self.tray.play_recent(recent))
        self.assertEqual(
            [call.args[0] for call in self.playback_service.play.call_args_list],
            [favorite.url, recent.url],
        )

    def test_clear_history_delegates_to_library(self):
        self.assertTrue(self.tray.clear_history())
        self.library_service.clear_history.assert_called_once_with()

    def test_expected_errors_are_reported_without_escaping(self):
        self.playback_service.replay.side_effect = MpvError("mpv failed")

        succeeded = self.tray.replay()

        self.assertFalse(succeeded)
        self.assertEqual(self.errors, ["mpv failed"])

    def test_startup_delegates_to_idempotent_service_start(self):
        self.assertTrue(self.tray.startup())

        self.playback_service.ensure_started.assert_called_once_with()

    def test_stop_keeps_service_and_tray_alive(self):
        self.assertTrue(self.tray.stop())

        self.playback_service.stop.assert_called_once_with()
        self.quit_handler.assert_not_called()

    def test_shutdown_stops_mpv_and_always_quits(self):
        succeeded = self.tray.shutdown()

        self.assertTrue(succeeded)
        self.playback_service.cancel_pending.assert_called_once_with()
        self.mpv_controller.shutdown.assert_called_once_with()
        self.mpv_controller.is_running.assert_not_called()
        self.quit_handler.assert_called_once_with()

    def test_shutdown_error_is_reported_and_still_quits(self):
        self.mpv_controller.shutdown.side_effect = MpvError("shutdown failed")

        succeeded = self.tray.shutdown()

        self.assertFalse(succeeded)
        self.assertEqual(self.errors, ["shutdown failed"])
        self.quit_handler.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
