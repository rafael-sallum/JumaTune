import os
import unittest
from unittest.mock import Mock, patch

from jumatune.gtk_tray import run_tray
from jumatune.tray import TrayDependencyError


class GtkTrayStartupTests(unittest.TestCase):
    def test_missing_graphical_session_is_reported_before_gtk_initialization(self):
        with patch.dict(
            os.environ, {"DISPLAY": "", "WAYLAND_DISPLAY": ""}, clear=False
        ):
            with self.assertRaises(TrayDependencyError) as context:
                run_tray(Mock(), Mock(), Mock())

        self.assertIn("no graphical session", str(context.exception))


if __name__ == "__main__":
    unittest.main()
