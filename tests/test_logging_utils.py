import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from jumatune.logging_utils import default_log_path, sanitize_diagnostic


class LoggingUtilsTests(unittest.TestCase):
    def test_log_path_respects_xdg_state_home(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {"XDG_STATE_HOME": directory}):
                path = default_log_path()
        self.assertEqual(path, Path(directory) / "jumatune" / "jumatune.log")

    def test_temporary_googlevideo_url_is_removed_from_diagnostic(self):
        message = (
            "failed https://rr1.googlevideo.com/videoplayback?expire=123 "
            "for https://youtu.be/abc"
        )
        sanitized = sanitize_diagnostic(message)
        self.assertNotIn("googlevideo", sanitized)
        self.assertIn("https://youtu.be/abc", sanitized)


if __name__ == "__main__":
    unittest.main()
