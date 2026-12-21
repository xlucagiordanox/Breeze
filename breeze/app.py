"""Breeze application window: GTK4 + VTE tabbed terminal.

Architecture
------------
- One Gtk.Application window holds a Gtk.Notebook (tabs).
- Each tab is a Vte.Terminal running its own PTY shell instance, so tabs are
  fully independent terminals sharing one window (and one opacity setting).
- Themes are applied by building an ANSI palette + default colors from
  breeze.themes and pushing them into every Vte.Terminal.
- Window transparency is done with a Gtk4 surface opacity approach:
  we use a Gtk.Window with CSS-backed background and set the surface
  opacity via "opacity" property when available, falling back to a
  translucent background color on compositors without surface opacity.
- i18n: all menu labels come from breeze.locales.t(); default language is
  English (breeze/locales/en.json).

Key bindings
------------
- Ctrl+Shift+T   new tab
- Ctrl+W         close current tab
- Ctrl+PageUp / Ctrl+PageDown  previous / next tab
- Ctrl+Shift+C / Ctrl+Shift+V  copy / paste
- Ctrl+= / Ctrl+-  font size increase / decrease
- Ctrl+L         reset (clear) terminal
"""

import os
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Vte", "3.91")
gi.require_version("Gdk", "4.0")

from gi.repository import GLib, Gdk, Gio, Gtk, Vte, Pango  # noqa: E402

from breeze import config as cfg_mod
from breeze import locales
from breeze import themes as themes_mod

APP_ID = "io.github.xlucagiordanox.Breeze"


class TerminalTab(Gtk.Box):
    """A single terminal instance shown inside one notebook tab.

    Owns one Vte.Terminal with its own PTY. Exposes apply_theme(),
    set_font(), set_opacity() helpers used by the main window.
    """

    def __init__(self, app: "BreezeApp", title: str = ""):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.app = app
        self.cfg = app.cfg
        self.title = title

        # --- VTE terminal widget -------------------------------------
        self.terminal = Vte.Terminal()
        self.terminal.set_scrollback_lines(self.cfg["scrollback_lines"])
        self.terminal.set_scroll_on_output(True)
        self.terminal.set_scroll_on_keystroke(True)
        self.terminal.set_mouse_autohide(True)
        self.terminal.set_hexpand(True)
        self.terminal.set_vexpand(True)

        # Spawn a shell. Prefer configured shell, then $SHELL, then /bin/bash.
        shell = self.cfg.get("shell") or os.environ.get("SHELL") or "/bin/bash"
        self._spawn(shell)

        # Right-click menu on the terminal: copy/paste/clear.
        self._install_context_menu()

        self.append(self.terminal)

    def _spawn(self, shell: str) -> None:
        """Spawn the PTY for this terminal instance.

        Tries several spawn_async signatures since VTE bindings vary across
        versions: first with child_setup=None, then with an empty spawn-flags
        call, and finally with a full environment list.
        """
        home = os.environ.get("HOME", os.path.expanduser("~"))
        env_list = [f"{k}={v}" for k, v in os.environ.items()]

        attempts = (
            # (envv, child_setup, timeout, cancellable, callback, user_data)
            ([], None, -1, None, self._on_spawn_finished, None),
            ([], None, -1, None, self._on_spawn_finished, b""),
            (env_list, None, -1, None, self._on_spawn_finished, None),
            (env_list, None, -1, None, self._on_spawn_finished, b""),
        )
        last_exc = None
        for envv, child_setup, timeout, cancellable, callback, user_data in attempts:
            try:
                self.terminal.spawn_async(
                    Vte.PtyFlags.DEFAULT,
                    home,
                    [shell],
                    envv,
                    GLib.SpawnFlags.DEFAULT,
                    child_setup,
                    timeout,
                    cancellable,
                    callback,
                    user_data,
                )
                return
            except TypeError as exc:
                last_exc = exc
                continue
        # All signatures failed: show a dialog and keep the tab alive.
        try:
            self.show_error_dialog(f"Cannot spawn shell: {last_exc}")
        except Exception:
            pass

    def show_error_dialog(self, message: str) -> None:
        """Minimal error dialog (replaces missing GTK error helper)."""
        dialog = Gtk.AlertDialog()
        dialog.set_modal(True)
        dialog.set_message("Breeze")
        dialog.set_detail(message)
        dialog.show(self.app.window)

    def _on_spawn_finished(self, _pid, _error, _user_data=None):
        """Called when the child process exits: remove the tab."""
        self.app.close_tab(self)

    def _install_context_menu(self) -> None:
        """Simple right-click popup with copy / paste / clear actions."""
        menu = Gio.Menu()
        menu.append("Copy", "win.copy")
        menu.append("Paste", "win.paste")
        menu.append("Clear", "win.reset")
        popover = Gtk.PopoverMenu.new_from_model(menu)
        popover.set_parent(self.terminal)
        self.terminal.set_context_menu(popover.get_native())

    # --- theme / font helpers ----------------------------------------

    def apply_theme(self, theme: dict) -> None:
        """Push theme colors into this terminal instance."""
        try:
            fg = Gdk.RGBA()
            fg.parse(theme["fg"])
            bg = Gdk.RGBA()
            bg.parse(theme["bg"])
            cursor = Gdk.RGBA()
            cursor.parse(theme["cursor"])

            palette = []
            for color in theme["palette"]:
                rgba = Gdk.RGBA()
                rgba.parse(color)
                palette.append(rgba)

            self.terminal.set_colors(fg, bg, palette)
            self.terminal.set_cursor_color(cursor)
            self.terminal.set_cursor_blink_mode(Vte.CursorBlinkMode.ON)
        except Exception:
            # Never let a theme change crash the terminal.
            pass

    def set_font(self, font_desc: str) -> None:
        """Apply a Pango font description string (e.g. 'Monospace 11')."""
        try:
            font = Pango.FontDescription.from_string(font_desc)
            self.terminal.set_font(font)
        except Exception:
            pass

    def set_opacity(self, opacity: float) -> None:
        """Per-tab opacity hook (window-level opacity is applied by app)."""
        # Opacity is a window property in GTK4; nothing per-tab to do here.
        pass

    def apply_opacity(self, opacity: float) -> None:
        """Alias kept for symmetry with apply_theme(); window-level only."""
        self.set_opacity(opacity)


