"""Native Linux desktop shell using GTK4 + Libadwaita + WebKitGTK 6.0."""

from __future__ import annotations

import threading
from typing import Optional


def run_desktop_window(url: str, on_ready_picker_setter) -> int:
    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    gi.require_version("WebKit", "6.0")
    from gi.repository import Adw, Gdk, Gio, GLib, Gtk, WebKit

    HEADER_CSS = b"""
    headerbar.rg-header {
      min-height: 36px;
      padding: 0 6px;
      background-color: #11161d;
      color: #e6edf3;
      border-bottom: 1px solid #2a323f;
      box-shadow: none;
    }
    headerbar.rg-header .title {
      font-size: 12.5px;
      font-weight: 600;
    }
    headerbar.rg-header windowcontrols button {
      min-height: 24px;
      min-width: 24px;
    }
    """

    class RadicleGITWindow(Adw.ApplicationWindow):
        def __init__(self, app: Adw.Application) -> None:
            super().__init__(application=app, title="RadicleGIT")
            self.set_default_size(1440, 900)
            self.set_size_request(860, 560)
            self.set_resizable(True)

            # Sleek native titlebar: gives drag-to-move, double-click maximize,
            # minimize, maximize/restore, close, and native resize edges on Wayland & X11.
            self.window_title = Adw.WindowTitle(title="RadicleGIT", subtitle="")
            header = Adw.HeaderBar()
            header.add_css_class("rg-header")
            header.set_title_widget(self.window_title)
            header.set_show_start_title_buttons(True)
            header.set_show_end_title_buttons(True)

            settings = WebKit.Settings()
            settings.set_enable_developer_extras(True)
            settings.set_enable_javascript(True)
            settings.set_allow_file_access_from_file_urls(False)

            self.webview = WebKit.WebView(settings=settings)
            self.webview.set_vexpand(True)
            self.webview.set_hexpand(True)
            self.webview.connect("notify::title", self._on_title_changed)
            self.webview.load_uri(url)

            toolbar_view = Adw.ToolbarView()
            toolbar_view.add_top_bar(header)
            toolbar_view.set_content(self.webview)
            self.set_content(toolbar_view)

        def _on_title_changed(self, webview: WebKit.WebView, _pspec) -> None:
            t = webview.get_title() or "RadicleGIT"
            self.set_title(t)
            if " — " in t:
                main_t, sub_t = t.split(" — ", 1)
                self.window_title.set_title(main_t)
                self.window_title.set_subtitle(sub_t)
            else:
                self.window_title.set_title(t)
                self.window_title.set_subtitle("")

        def pick_path(self, mode: str = "folder", title: str = "Select Directory") -> Optional[str]:
            done = threading.Event()
            result: dict[str, Optional[str]] = {"path": None}

            def _open() -> bool:
                dialog = Gtk.FileDialog()
                dialog.set_title(title or "Select Directory")

                def _cb(dlg: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
                    try:
                        if mode == "file":
                            f = dlg.open_finish(res)
                        else:
                            f = dlg.select_folder_finish(res)
                        if f:
                            result["path"] = f.get_path()
                    except Exception:
                        result["path"] = None
                    finally:
                        done.set()

                if mode == "file":
                    dialog.open(self, None, _cb)
                else:
                    dialog.select_folder(self, None, _cb)
                return False

            GLib.idle_add(_open)
            done.wait(timeout=300)
            return result["path"]

    class RadicleGITApp(Adw.Application):
        def __init__(self) -> None:
            super().__init__(
                application_id="io.github.rwnicholas.RadicleGIT",
                flags=Gio.ApplicationFlags.NON_UNIQUE,
            )
            self.win: Optional[RadicleGITWindow] = None

        def do_activate(self) -> None:
            style_mgr = Adw.StyleManager.get_default()
            style_mgr.set_color_scheme(Adw.ColorScheme.PREFER_DARK)
            provider = Gtk.CssProvider()
            provider.load_from_data(HEADER_CSS)
            display = Gdk.Display.get_default()
            if display:
                Gtk.StyleContext.add_provider_for_display(
                    display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
                )
            if not self.win:
                self.win = RadicleGITWindow(self)
                on_ready_picker_setter(self.win.pick_path)
            self.win.present()

    app = RadicleGITApp()
    return app.run(None)
