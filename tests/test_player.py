import errno
import json
import socket
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

from jumatune.constants import ALLOWED_SPEEDS
from jumatune.player import (
    MpvCommandError,
    MpvController,
    MpvNotRunningError,
    MpvPlaybackError,
    MpvProtocolError,
    MpvStartError,
    PlaybackStatus,
)
from jumatune.playback import PlaybackLoadResult, PlaybackTermination


class FakeSocket:
    def __init__(self, responses=None, connect_error=None):
        self.responses = list(responses or [])
        self.connect_error = connect_error
        self.connected_to = None
        self.timeout = None
        self.sent = []
        self.closed = False

    def settimeout(self, timeout):
        self.timeout = timeout

    def connect(self, address):
        if self.connect_error:
            raise self.connect_error
        self.connected_to = address

    def sendall(self, payload):
        self.sent.append(payload)

    def recv(self, _size):
        response = self.responses.pop(0) if self.responses else b""
        if isinstance(response, BaseException):
            raise response
        return response

    def close(self):
        self.closed = True


class TimeoutWhenEmptySocket(FakeSocket):
    def recv(self, size):
        if self.responses:
            return super().recv(size)
        raise socket.timeout()


def successful_response(request_id=1, data=None):
    return (
        json.dumps(
            {"request_id": request_id, "error": "success", "data": data}
        ).encode("utf-8")
        + b"\n"
    )


