import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import Mock, patch

from jumatune import __version__
from jumatune.cli import main
from jumatune.diagnostics import (
    DiagnosticCheck,
    collect_diagnostics,
    format_diagnostics,
    run_doctor,
)


class DiagnosticsTests(unittest.TestCase):
    def test_public_version_is_0_7_0(self):
        self.assertEqual(__version__, "0.7.0")

    @patch("jumatune.diagnostics.ConfigStore")
    @patch("jumatune.diagnostics._desktop_checks")
    @patch("jumatune.diagnostics._command_version")
    def test_collects_headless_and_desktop_dependencies(
        self, command_version, desktop_checks, config_store_class
    ):
        command_version.side_effect = ["mpv 0.32.0", "2026.01.01"]
        desktop_checks.return_value = [
            DiagnosticCheck("GTK 3", True, "3.24.0"),
            DiagnosticCheck("AppIndicator", True, "AyatanaAppIndicator3"),
        ]
        config_store_class.return_value.path = "/tmp/config.json"

        checks = collect_diagnostics()

        by_name = {check.name: check for check in checks}
        self.assertTrue(by_name["Python"].ok)
        self.assertEqual(by_name["mpv"].detail, "mpv 0.32.0")
        self.assertEqual(by_name["yt-dlp"].detail, "2026.01.01")
        self.assertTrue(by_name["GTK 3"].ok)
        self.assertIn("mpv.sock", by_name["mpv IPC"].detail)
        self.assertIn("jumatune.log", by_name["Playback log"].detail)
        config_store_class.return_value.load.assert_called_once_with()

    def test_doctor_fails_for_missing_required_dependency(self):
        checks = [
            DiagnosticCheck("Python", True, "3.8.10"),
            DiagnosticCheck("mpv", False, "not found"),
            DiagnosticCheck("mpv IPC", True, "/tmp/socket", required=False),
        ]
        output = io.StringIO()
        with patch("jumatune.diagnostics.collect_diagnostics", return_value=checks):
            with redirect_stdout(output):
                exit_code = run_doctor()

        self.assertEqual(exit_code, 1)
        self.assertIn("JumaTune 0.7.0", output.getvalue())
        self.assertIn("MISSING", format_diagnostics(checks))

    def test_cli_doctor_does_not_construct_playback_dependencies(self):
        with patch("jumatune.diagnostics.run_doctor", return_value=0) as doctor:
            exit_code = main(
                ["doctor"],
                controller_factory=Mock(
                    side_effect=AssertionError("controller must stay lazy")
                ),
            )

        self.assertEqual(exit_code, 0)
        doctor.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
