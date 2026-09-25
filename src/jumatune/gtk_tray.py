"""GTK 3 and AppIndicator adapter for the toolkit-independent tray logic."""

import math
import os
import threading
from typing import Any, Callable, List, Optional, Tuple

from .application import PlaybackService
from .constants import ALLOWED_SPEEDS
from .library import LibraryService, item_label
from .player import MpvController
from .state import StateStore
from .tray import (
    TrayController,
    TrayDependencyError,
    TrayViewState,
    VOLUME_CHOICES,
)


def load_desktop_modules() -> Tuple[Any, Any, Any]:
    """Load GTK and prefer Ayatana AppIndicator with a legacy fallback."""

    try:
        import gi
    except ImportError as error:
        raise TrayDependencyError(
            "PyGObject is unavailable; install python3-gi and gir1.2-gtk-3.0"
        ) from error

    try:
        gi.require_version("Gtk", "3.0")
        from gi.repository import GLib, Gtk
    except (ImportError, ValueError) as error:
        raise TrayDependencyError(
            "GTK 3 bindings are unavailable; install gir1.2-gtk-3.0"
        ) from error

    try:
        gi.require_version("AyatanaAppIndicator3", "0.1")
        from gi.repository import AyatanaAppIndicator3 as AppIndicator
    except (ImportError, ValueError):
        try:
            gi.require_version("AppIndicator3", "0.1")
            from gi.repository import AppIndicator3 as AppIndicator
        except (ImportError, ValueError) as error:
            raise TrayDependencyError(
                "AppIndicator bindings are unavailable; install "
                "gir1.2-ayatanaappindicator3-0.1"
            ) from error

    return Gtk, GLib, AppIndicator


def configure_url_dialog(dialog: Any, entry: Any, gtk_module: Any) -> None:
    """Apply predictable URL-window geometry and default-action behavior."""

    dialog.set_default_size(520, -1)
    dialog.set_position(gtk_module.WindowPosition.CENTER_ALWAYS)
    dialog.set_keep_above(True)
    dialog.set_default_response(gtk_module.ResponseType.OK)
    entry.set_placeholder_text("https://www.youtube.com/watch?v=...")
    entry.set_activates_default(True)


def present_url_dialog(dialog: Any, entry: Any) -> None:
    """Show the URL dialog predictably and focus its only input field."""

    dialog.show_all()
    entry.grab_focus()
    dialog.present()