class MpvControllerCommandTests(unittest.TestCase):
    def make_controller(self, fake_socket):
        socket_path = Path(self.temporary_directory.name) / "mpv.sock"
        socket_path.touch()
        return MpvController(
            socket_path=socket_path, socket_factory=lambda *_args: fake_socket
        )

    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.temporary_directory.cleanup()

    def test_send_command_ignores_event_and_returns_matching_response(self):
        event = b'{"event":"property-change"}\n'
        fake_socket = FakeSocket([event + successful_response(data=42)])
        controller = self.make_controller(fake_socket)

        result = controller.send_command(["get_property", "volume"])

        self.assertEqual(result, 42)
        sent_message = json.loads(fake_socket.sent[0].decode("utf-8"))
        self.assertEqual(sent_message["command"], ["get_property", "volume"])
        self.assertEqual(sent_message["request_id"], 1)
        self.assertTrue(fake_socket.closed)

    def test_send_command_reports_mpv_error(self):
        response = b'{"request_id":1,"error":"property unavailable"}\n'
        controller = self.make_controller(FakeSocket([response]))

        with self.assertRaises(MpvCommandError) as context:
            controller.send_command(["get_property", "path"])

        self.assertEqual(context.exception.error, "property unavailable")

    def test_send_command_rejects_invalid_json(self):
        controller = self.make_controller(FakeSocket([b"not-json\n"]))

        with self.assertRaises(MpvProtocolError):
            controller.send_command(["stop"])

    def test_missing_socket_is_reported_as_not_running(self):
        socket_path = Path(self.temporary_directory.name) / "missing.sock"
        fake_socket = FakeSocket(connect_error=FileNotFoundError())
        controller = MpvController(
            socket_path=socket_path, socket_factory=lambda *_args: fake_socket
        )

        with self.assertRaises(MpvNotRunningError):
            controller.pause()

    def test_playback_methods_send_expected_commands(self):
        controller = MpvController()
        controller.send_command = Mock()
        controller._send_load_and_confirm = Mock(
            return_value=PlaybackLoadResult(loaded=True, playback_started=True)
        )

        controller.play("https://media.example/audio")
        controller.pause()
        controller.resume()
        controller.stop()
        controller.set_volume(35)
        controller.set_speed(1.25)

        controller._send_load_and_confirm.assert_called_once_with(
            ["loadfile", "https://media.example/audio", "replace"]
        )
        self.assertEqual(
            controller.send_command.call_args_list,
            [
                call(["set_property", "pause", True]),
                call(["set_property", "pause", False]),
                call(["stop"]),
                call(["set_property", "volume", 35]),
                call(["set_property", "speed", 1.25]),
            ],
        )

    def test_hls_live_start_is_a_file_local_load_option(self):
        controller = MpvController()
        controller._send_load_and_confirm = Mock(
            return_value=PlaybackLoadResult(loaded=True, playback_started=True)
        )
        controller.play("https://stream.example/live.m3u8", hls_start_segments=5)
        controller._send_load_and_confirm.assert_called_once_with(
            [
                "loadfile",
                "https://stream.example/live.m3u8",
                "replace",
                "demuxer-lavf-o=live_start_index=-5",
            ]
        )

    def test_play_confirms_file_loaded_and_playback_restart(self):
        messages = b"".join(
            (
                b'{"event":"start-file"}\n',
                successful_response(request_id=1),
                b'{"event":"file-loaded"}\n',
                b'{"event":"playback-restart"}\n',
            )
        )
        controller = self.make_controller(FakeSocket([messages]))

        result = controller.play("https://media.example/audio")

        self.assertTrue(result.loaded)
        self.assertTrue(result.file_loaded)
        self.assertTrue(result.playback_started)

    def test_play_reports_timeout_after_command_acknowledgement(self):
        controller = self.make_controller(
            TimeoutWhenEmptySocket([successful_response(request_id=1)])
        )
        controller.load_timeout = 0.01
        controller.connection_timeout = 0.001

        with self.assertRaises(MpvPlaybackError) as context:
            controller.play("https://media.example/audio")

        self.assertEqual(
            context.exception.result.termination, PlaybackTermination.TIMEOUT
        )
        self.assertEqual(
            context.exception.result.detail,
            "playback-restart was not observed",
        )

    def test_play_reports_immediate_end_instead_of_success(self):
        messages = b"".join(
            (
                successful_response(request_id=1),
                b'{"event":"start-file"}\n',
                b'{"event":"end-file","reason":"error","file_error":"loading failed"}\n',
            )
        )
        controller = self.make_controller(FakeSocket([messages]))

        with self.assertRaises(MpvPlaybackError) as context:
            controller.play("https://media.example/audio")

        self.assertEqual(
            context.exception.result.termination,
            PlaybackTermination.LOAD_FAILURE,
        )
        self.assertEqual(
            context.exception.result.detail,
            "end-file reason=error; file_error=loading failed",
        )

    def test_play_distinguishes_eof_after_file_loaded(self):
        messages = b"".join(
            (
                b'{"event":"start-file"}\n',
                b'{"event":"file-loaded"}\n',
                successful_response(request_id=1),
                b'{"event":"end-file","reason":"eof"}\n',
            )
        )
        controller = self.make_controller(FakeSocket([messages]))

        with self.assertRaises(MpvPlaybackError) as context:
            controller.play("https://media.example/empty")

        self.assertEqual(context.exception.result.termination, PlaybackTermination.EOF)
        self.assertTrue(context.exception.result.file_loaded)

    def test_play_classifies_eof_before_file_loaded_as_immediate_end(self):
        messages = b"".join(
            (
                successful_response(request_id=1),
                b'{"event":"start-file"}\n',
                b'{"event":"end-file","reason":"eof"}\n',
            )
        )
        controller = self.make_controller(FakeSocket([messages]))

        with self.assertRaises(MpvPlaybackError) as context:
            controller.play("https://media.example/empty")

        self.assertEqual(
            context.exception.result.termination,
            PlaybackTermination.IMMEDIATE_END,
        )

    def test_unknown_end_file_reason_is_a_meaningful_load_failure(self):
        result = PlaybackLoadResult.from_end_file(
            {"event": "end-file", "reason": "unknown"}, file_loaded=False
        )

        self.assertEqual(result.termination, PlaybackTermination.LOAD_FAILURE)
        self.assertEqual(result.detail, "end-file reason=unknown")

    def test_volume_must_be_between_zero_and_one_hundred(self):
        controller = MpvController()

        with self.assertRaises(ValueError):
            controller.set_volume(101)

    def test_all_supported_speed_values_are_accepted(self):
        controller = MpvController()
        controller.send_command = Mock()

        for speed in ALLOWED_SPEEDS:
            controller.set_speed(speed)

        self.assertEqual(
            controller.send_command.call_args_list,
            [call(["set_property", "speed", speed]) for speed in ALLOWED_SPEEDS],
        )

    def test_unsupported_speed_value_is_rejected(self):
        controller = MpvController()
        controller.send_command = Mock()

        for speed in (0.49, 1.1, 2.01, True):
            with self.subTest(speed=speed):
                with self.assertRaises(ValueError) as context:
                    controller.set_speed(speed)
                self.assertIn("0.50", str(context.exception))
                self.assertIn("2.00", str(context.exception))
        controller.send_command.assert_not_called()

    def test_status_reports_not_running_without_querying_properties(self):
        controller = MpvController()
        controller.is_running = Mock(return_value=False)
        controller.send_command = Mock()

        status = controller.get_status()

        self.assertEqual(status, PlaybackStatus(running=False))
        controller.send_command.assert_not_called()

    def test_status_reads_basic_properties_and_allows_unavailable_values(self):
        controller = MpvController()
        controller.is_running = Mock(return_value=True)

        def command_result(command):
            values = {
                "pause": False,
                "idle-active": False,
                "volume": 55.0,
                "speed": 1.25,
                "path": "https://media.example/audio",
                "media-title": "Example",
                "time-pos": 12.5,
                "cache-pause-wait": 3.0,
                "cache-secs": 30.0,
                "demuxer-cache-duration": 9.0,
                "paused-for-cache": False,
                "cache-buffering-state": 100.0,
            }
            property_name = command[1]
            if property_name == "duration":
                raise MpvCommandError(command, "property unavailable")
            return values[property_name]

        controller.send_command = Mock(side_effect=command_result)

        status = controller.get_status()

        self.assertTrue(status.running)
        self.assertFalse(status.paused)
        self.assertEqual(status.volume, 55.0)
        self.assertEqual(status.speed, 1.25)
        self.assertEqual(status.media_title, "Example")
        self.assertIsNone(status.duration)
        self.assertEqual(status.cache_pause_wait, 3.0)
        self.assertEqual(status.cache_seconds, 30.0)
        self.assertEqual(status.cache_duration, 9.0)
        self.assertFalse(status.paused_for_cache)


