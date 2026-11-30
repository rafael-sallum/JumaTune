import os
import unittest
from unittest.mock import Mock, patch

from jumatune.gtk_tray import (
    GtkTrayApplication,
    configure_url_dialog,
    present_url_dialog,
    run_tray,
)
from jumatune.library import FavoriteItem, HistoryItem
from jumatune.tray import TrayDependencyError, TrayViewState


class FakeMenu:
    def __init__(self):
        self.items = []

    def append(self, item):
        self.items.append(item)

    def show_all(self):
        pass

    def connect(self, *_args):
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

    def set_label(self, label):
        self.label = label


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
            new_url_enabled=True,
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

    def test_main_menu_has_no_replay_item(self):
        application = GtkTrayApplication.__new__(GtkTrayApplication)
        application.Gtk = FakeGtk
        application.menu = FakeMenu()
        for name, label in (
            ("status_item", "Nada tocando"),
            ("pause_item", "Pausar"),
            ("stop_item", "Parar"),
            ("new_url_item", "Nova URL"),
            ("add_favorite_item", "Adicionar aos favoritos"),
            ("favorites_item", "Favoritos"),
            ("recent_item", "Recentes"),
            ("volume_item", "Volume"),
            ("speed_item", "Velocidade"),
            ("quit_item", "Sair"),
        ):
            setattr(application, name, FakeMenuItem(label))

        application._build_menu()

        labels = [item.label for item in application.menu.items]
        self.assertNotIn("Reproduzir novamente", labels)
        self.assertIn("Recentes", labels)
        self.assertIn("Favoritos", labels)


class GtkTrayRefreshTests(unittest.TestCase):
    def _make_application(self):
        application = GtkTrayApplication.__new__(GtkTrayApplication)
        application.Gtk = FakeGtk
        application._updating_menu = False
        application._last_volume = None
        application._last_speed = None
        application._last_favorites_snapshot = None
        application._last_recent_items = None
        for name, label in (
            ("status_item", None),
            ("pause_item", "Pausar"),
            ("stop_item", "Parar"),
            ("new_url_item", "Nova URL"),
            ("add_favorite_item", "Adicionar aos favoritos"),
            ("favorites_item", "Favoritos"),
            ("recent_item", "Recentes"),
            ("volume_item", "Volume"),
            ("speed_item", "Velocidade"),
        ):
            setattr(application, name, FakeMenuItem(label))
        return application

    def _snapshot(
        self,
        status_label="Example",
        volume=60.0,
        speed=1.0,
        favorites=(),
        recent_items=(),
        remove_favorite_enabled=False,
    ):
        return TrayViewState(
            status_label=status_label,
            pause_label="Pausar",
            pause_enabled=True,
            stop_enabled=True,
            new_url_enabled=True,
            volume=volume,
            speed=speed,
            remove_favorite_enabled=remove_favorite_enabled,
            favorites=favorites,
            recent_items=recent_items,
        )

    def test_unchanged_preferences_keep_open_submenus_across_refreshes(self):
        application = self._make_application()
        application._apply_snapshot(self._snapshot(status_label="00:00:01"))
        volume_submenu = application.volume_item.submenu
        speed_submenu = application.speed_item.submenu
        favorites_submenu = application.favorites_item.submenu
        recent_submenu = application.recent_item.submenu

        application._apply_snapshot(self._snapshot(status_label="00:00:02"))

        self.assertIs(application.volume_item.submenu, volume_submenu)
        self.assertIs(application.speed_item.submenu, speed_submenu)
        self.assertIs(application.favorites_item.submenu, favorites_submenu)
        self.assertIs(application.recent_item.submenu, recent_submenu)
        self.assertEqual(application.status_item.label, "00:00:02")

    def test_changed_volume_rebuilds_only_the_volume_submenu(self):
        application = self._make_application()
        application._apply_snapshot(self._snapshot(volume=60.0))
        speed_submenu = application.speed_item.submenu
        favorites_submenu = application.favorites_item.submenu
        recent_submenu = application.recent_item.submenu
        volume_submenu = application.volume_item.submenu

        application._apply_snapshot(self._snapshot(volume=80.0))

        self.assertIsNot(application.volume_item.submenu, volume_submenu)
        self.assertIs(application.speed_item.submenu, speed_submenu)
        self.assertIs(application.favorites_item.submenu, favorites_submenu)
        self.assertIs(application.recent_item.submenu, recent_submenu)

    def test_changed_favorites_rebuild_only_the_favorites_submenu(self):
        application = self._make_application()
        application._apply_snapshot(self._snapshot())
        volume_submenu = application.volume_item.submenu
        speed_submenu = application.speed_item.submenu
        recent_submenu = application.recent_item.submenu
        favorites_submenu = application.favorites_item.submenu

        application._apply_snapshot(
            self._snapshot(favorites=(FavoriteItem("https://example/f", "Favorite"),))
        )

        self.assertIsNot(application.favorites_item.submenu, favorites_submenu)
        self.assertIs(application.volume_item.submenu, volume_submenu)
        self.assertIs(application.speed_item.submenu, speed_submenu)
        self.assertIs(application.recent_item.submenu, recent_submenu)


class UrlDialogConfigurationTests(unittest.TestCase):
    def test_dialog_is_wide_centered_focused_and_enter_uses_default_action(self):
        dialog = Mock()
        entry = Mock()
        gtk = Mock()
        gtk.WindowPosition.CENTER_ALWAYS = "center"
        gtk.ResponseType.OK = "ok"

        configure_url_dialog(dialog, entry, gtk)

        dialog.set_default_size.assert_called_once_with(520, -1)
        dialog.set_position.assert_called_once_with("center")
        dialog.set_keep_above.assert_called_once_with(True)
        dialog.set_default_response.assert_called_once_with("ok")
        entry.set_activates_default.assert_called_once_with(True)

        present_url_dialog(dialog, entry)
        dialog.show_all.assert_called_once_with()
        entry.grab_focus.assert_called_once_with()
        dialog.present.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