class GtkTrayApplication:
    """Render JumaTune's menu and dialogs with GTK 3 and AppIndicator."""

    _REFRESH_INTERVAL_SECONDS = 10
    _ACTIVE_MONITOR_INTERVAL_SECONDS = 2

    def __init__(
        self,
        controller: MpvController,
        playback_service: PlaybackService,
        state_store: StateStore,
        gtk_module: Any,
        glib_module: Any,
        appindicator_module: Any,
        library_service: Optional[LibraryService],
    ) -> None:
        self.Gtk = gtk_module
        self.GLib = glib_module
        self.AppIndicator = appindicator_module
        self._updating_menu = False
        self.controller = controller
        self.playback_service = playback_service
        self._event_stop = threading.Event()
        self._monitor_running = False
        self._idle_monitor_ticks = 0
        self._last_volume: Optional[float] = None
        self._last_speed: Optional[float] = None
        self._last_favorites_snapshot: Optional[Tuple[Any, Any]] = None
        self._last_recent_items: Optional[Tuple[Any, ...]] = None

        self.tray_controller = TrayController(
            controller=controller,
            playback_service=playback_service,
            state_store=state_store,
            error_reporter=self._queue_error,
            quit_handler=self.Gtk.main_quit,
            library_service=library_service,
        )
        self.menu = self.Gtk.Menu()
        self.status_item = self.Gtk.MenuItem(label="Nada tocando")
        self.pause_item = self.Gtk.MenuItem(label="Pausar")
        self.stop_item = self.Gtk.MenuItem(label="Parar")
        self.new_url_item = self.Gtk.MenuItem(label="Nova URL")
        self.add_favorite_item = self.Gtk.MenuItem(label="Adicionar aos favoritos")
        self.favorites_item = self.Gtk.MenuItem(label="Favoritos")
        self.recent_item = self.Gtk.MenuItem(label="Recentes")
        self.volume_item = self.Gtk.MenuItem(label="Volume")
        self.speed_item = self.Gtk.MenuItem(label="Velocidade")
        self.quit_item = self.Gtk.MenuItem(label="Sair")
        self._build_menu()
        self.playback_service.add_state_listener(self._on_playback_state_changed)

        self.indicator = self.AppIndicator.Indicator.new(
            "jumatune",
            "jumatune",
            self.AppIndicator.IndicatorCategory.APPLICATION_STATUS,
        )
        self.indicator.set_status(self.AppIndicator.IndicatorStatus.ACTIVE)
        self.indicator.set_menu(self.menu)

    def run(self) -> int:
        """Ensure playback is ready and run until the user exits."""

        startup_succeeded = self.tray_controller.startup()
        self.refresh_menu(report_errors=startup_succeeded)
        self.GLib.timeout_add_seconds(
            self._ACTIVE_MONITOR_INTERVAL_SECONDS, self._on_periodic_refresh
        )
        self._start_event_listener()
        self.Gtk.main()
        self._event_stop.set()
        return 0

    def _build_menu(self) -> None:
        header_item = self.Gtk.MenuItem(label="JumaTune")
        header_item.set_sensitive(False)
        self.status_item.set_sensitive(False)

        self.menu.append(header_item)
        self.menu.append(self.Gtk.SeparatorMenuItem())
        self.menu.append(self.status_item)
        self.menu.append(self.pause_item)
        self.menu.append(self.stop_item)
        self.menu.append(self.Gtk.SeparatorMenuItem())
        self.menu.append(self.new_url_item)
        self.menu.append(self.add_favorite_item)
        self.menu.append(self.favorites_item)
        self.menu.append(self.recent_item)
        self.menu.append(self.volume_item)
        self.menu.append(self.speed_item)
        self.menu.append(self.Gtk.SeparatorMenuItem())
        self.menu.append(self.quit_item)

        self.pause_item.connect("activate", self._on_toggle_pause)
        self.stop_item.connect("activate", self._on_stop)
        self.new_url_item.connect("activate", self._on_new_url)
        self.add_favorite_item.connect("activate", self._on_add_favorite)
        self.quit_item.connect("activate", self._on_quit)

        self.menu.show_all()
        self.menu.connect("show", self._on_menu_show)

    def refresh_menu(self, report_errors: bool = True) -> None:
        """Refresh labels, sensitivity, and checked preference values."""

        snapshot = self.tray_controller.snapshot(report_errors=report_errors)
        if snapshot is None:
            return
        self._apply_snapshot(snapshot)

    def _apply_snapshot(self, snapshot: TrayViewState) -> None:
        self.status_item.set_label(snapshot.status_label)
        self.pause_item.set_label(snapshot.pause_label)
        self.pause_item.set_sensitive(snapshot.pause_enabled)
        self.stop_item.set_sensitive(snapshot.stop_enabled)
        self.new_url_item.set_sensitive(snapshot.new_url_enabled)
        self.favorites_item.set_sensitive(snapshot.new_url_enabled)
        self.recent_item.set_sensitive(snapshot.new_url_enabled)
        self.add_favorite_item.set_sensitive(snapshot.favorite_enabled)

        favorites_snapshot = (snapshot.favorites, snapshot.remove_favorite_enabled)
        self._updating_menu = True
        try:
            if snapshot.volume != self._last_volume:
                self._rebuild_volume_menu(snapshot.volume)
                self._last_volume = snapshot.volume
            if snapshot.speed != self._last_speed:
                self._rebuild_speed_menu(snapshot.speed)
                self._last_speed = snapshot.speed
            if favorites_snapshot != self._last_favorites_snapshot:
                self._rebuild_favorites_menu(snapshot)
                self._last_favorites_snapshot = favorites_snapshot
            if snapshot.recent_items != self._last_recent_items:
                self._rebuild_recent_menu(snapshot)
                self._last_recent_items = snapshot.recent_items
        finally:
            self._updating_menu = False

    def _rebuild_volume_menu(self, current_volume: float) -> None:
        values: List[float] = list(VOLUME_CHOICES)
        if not any(math.isclose(value, current_volume) for value in values):
            values.append(current_volume)
            values.sort()
        submenu = self._build_radio_menu(
            values,
            current_volume,
            lambda value: "{:g}%".format(value),
            self._on_volume_toggled,
        )
        self.volume_item.set_submenu(submenu)

    def _rebuild_speed_menu(self, current_speed: float) -> None:
        submenu = self._build_radio_menu(
            list(ALLOWED_SPEEDS),
            current_speed,
            lambda value: "{:.2f}x".format(value),
            self._on_speed_toggled,
        )
        self.speed_item.set_submenu(submenu)

    def _build_radio_menu(
        self,
        values: List[float],
        current_value: float,
        label_factory: Callable[[float], str],
        callback: Callable[..., None],
    ) -> Any:
        submenu = self.Gtk.Menu()
        group_item = None
        for value in values:
            item = self.Gtk.RadioMenuItem.new_with_label_from_widget(
                group_item, label_factory(value)
            )
            if group_item is None:
                group_item = item
            item.connect("toggled", callback, value)
            item.set_active(math.isclose(value, current_value))
            submenu.append(item)
        submenu.show_all()
        return submenu

    def _rebuild_favorites_menu(self, snapshot: TrayViewState) -> None:
        submenu = self.Gtk.Menu()
        for favorite in snapshot.favorites:
            item = self.Gtk.MenuItem(label=item_label(favorite))
            item.connect("activate", self._on_play_favorite, favorite)
            submenu.append(item)
        if snapshot.favorites:
            submenu.append(self.Gtk.SeparatorMenuItem())
        remove_item = self.Gtk.MenuItem(label="Remover favorito atual")
        remove_item.set_sensitive(snapshot.remove_favorite_enabled)
        remove_item.connect("activate", self._on_remove_favorite)
        submenu.append(remove_item)
        submenu.show_all()
        self.favorites_item.set_submenu(submenu)

    def _rebuild_recent_menu(self, snapshot: TrayViewState) -> None:
        submenu = self.Gtk.Menu()
        for recent in snapshot.recent_items:
            item = self.Gtk.MenuItem(label=item_label(recent))
            item.connect("activate", self._on_play_recent, recent)
            submenu.append(item)
        if snapshot.recent_items:
            submenu.append(self.Gtk.SeparatorMenuItem())
        clear_item = self.Gtk.MenuItem(label="Limpar histórico")
        clear_item.set_sensitive(bool(snapshot.recent_items))
        clear_item.connect("activate", self._on_clear_history)
        submenu.append(clear_item)
        submenu.show_all()
        self.recent_item.set_submenu(submenu)

    def _on_menu_show(self, _menu: Any) -> None:
        self.refresh_menu()

    def _on_periodic_refresh(self) -> bool:
        if self.playback_service.playback_state.value in ("idle", "error"):
            self._idle_monitor_ticks += 1
            if (
                self._idle_monitor_ticks * self._ACTIVE_MONITOR_INTERVAL_SECONDS
                < self._REFRESH_INTERVAL_SECONDS
            ):
                return True
            self._idle_monitor_ticks = 0
        else:
            self._idle_monitor_ticks = 0
        self._run_monitor_in_background()
        return True

    def _on_toggle_pause(self, _item: Any) -> None:
        self._run_ui_action(self.tray_controller.toggle_pause)

    def _on_stop(self, _item: Any) -> None:
        self._run_ui_action(self.tray_controller.stop)

    def _on_add_favorite(self, _item: Any) -> None:
        self._run_ui_action(self.tray_controller.add_current_favorite)

    def _on_remove_favorite(self, _item: Any) -> None:
        self._run_ui_action(self.tray_controller.remove_current_favorite)

    def _on_play_favorite(self, _item: Any, favorite: Any) -> None:
        self._run_in_background(lambda: self.tray_controller.play_favorite(favorite))

    def _on_play_recent(self, _item: Any, recent: Any) -> None:
        self._run_in_background(lambda: self.tray_controller.play_recent(recent))

    def _on_clear_history(self, _item: Any) -> None:
        dialog = self.Gtk.MessageDialog(
            parent=None,
            flags=self.Gtk.DialogFlags.MODAL,
            message_type=self.Gtk.MessageType.QUESTION,
            buttons=self.Gtk.ButtonsType.YES_NO,
            text="Limpar histórico recente?",
        )
        dialog.format_secondary_text("Os favoritos e a última URL serão mantidos.")
        confirmed = dialog.run() == self.Gtk.ResponseType.YES
        dialog.destroy()
        if confirmed:
            self._run_ui_action(self.tray_controller.clear_history)

    def _on_volume_toggled(self, item: Any, value: float) -> None:
        if item.get_active() and not self._updating_menu:
            self._run_ui_action(lambda: self.tray_controller.select_volume(value))

    def _on_speed_toggled(self, item: Any, value: float) -> None:
        if item.get_active() and not self._updating_menu:
            self._run_ui_action(lambda: self.tray_controller.select_speed(value))

    def _on_new_url(self, _item: Any) -> None:
        dialog = self.Gtk.Dialog(
            title="JumaTune — Nova URL", flags=self.Gtk.DialogFlags.MODAL
        )
        dialog.add_button("Cancelar", self.Gtk.ResponseType.CANCEL)
        dialog.add_button("Reproduzir", self.Gtk.ResponseType.OK)

        entry = self.Gtk.Entry()
        configure_url_dialog(dialog, entry, self.Gtk)
        content_area = dialog.get_content_area()
        content_area.set_border_width(12)
        content_area.pack_start(entry, True, True, 0)
        present_url_dialog(dialog, entry)

        while True:
            response = dialog.run()
            if response != self.Gtk.ResponseType.OK:
                dialog.destroy()
                return
            url = entry.get_text().strip()
            if url:
                dialog.destroy()
                self._run_in_background(lambda: self.tray_controller.play_url(url))
                return
            self._show_error("Informe uma URL para reproduzir.")

    def _on_quit(self, _item: Any) -> None:
        self._event_stop.set()
        self._run_ui_action(self.tray_controller.shutdown, refresh=False)

    def _run_ui_action(self, action: Callable[[], bool], refresh: bool = True) -> None:
        try:
            action()
        except Exception as error:
            self._queue_error(str(error) or error.__class__.__name__)
        if refresh:
            self.refresh_menu()

    def _run_in_background(self, action: Callable[[], bool]) -> None:
        def worker() -> None:
            try:
                action()
            except Exception as error:
                self._queue_error(str(error) or error.__class__.__name__)
            finally:
                self.GLib.idle_add(self.refresh_menu)

        thread = threading.Thread(target=worker, name="jumatune-action", daemon=True)
        thread.start()
        self.GLib.idle_add(self.refresh_menu, False)

    def _on_playback_state_changed(self, _state: Any) -> None:
        """Schedule rendering without making the playback core depend on GLib."""

        self.GLib.idle_add(self.refresh_menu, False)

    def _run_monitor_in_background(self) -> None:
        if self._monitor_running:
            return
        self._monitor_running = True

        def worker() -> None:
            try:
                self.playback_service.monitor()
            except Exception:
                pass
            finally:
                self._monitor_running = False
                self.GLib.idle_add(self.refresh_menu, False)

        threading.Thread(
            target=worker, name="jumatune-monitor", daemon=True
        ).start()

    def _start_event_listener(self) -> None:
        def worker() -> None:
            while not self._event_stop.is_set():
                try:
                    self.controller.listen_events(
                        self.playback_service.handle_mpv_event, self._event_stop
                    )
                except Exception:
                    if self._event_stop.wait(1.0):
                        return

        threading.Thread(
            target=worker, name="jumatune-mpv-events", daemon=True
        ).start()

    def _queue_error(self, message: str) -> None:
        if threading.current_thread() is threading.main_thread():
            self._show_error(message)
        else:
            self.GLib.idle_add(self._show_error, message)

    def _show_error(self, message: str) -> bool:
        dialog = self.Gtk.MessageDialog(
            parent=None,
            flags=self.Gtk.DialogFlags.MODAL,
            message_type=self.Gtk.MessageType.ERROR,
            buttons=self.Gtk.ButtonsType.OK,
            text="JumaTune",
        )
        dialog.format_secondary_text(message)
        dialog.run()
        dialog.destroy()
        return False


def run_tray(
    controller: MpvController,
    playback_service: PlaybackService,
    state_store: StateStore,
    library_service: Optional[LibraryService] = None,
) -> int:
    """Load desktop bindings and run the GTK tray application."""

    if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
        raise TrayDependencyError(
            "could not initialize GTK; no graphical session found"
        )
    Gtk, GLib, AppIndicator = load_desktop_modules()
    init_result = Gtk.init_check()
    initialized = init_result[0] if isinstance(init_result, tuple) else init_result
    if not initialized:
        raise TrayDependencyError(
            "could not initialize GTK; no graphical session found"
        )
    application = GtkTrayApplication(
        controller,
        playback_service,
        state_store,
        Gtk,
        GLib,
        AppIndicator,
        library_service,
    )
    return application.run()
