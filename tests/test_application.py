import unittest
from unittest.mock import Mock

from jumatune.application import NoLastUrlError, PlaybackService
from jumatune.player import MpvCommandError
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

    def test_play_persists_original_youtube_url_after_resolved_url_plays(self):
        original_url = "https://www.youtube.com/watch?v=abc"
        self.resolver.resolve.return_value = ResolvedMedia(
            stream_url="https://rr.example.googlevideo.com/audio",
            title="Example",
            uploader=None,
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

    def test_play_does_not_persist_direct_googlevideo_url(self):
        temporary_url = "https://rr1.googlevideo.com/videoplayback?expire=123"

        self.service.play(temporary_url)

        self.controller.play.assert_called_once_with(temporary_url)
        self.state_store.load.assert_not_called()
        self.state_store.save.assert_not_called()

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


if __name__ == "__main__":
    unittest.main()

