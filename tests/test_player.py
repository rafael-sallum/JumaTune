import json
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, call

from jumatune.constants import ALLOWED_SPEEDS
from jumatune.player import (
    MpvCommandError,
    MpvController,
    MpvNotRunningError,
    MpvProtocolError,
    MpvStartError,
    PlaybackStatus,
)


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
        return self.responses.pop(0) if self.responses else b""

    def close(self):
        self.closed = True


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

        controller.play("https://media.example/audio")
        controller.pause()
        controller.resume()
        controller.stop()
        controller.set_volume(35)
        controller.set_speed(1.25)
        controller.shutdown()

        self.assertEqual(
            controller.send_command.call_args_list,
            [
                call(["loadfile", "https://media.example/audio", "replace"]),
                call(["set_property", "pause", True]),
                call(["set_property", "pause", False]),
                call(["stop"]),
                call(["set_property", "volume", 35]),
                call(["set_property", "speed", 1.25]),
                call(["quit"]),
            ],
        )

    def test_hls_live_start_is_a_file_local_load_option(self):
        controller = MpvController()
        controller.send_command = Mock()
        controller.play("https://stream.example/live.m3u8", hls_start_segments=5)
        controller.send_command.assert_called_once_with(
            [
                "loadfile",
                "https://stream.example/live.m3u8",
                "replace",
                "demuxer-lavf-o=live_start_index=-5",
            ]
        )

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
