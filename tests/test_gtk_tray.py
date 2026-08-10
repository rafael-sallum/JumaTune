import os
import unittest
from unittest.mock import Mock, patch

from jumatune.gtk_tray import GtkTrayApplication, run_tray
from jumatune.library import FavoriteItem, HistoryItem
from jumatune.tray import TrayDependencyError, TrayViewState


class FakeMenu:
    def __init__(self):
        self.items = []

    def append(self, item):
        self.items.append(item)

    def show_all(self):
        pass


class FakeMenuItem:
    def __init__(self, label=None):
        self.label = label
        self.submenu = None
        self.active = False
        self.sensitive = True

    def connect(self, *_args):
        pass

    def set_submenu(self, submenu):
        self.submenu = submenu

    def set_active(self, active):
        self.active = active

    def get_active(self):
        return self.active

    def set_sensitive(self, sensitive):
        self.sensitive = sensitive


class FakeRadioMenuItem:
    @staticmethod
    def new_with_label_from_widget(_group, label):
        return FakeMenuItem(label)


class FakeGtk:
    Menu = FakeMenu
    MenuItem = FakeMenuItem
    SeparatorMenuItem = FakeMenuItem
    RadioMenuItem = FakeRadioMenuItem


class GtkTrayStartupTests(unittest.TestCase):
    def test_missing_graphical_session_is_reported_before_gtk_initialization(self):
        with patch.dict(
            os.environ, {"DISPLAY": "", "WAYLAND_DISPLAY": ""}, clear=False
        ):
            with self.assertRaises(TrayDependencyError) as context:
                run_tray(Mock(), Mock(), Mock())

        self.assertIn("no graphical session", str(context.exception))


class GtkTraySubmenuTests(unittest.TestCase):
    def test_dynamic_groups_remain_real_child_submenus(self):
        application = GtkTrayApplication.__new__(GtkTrayApplication)
        application.Gtk = FakeGtk
        application._updating_menu = False
        application.volume_item = FakeMenuItem("Volume")
        application.speed_item = FakeMenuItem("Velocidade")
        application.favorites_item = FakeMenuItem("Favoritos")
        application.recent_item = FakeMenuItem("Recentes")
        snapshot = TrayViewState(
            status_label="Example",
            pause_label="Pausar",
            pause_enabled=True,
            stop_enabled=True,
            replay_enabled=True,
            volume=60.0,
            speed=1.0,
            favorites=(FavoriteItem("https://example/f", "Favorite"),),
            recent_items=(HistoryItem("https://example/r", "Recent"),),
        )

        application._rebuild_volume_menu(snapshot.volume)
        application._rebuild_speed_menu(snapshot.speed)
        application._rebuild_favorites_menu(snapshot)
        application._rebuild_recent_menu(snapshot)

        for parent in (
            application.volume_item,
            application.speed_item,
            application.favorites_item,
            application.recent_item,
        ):
            self.assertIsInstance(parent.submenu, FakeMenu)
        self.assertIn(
            "Favorite",
            [item.label for item in application.favorites_item.submenu.items],
        )
        self.assertIn(
            "Recent", [item.label for item in application.recent_item.submenu.items]
        )


if __name__ == "__main__":
    unittest.main()