class BreezeApp(Gtk.Application):
    """Main application: window, notebook tabs, menus, theme/language."""

    def __init__(self):
        super().__init__(application_id=APP_ID,
                         flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.cfg = cfg_mod.load_config()
        self.window = None
        self.notebook = None
        self._tab_counter = 0

    # ------------------------------------------------------------------
    # Application lifecycle
    # ------------------------------------------------------------------

    def do_startup(self):
        Gtk.Application.do_startup(self)
        locales.set_language(self.cfg.get("language", "en"))
        self._build_actions()
        self._install_css()

    def do_activate(self):
        if self.window is None:
            self._build_window()
        self.window.present()

    # ------------------------------------------------------------------
    # Actions (menus + accelerators)
    # ------------------------------------------------------------------

    def _build_actions(self):
        actions = {
            "new_tab": self.action_new_tab,
            "close_tab": self.action_close_tab,
            "next_tab": self.action_next_tab,
            "previous_tab": self.action_previous_tab,
            "copy": self._vte_copy,
            "paste": self._vte_paste,
            "select_all": self._vte_select_all,
            "reset": self._vte_reset,
            "font_bigger": lambda *_: self._change_font(+1),
            "font_smaller": lambda *_: self._change_font(-1),
            "quit": self._quit,
            "about": self._show_about,
        }
        for name, cb in actions.items():
            act = Gio.SimpleAction.new(name, None)
            act.connect("activate", cb)
            self.add_action(act)

        # Theme radio actions: one per theme id.
        for tid in themes_mod.list_themes():
            act = Gio.SimpleAction.new(f"theme-{tid}", None)
            act.connect("activate", self._make_theme_cb(tid))
            self.add_action(act)

        # Language radio actions: one per language code.
        for lang in locales.available_languages():
            act = Gio.SimpleAction.new(f"lang-{lang}", None)
            act.connect("activate", self._make_language_cb(lang))
            self.add_action(act)

    def _make_theme_cb(self, tid):
        def cb(*_args):
            self._apply_theme(tid)
        return cb

    def _make_language_cb(self, lang):
        def cb(*_args):
            locales.set_language(lang)
            self.cfg["language"] = lang
            cfg_mod.save_config(self.cfg)
            # Rebuild the menu bar so labels refresh instantly.
            self._rebuild_menu()
        return cb

    def _build_menu_model(self):
        """Build the GMenu model with translated labels (default: English)."""
        menu = Gio.Menu()

        file_section = Gio.Menu()
        file_section.append(locales.t("new_tab"), "win.new_tab")
        file_section.append(locales.t("close_tab"), "win.close_tab")
        file_section.append(None)  # separator
        file_section.append(locales.t("quit"), "win.quit")
        menu.append_section(None, file_section)

        edit_section = Gio.Menu()
        edit_section.append(locales.t("copy"), "win.copy")
        edit_section.append(locales.t("paste"), "win.paste")
        edit_section.append(locales.t("select_all"), "win.select_all")
        menu.append_section(None, edit_section)

        view_section = Gio.Menu()
        view_section.append(locales.t("next_tab"), "win.next_tab")
        view_section.append(locales.t("previous_tab"), "win.previous_tab")
        view_section.append(None)
        view_section.append(locales.t("font_size_increase"), "win.font_bigger")
        view_section.append(locales.t("font_size_decrease"), "win.font_smaller")
        view_section.append(locales.t("reset"), "win.reset")
        view_section.append(None)

        # Theme submenu (radio-style actions).
        theme_menu = Gio.Menu()
        for tid in themes_mod.list_themes():
            theme_menu.append(themes_mod.get_theme(tid)["name"],
                              f"win.theme-{tid}")
        theme_section = Gio.Menu()
        theme_section.append_submenu(locales.t("theme"), theme_menu)
        view_section.append_section(None, theme_section)

        # Language submenu.
        lang_menu = Gio.Menu()
        for lang in locales.available_languages():
            lang_menu.append(lang.upper(), f"win.lang-{lang}")
        lang_section = Gio.Menu()
        lang_section.append_submenu(locales.t("language"), lang_menu)
        view_section.append_section(None, lang_section)

        menu.append_section(None, view_section)

        help_section = Gio.Menu()
        help_section.append(locales.t("about"), "win.about")
        menu.append_section(None, help_section)

        return menu

    def _rebuild_menu(self):
        """Replace the menu model so labels refresh instantly on language change."""
        if getattr(self, "_menu_button", None) is not None:
            self._menu_button.set_menu_model(self._build_menu_model())

    # ------------------------------------------------------------------
    # Window construction
    # ------------------------------------------------------------------

    def _build_window(self):
        win = Gtk.ApplicationWindow(application=self)
        w, h = self.cfg["window_size"]
        win.set_default_size(int(w), int(h))
        win.set_title("Breeze")

        # GTK4 has no window menu bar: build a GMenu and show it inside a
        # Gtk.HeaderBar via a MenuButton (labels come from breeze.locales).
        header = Gtk.HeaderBar()
        header.set_show_title_buttons(True)
        menu_button = Gtk.MenuButton()
        menu_button.set_icon_name("open-menu-symbolic")
        menu_button.set_menu_model(self._build_menu_model())
        self._menu_button = menu_button
        header.pack_start(menu_button)
        win.set_titlebar(header)

        self.notebook = Gtk.Notebook()
        self.notebook.set_scrollable(True)
        win.set_child(self.notebook)

        # Keyboard shortcuts.
        self._install_shortcuts(win)

        # Close button behavior: last tab closes the window.
        win.connect("close-request", self._on_close_request)

        self.window = win
        self._apply_theme(self.cfg["theme"])
        self.add_new_tab()

    def _install_shortcuts(self, win):
        """Ctrl-based accelerators for tab management."""
        shortcuts = [
            ("<Primary><Shift>t", "win.new_tab"),
            ("<Primary>w", "win.close_tab"),
            ("<Primary>Page_Down", "win.next_tab"),
            ("<Primary>Page_Up", "win.previous_tab"),
            ("<Primary><Shift>c", "win.copy"),
            ("<Primary><Shift>v", "win.paste"),
            ("<Primary>equal", "win.font_bigger"),
            ("<Primary>minus", "win.font_smaller"),
            ("<Primary>l", "win.reset"),
            ("<Primary>q", "win.quit"),
        ]
        for accel, action_name in shortcuts:
            key = Gtk.ShortcutController()
            trigger = Gtk.ShortcutTrigger.parse_string(accel)
            action = Gtk.CallbackAction.new(lambda *_: self._activate_action(action_name))
            shortcut = Gtk.Shortcut.new(trigger, action)
            key.add_shortcut(shortcut)
            win.add_controller(key)

    def _activate_action(self, action_name):
        action = self.lookup_action(action_name)
        action.activate(None)

    # ------------------------------------------------------------------
    # Tab management
    # ------------------------------------------------------------------

    def add_new_tab(self):
        self._tab_counter += 1
        tab = TerminalTab(self, title=locales.t("window_title_tab_template",
                                                n=self._tab_counter))
        tab.apply_theme(themes_mod.get_theme(self.cfg["theme"]))
        tab.set_font(self.cfg["font"])
        tab.apply_opacity(self.cfg["opacity"])

        idx = self.notebook.append_page(tab, tab_label_widget(tab))
        self.notebook.set_current_page(idx)
        tab.terminal.grab_focus()
        self._update_window_title()

    def close_tab(self, tab):
        """Remove a tab; called by VTE when the child shell exits."""
        if self.notebook is None:
            return
        page = None
        for i in range(self.notebook.get_n_pages()):
            if self.notebook.get_nth_page(i) is tab:
                page = i
                break
        if page is not None:
            # GTK4 Notebook uses remove_page(); keep a fallback for other APIs.
            if hasattr(self.notebook, "remove_page"):
                self.notebook.remove_page(page)
            elif hasattr(self.notebook, "disconnect_page"):
                self.notebook.disconnect_page(page)
        if self.notebook.get_n_pages() == 0:
            # Last tab closed: quit the app.
            self._quit()

    def _current_tab(self):
        if self.notebook is None or self.notebook.get_n_pages() == 0:
            return None
        return self.notebook.get_nth_page(self.notebook.get_current_page())

    def action_new_tab(self, *_):
        self.add_new_tab()

    def action_close_tab(self, *_):
        tab = self._current_tab()
        if tab is not None:
            self.close_tab(tab)

    def action_next_tab(self, *_):
        if self.notebook and self.notebook.get_n_pages() > 0:
            self.notebook.set_current_page(
                (self.notebook.get_current_page() + 1) % self.notebook.get_n_pages())
            self._update_window_title()
            self._current_tab().terminal.grab_focus()

    def action_previous_tab(self, *_):
        if self.notebook and self.notebook.get_n_pages() > 0:
            n = self.notebook.get_n_pages()
            self.notebook.set_current_page(
                (self.notebook.get_current_page() - 1) % n)
            self._update_window_title()
            self._current_tab().terminal.grab_focus()

    def _update_window_title(self):
        if self.window is None or self.notebook is None:
            return
        n = self.notebook.get_n_pages()
        if n == 0:
            self.window.set_title("Breeze")
        else:
            self.window.set_title(f"Breeze — {locales.t('terminal')} ({n})")

    # ------------------------------------------------------------------
    # VTE actions
    # ------------------------------------------------------------------

    def _vte_copy(self, *_):
        tab = self._current_tab()
        if tab:
            tab.terminal.copy_clipboard_format(Vte.Format.TEXT)

    def _vte_paste(self, *_):
        tab = self._current_tab()
        if tab:
            tab.terminal.paste_clipboard()

    def _vte_select_all(self, *_):
        tab = self._current_tab()
        if tab:
            tab.terminal.select_all()

    def _vte_reset(self, *_):
        tab = self._current_tab()
        if tab:
            tab.terminal.reset(True, True)

    def _change_font(self, delta):
        """Increase/decrease font size by `delta` points."""
        try:
            desc = Pango.FontDescription.from_string(self.cfg["font"])
            size = desc.get_size() / Pango.SCALE
            size = max(6, size + delta)
            family = desc.get_family().to_string() or "Monospace"
            self.cfg["font"] = f"{family} {int(size)}"
            cfg_mod.save_config(self.cfg)
            tab = self._current_tab()
            if tab:
                tab.set_font(self.cfg["font"])
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Theme / transparency
    # ------------------------------------------------------------------

    def _apply_theme(self, theme_id):
        theme = themes_mod.get_theme(theme_id)
        self.cfg["theme"] = theme_id
        cfg_mod.save_config(self.cfg)
        tab = self._current_tab()
        if tab:
            tab.apply_theme(theme)
        self._apply_opacity(self.cfg["opacity"])

    def _apply_opacity(self, opacity):
        """Apply window transparency.

        GTK4: Gtk.Window exposes an 'opacity' property on some platforms;
        where unsupported we fall back to a translucent CSS background so
        the user still sees transparency via the compositor.
        """
        opacity = max(0.0, min(1.0, float(opacity)))
        self.cfg["opacity"] = opacity
        cfg_mod.save_config(self.cfg)
        if self.window is None:
            return
        try:
            self.window.set_opacity(opacity)
        except Exception:
            # Fallback: translucent background via CSS provider.
            provider = Gtk.CssProvider()
            alpha = opacity
            provider.load_from_string(
                f"window {{ opacity: {alpha}; }}"
            )
            Gtk.StyleContext.add_provider_for_display(
                Gdk.Display.get_default(),
                provider,
                Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
            )

    # ------------------------------------------------------------------
    # Misc
    # ------------------------------------------------------------------

    def _quit(self, *_):
        if self.window is not None:
            self.window.close()
        self.quit()

    def _show_about(self, *_):
        dialog = Gtk.AboutDialog.new()
        dialog.set_transient_for(self.window)
        dialog.set_program_name("Breeze")
        dialog.set_version("0.1.0")
        dialog.set_comments("A novel Linux terminal with tabs, themes and transparency.")
        dialog.set_license_type(Gtk.License.MIT_X11)
        dialog.present()

    def _on_close_request(self, window):
        # Persist window size before closing.
        try:
            size = window.get_default_size()
            self.cfg["window_size"] = [size.get_width(), size.get_height()]
            cfg_mod.save_config(self.cfg)
        except Exception:
            pass
        return False  # allow default close behavior

    def _install_css(self):
        provider = Gtk.CssProvider()
        provider.load_from_string("""
            notebook header tab { padding: 4px 10px; }
            notebook header tab:checked { background: alpha(@accent_bg_color, 0.25); }
        """)
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(),
            provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )


def tab_label_widget(tab):
    """Build the notebook tab label: title + close button."""
    box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)

    label = Gtk.Label(label=tab.title or "Tab")
    label.set_ellipsize(3)  # PRIORITY_END-ish
    box.append(label)

    btn = Gtk.Button.new_from_icon_name("window-close-symbolic")
    btn.add_css_class("flat")
    btn.connect("clicked", lambda *_: tab.app.close_tab(tab))
    box.append(btn)

    return box


def main():
    app = BreezeApp()
    return app.run(sys.argv)


if __name__ == "__main__":
    main()