class MpvControllerStartTests(unittest.TestCase):
    def test_start_builds_detached_mpv_command_and_waits_for_socket(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            process = Mock(pid=4321)
            process.poll.return_value = None
            process_factory = Mock(return_value=process)
            controller = MpvController(
                socket_path=Path(temporary_directory) / "runtime" / "mpv.sock",
                process_factory=process_factory,
            )
            controller.is_running = Mock(side_effect=[False, True])

            process_id = controller.start()

        self.assertEqual(process_id, 4321)
        command = process_factory.call_args.args[0]
        self.assertEqual(command[0], "mpv")
        self.assertIn("--idle=yes", command)
        self.assertIn("--no-video", command)
        self.assertIn("--cache=yes", command)
        self.assertIn("--cache-pause=yes", command)
        self.assertIn("--cache-pause-initial=yes", command)
        self.assertIn("--cache-pause-wait=3", command)
        self.assertIn("--cache-secs=15", command)
        self.assertTrue(
            any(option.startswith("--input-ipc-server=") for option in command)
        )
        self.assertTrue(process_factory.call_args.kwargs["start_new_session"])

    def test_start_reports_missing_executable(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            controller = MpvController(
                socket_path=Path(temporary_directory) / "mpv.sock",
                process_factory=Mock(side_effect=FileNotFoundError()),
            )
            controller.is_running = Mock(return_value=False)

            with self.assertRaises(MpvStartError) as context:
                controller.start()

        self.assertIn("was not found", str(context.exception))

    def test_start_refuses_to_delete_a_regular_file(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            socket_path = Path(temporary_directory) / "mpv.sock"
            socket_path.write_text("keep me", encoding="utf-8")
            controller = MpvController(socket_path=socket_path)
            controller.is_running = Mock(return_value=False)

            with self.assertRaises(MpvStartError):
                controller.start()

            self.assertEqual(socket_path.read_text(encoding="utf-8"), "keep me")

    def test_recover_stale_socket_starts_fresh_mpv(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            socket_path = Path(temporary_directory) / "mpv.sock"
            socket_path.touch()
            controller = MpvController(socket_path=socket_path)
            controller.is_running = Mock(return_value=False)
            controller.start = Mock(return_value=1234)

            with patch.object(Path, "is_socket", return_value=True):
                recovered = controller.recover_stale_socket()

        self.assertTrue(recovered)
        controller.start.assert_called_once_with()


class MpvControllerShutdownTests(unittest.TestCase):
    def test_normal_shutdown_sends_quit_and_removes_socket(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            socket_path = Path(temporary_directory) / "mpv.sock"
            socket_path.touch()
            controller = MpvController(socket_path=socket_path)
            controller.send_command = Mock()
            socket_stat = Mock(st_mode=stat.S_IFSOCK, st_dev=1, st_ino=2)

            with patch.object(Path, "lstat", return_value=socket_stat):
                controller.shutdown()

            controller.send_command.assert_called_once_with(["quit"])
            self.assertFalse(socket_path.exists())

    def test_missing_socket_is_already_stopped(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            socket_path = Path(temporary_directory) / "missing.sock"
            controller = MpvController(socket_path=socket_path)
            controller.send_command = Mock()

            controller.shutdown()

            controller.send_command.assert_not_called()

    def test_connection_refused_stale_socket_is_removed_without_retry(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            socket_path = Path(temporary_directory) / "mpv.sock"
            socket_path.touch()
            refused = ConnectionRefusedError(errno.ECONNREFUSED, "refused")
            socket_factory = Mock(return_value=FakeSocket(connect_error=refused))
            controller = MpvController(
                socket_path=socket_path,
                socket_factory=socket_factory,
            )
            socket_stat = Mock(st_mode=stat.S_IFSOCK, st_dev=1, st_ino=2)

            with patch.object(Path, "lstat", return_value=socket_stat):
                controller.shutdown()

            self.assertFalse(socket_path.exists())
            socket_factory.assert_called_once_with(socket.AF_UNIX, socket.SOCK_STREAM)

    def test_shutdown_never_deletes_a_regular_file(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            socket_path = Path(temporary_directory) / "mpv.sock"
            socket_path.write_text("keep me", encoding="utf-8")
            controller = MpvController(socket_path=socket_path)
            controller.send_command = Mock()

            controller.shutdown()

            controller.send_command.assert_not_called()
            self.assertEqual(socket_path.read_text(encoding="utf-8"), "keep me")


class MpvBufferingTests(unittest.TestCase):
    def test_runtime_buffering_uses_mpv_032_properties(self):
        controller = MpvController()
        controller.send_command = Mock()
        controller.configure_buffering(5.0, 15.0)
        self.assertEqual(
            controller.send_command.call_args_list,
            [
                call(["set_property", "cache-pause-wait", 5.0]),
                call(["set_property", "cache-secs", 15.0]),
            ],
        )


if __name__ == "__main__":
    unittest.main()
