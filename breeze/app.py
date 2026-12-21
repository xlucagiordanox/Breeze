"""Breeze application window: GTK4 + VTE tabbed terminal.

Architecture
------------
- One Gtk.Application window holds a Gtk.Notebook (tabs) inside a
  vertical container; an optional breeze.music.MusicBar sits below the
  notebook as a status bar (guarded: a missing/broken music module never
  breaks the terminal).
- Each tab is a Vte.Terminal running its own PTY shell instance, so tabs are
  fully independent terminals sharing one window (and one opacity setting).
- Themes are applied by building an ANSI palette + default colors from
  breeze.themes and pushing them into every Vte.Terminal.
- Theme selection UI: a 'palette' button on the header bar (pack_end) opens
  a Gtk.Popover listing every theme as a color-combination row (name +
  palette swatches); selecting a row applies it immediately.
- There is no application menu: GTK4 has no menu bar, and the old top-left
  hamburger MenuButton was removed. All Gio actions and keyboard shortcuts
  (Ctrl+Shift+T etc.) still work; the header bar keeps only the theme
  picker button plus the standard window control buttons.
- Window transparency is done with a Gtk4 surface opacity approach:
  we use a Gtk.Window with CSS-backed background and set the surface
  opacity via "opacity" property when available, falling back to a
  translucent background color on compositors without surface opacity.
- i18n: user-visible labels come from breeze.locales.t(); default language
  is English (breeze/locales/en.json).

Key bindings
------------
- Ctrl+Shift+T   new tab
- Ctrl+W         close current tab
- Ctrl+PageUp / Ctrl+PageDown  previous / next tab
- Ctrl+Shift+C / Ctrl+Shift+V  copy / paste
- Ctrl+= / Ctrl+-  font size increase / decrease
- Ctrl+L         reset (clear) terminal
"""

import getpass
import os
import socket
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Vte", "3.91")
gi.require_version("Gdk", "4.0")

from gi.repository import GLib, Gdk, Gio, Gtk, Vte, Pango, GObject  # noqa: E402

from breeze import config as cfg_mod
from breeze import locales
from breeze import prefs as prefs_mod
from breeze import search as search_mod
from breeze import themes as themes_mod

# Optional extra themes (owned by another agent): guard the import so a
# missing/broken breeze.themes_extra never prevents the terminal from
# starting. Importing it registers 100 additional themes into themes_mod.
try:
    from breeze import themes_extra  # noqa: F401
except Exception:  # pragma: no cover - module may not exist yet
    pass

# Optional music bar (owned by another agent): guard the import so a
# missing/broken breeze.music never prevents the terminal from starting.
try:
    from breeze import music as music_mod
except Exception:  # pragma: no cover - module may not exist yet
    music_mod = None

APP_ID = "io.github.xlucagiordanox.Breeze"


def _user_host_label() -> str:
    """Return 'nomeutentedellasessione@hostlocale' for the window title."""
    try:
        user = getpass.getuser()
    except Exception:
        user = os.environ.get("USER") or "unknown"
    try:
        host = socket.gethostname().split(".")[0]
    except Exception:
        host = "unknown"
    return f"{user}@{host}"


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
        self.search = search_mod.TerminalSearch(self.terminal)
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

        Uses spawn_sync: its signature is stable across VTE versions and
        avoids the spawn_async binding quirks of some VTE builds (which
        segfault or reject positional args). The child PID is watched via
        a GLib child-watch so the tab closes when the shell exits.
        """
        home = os.environ.get("HOME", os.path.expanduser("~"))
        envv = [f"{k}={v}" for k, v in os.environ.items()]
        try:
            _ok, pid = self.terminal.spawn_sync(
                Vte.PtyFlags.DEFAULT,
                home,
                [shell],
                envv,
                GLib.SpawnFlags.DEFAULT,
                None,  # child_setup
                None,  # child_setup_data
                None,  # cancellable
            )
            self._child_pid = pid
            self._watch_child(pid)
        except Exception as exc:  # pragma: no cover - environment dependent
            try:
                self.show_error_dialog(f"Cannot spawn shell: {exc}")
            except Exception:
                pass

    def _watch_child(self, pid: int) -> None:
        """Close the tab when the shell process exits.

        Uses GLib.child_watch_add on the spawned PID.
        """
        try:
            GLib.child_watch_add(GLib.PRIORITY_DEFAULT, pid,
                                 self._on_child_exit, None)
        except Exception:
            pass

    def _on_child_exit(self, _pid, _status, _user_data):
        """GLib child-watch callback: shell exited, remove the tab."""
        GLib.idle_add(self.app.close_tab, self)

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
            "search": self._search_start,
            "next_match": self._search_next,
            "previous_match": self._search_previous,
            "stop_search": self._search_stop,
            "preferences": self._show_preferences,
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
        return cb

    # ------------------------------------------------------------------
    # Theme picker (header bar popover)
    # ------------------------------------------------------------------

    def _build_theme_button(self):
        """Create the 'palette' header button + theme list popover."""
        # Icon fallback chain: prefer nicer symbolic icons; final fallback
        # is a plain text label 'Themes' on the button.
        candidates = (
            "applications-graphics-symbolic",
            "document-edit-symbolic",
            "view-more-symbolic",
            "open-menu-symbolic",
        )
        icon_name = None
        try:
            icon_theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
            if icon_theme is not None:
                for candidate in candidates:
                    if icon_theme.has_icon(candidate):
                        icon_name = candidate
                        break
        except Exception:
            pass
        if icon_name is not None:
            button = Gtk.Button.new_from_icon_name(icon_name)
        else:
            button = Gtk.Button(label="Themes")
        button.add_css_class("flat")
        button.set_tooltip_text(locales.t("theme"))

        popover = Gtk.Popover()
        popover.set_parent(button)
        popover.set_autohide(True)
        popover.set_has_arrow(False)
        button.connect("clicked", lambda *_: self._toggle_theme_popover())
        self._theme_popover = popover

        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_propagate_natural_height(True)
        try:
            scroller.set_max_content_height(360)
        except Exception:
            pass

        self._theme_list = Gtk.ListBox()
        self._theme_list.add_css_class("navigation-sidebar")
        self._theme_list.connect("row-activated", self._on_theme_row_activated)
        self._theme_rows: dict[str, Gtk.ListBoxRow] = {}

        for tid in themes_mod.list_themes():
            theme = themes_mod.get_theme(tid)
            row = self._make_theme_row(tid, theme)
            self._theme_list.append(row)
            self._theme_rows[tid] = row

        scroller.set_child(self._theme_list)
        popover.set_child(scroller)
        self._refresh_theme_picker_active()
        return button

    def _make_theme_row(self, tid, theme):
        """One theme picker row: name label + palette swatch drawing."""
        row = Gtk.ListBoxRow()
        row.set_activatable(True)

        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        box.set_margin_top(6)
        box.set_margin_bottom(6)
        box.set_margin_start(10)
        box.set_margin_end(10)

        label = Gtk.Label(label=theme["name"])
        label.set_halign(Gtk.Align.START)
        label.set_hexpand(True)
        box.append(label)

        swatch = self._make_swatch(theme)
        box.append(swatch)

        check = Gtk.Label(label="")
        check.add_css_class("breeze-theme-check")
        box.append(check)
        row._check_label = check

        row.set_child(box)
        row._theme_id = tid
        return row

    def _make_swatch(self, theme):
        """Small DrawingArea drawing palette colors as circles."""
        # Pick up to 6 representative palette colors (ANSI indices).
        picks = [theme["bg"], theme["fg"], theme["accent"]]
        for idx in (1, 2, 3, 4, 6):
            try:
                color = theme["palette"][idx]
                if color not in picks:
                    picks.append(color)
            except Exception:
                break
        picks = picks[:6]

        area = Gtk.DrawingArea()
        area.set_size_request(6 * 16, 16)
        area.set_draw_func(self._draw_swatch, picks)
        return area

    def _draw_swatch(self, area, cr, width, height, colors):
        """Draw the color circles for a theme row."""
        try:
            n = len(colors)
            if n == 0:
                return
            d = min(height, width / n)
            for i, color in enumerate(colors):
                rgba = Gdk.RGBA()
                if not rgba.parse(color):
                    continue
                cr.arc(d * (i + 0.5), height / 2.0, d * 0.42, 0, 2.0 * 3.14159265)
                cr.set_source_rgba(rgba.red, rgba.green, rgba.blue, rgba.alpha)
                cr.fill()
        except Exception:
            pass

    def _toggle_theme_popover(self):
        pop = getattr(self, "_theme_popover", None)
        if pop is None:
            return
        try:
            if pop.get_visible():
                pop.popdown()
            else:
                self._refresh_theme_picker_active()
                pop.popup()
        except Exception:
            pass

    def _on_theme_row_activated(self, _list_box, row):
        tid = getattr(row, "_theme_id", None)
        if tid is None:
            return
        self._apply_theme(tid)
        try:
            self._theme_popover.popdown()
        except Exception:
            pass

    def _refresh_theme_picker_active(self):
        """Mark the active theme row (checkmark + highlighted class)."""
        rows = getattr(self, "_theme_rows", None)
        if not rows:
            return
        current = self.cfg.get("theme")
        for tid, row in rows.items():
            active = tid == current
            try:
                if active:
                    row.add_css_class("breeze-theme-active")
                    row.add_css_class("breeze-theme-active-row")
                    check = getattr(row, "_check_label", None)
                    if check is not None:
                        check.set_text("\u2713")
                else:
                    row.remove_css_class("breeze-theme-active")
                    row.remove_css_class("breeze-theme-active-row")
                    check = getattr(row, "_check_label", None)
                    if check is not None:
                        check.set_text("")
            except Exception:
                pass

    # ------------------------------------------------------------------
    # Window construction
    # ------------------------------------------------------------------

    def _build_window(self):
        win = Gtk.ApplicationWindow(application=self)
        w, h = self.cfg["window_size"]
        win.set_default_size(int(w), int(h))
        win.set_title(f"Breeze - {_user_host_label()}")

        # GTK4 has no window menu bar. The old top-left hamburger MenuButton
        # was removed; the header bar now carries only the theme picker
        # button (pack_end) plus the standard window control buttons.
        header = Gtk.HeaderBar()
        header.set_show_title_buttons(True)
        try:
            header.pack_end(self._build_theme_button())
        except Exception:
            # Never let a broken theme picker prevent the window opening.
            pass
        win.set_titlebar(header)

        # Main content: notebook on top, optional music bar below. The bar
        # lives in the window-level container, so it survives tab close/open.
        container = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.notebook = Gtk.Notebook()
        self.notebook.set_scrollable(True)
        self.notebook.set_vexpand(True)
        container.append(self.notebook)

        self.music_bar = self._build_music_bar()
        if self.music_bar is not None:
            container.append(self.music_bar)

        win.set_child(container)

        # "+" button next to the tab strip to add new tabs, preceded by a
        # terminal-transparency slider (percentage label + scale), and a
        # "Clear" button that clears every terminal tab.
        self._term_opacity_scale = None
        self._term_opacity_label = None
        try:
            header = self.notebook.get_first_child()
            while header is not None:
                nxt = header.get_next_sibling()
                if isinstance(header, Gtk.Box) and header.get_orientation() == Gtk.Orientation.HORIZONTAL:
                    self._term_opacity_label = Gtk.Label(label="100%")
                    self._term_opacity_label.set_halign(Gtk.Align.END)
                    self._term_opacity_scale = Gtk.Scale.new(
                        Gtk.Orientation.HORIZONTAL,
                        Gtk.Adjustment.new(1.0, 0.1, 1.0, 0.01, 0.1, 0.0))
                    self._term_opacity_scale.set_draw_value(False)
                    self._term_opacity_scale.set_size_request(100, -1)
                    self._term_opacity_scale.set_tooltip_text(
                        locales.t("transparency"))
                    self._term_opacity_scale.connect(
                        "value-changed", self._on_term_opacity_changed)
                    header.append(self._term_opacity_label)
                    header.append(self._term_opacity_scale)

                    self._new_tab_button = Gtk.Button.new_from_icon_name("list-add-symbolic")
                    self._new_tab_button.add_css_class("flat")
                    self._new_tab_button.set_tooltip_text("New tab (Ctrl+Shift+T)")
                    self._new_tab_button.connect("clicked", lambda *_: self.add_new_tab())
                    header.append(self._new_tab_button)

                    clear_btn = Gtk.Button(label="Clear")
                    clear_btn.add_css_class("flat")
                    clear_btn.set_tooltip_text("Clear all terminals (Ctrl+L)")
                    clear_btn.connect("clicked", lambda *_: self._vte_reset_all())
                    header.append(clear_btn)
                    break
                header = nxt
            else:
                # Fallback: no accessible header — the action/accelerator remains.
                self._new_tab_button = None
        except Exception:
            self._new_tab_button = None
            self._term_opacity_scale = None
            self._term_opacity_label = None

        # Keyboard shortcuts.
        self._install_shortcuts(win)

        # Close button behavior: last tab closes the window.
        win.connect("close-request", self._on_close_request)

        self.window = win
        self._apply_theme(self.cfg["theme"])
        self.add_new_tab()
        # Seed the terminal-transparency slider from the persisted value
        # (without re-saving the config).
        try:
            term_op = max(0.1, min(1.0, float(self.cfg.get("term_opacity", 1.0))))
            if self._term_opacity_scale is not None:
                self._term_opacity_scale.set_value(term_op)
            if self._term_opacity_label is not None:
                self._term_opacity_label.set_text("%d%%" % round(term_op * 100))
            self._apply_opacity(term_op)
        except Exception:
            pass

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
            ("<Primary><Shift>f", "win.search"),
            ("<Primary>l", "win.reset"),
            ("<Primary>comma", "win.preferences"),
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
                                                n=self.notebook.get_n_pages() + 1))
        tab.apply_theme(themes_mod.get_theme(self.cfg["theme"]))
        tab.set_font(self.cfg["font"])
        # New tabs inherit the current window transparency.
        try:
            term_op = max(0.1, min(1.0, float(self.cfg.get("term_opacity", 1.0))))
            self.window.set_opacity(term_op)
        except Exception:
            pass

        idx = self.notebook.append_page(tab, tab_label_widget(tab))
        self.notebook.set_current_page(idx)
        tab.terminal.grab_focus()
        self._update_window_title()
        self._renumber_tabs()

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
            self._renumber_tabs()
        if self.notebook.get_n_pages() == 0:
            # Last tab closed: quit the app.
            self._quit()

    def _current_tab(self):
        notebook = getattr(self, "notebook", None)
        if notebook is None or notebook.get_n_pages() == 0:
            return None
        return notebook.get_nth_page(notebook.get_current_page())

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
        if self.window is None:
            return
        self.window.set_title(f"Breeze - {_user_host_label()}")

    def _renumber_tabs(self):
        """Keep tab labels consecutive starting at 1 (Session 1, 2, ...)."""
        if self.notebook is None:
            return
        for i in range(self.notebook.get_n_pages()):
            page = self.notebook.get_nth_page(i)
            label = getattr(page, "_label", None)
            if label is not None:
                page.title = locales.t("window_title_tab_template", n=i + 1)
                label.set_text(page.title)

    # ------------------------------------------------------------------
    # Search / preferences actions
    # ------------------------------------------------------------------

    def _search_start(self, *_):
        tab = self._current_tab()
        if tab:
            tab.search.start()

    def _search_next(self, *_):
        tab = self._current_tab()
        if tab:
            tab.search.next_match()

    def _search_previous(self, *_):
        tab = self._current_tab()
        if tab:
            tab.search.previous_match()

    def _search_stop(self, *_):
        tab = self._current_tab()
        if tab:
            tab.search.stop()

    def _show_preferences(self, *_):
        def on_change(key, value):
            self.cfg[key] = value
            cfg_mod.save_config(self.cfg)
            # Apply live for keys that affect rendering.
            if key == "theme":
                self._apply_theme(value)
            elif key == "opacity":
                self._apply_opacity(value)
            elif key == "language":
                locales.set_language(value)
            elif key == "font":
                tab = self._current_tab()
                if tab:
                    tab.set_font(value)

        prefs_mod.show_preferences(self.window, self.cfg, on_change)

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
            self._clear_terminal(tab.terminal)

    def _clear_terminal(self, terminal) -> None:
        """Clear a terminal's screen and scrollback, preserving the shell
        prompt.

        Sends a 'clear' command to the shell by writing to the PTY using
        the feed_child() method. This is equivalent to the user typing
        'clear' and pressing Enter. The shell will execute the command
        and redraw the prompt, keeping user@host visible.
        """
        try:
            # Send "clear\r" to the shell's PTY. feed_child() writes to
            # the child process's input, so the shell will execute it.
            # NOTE: this VTE build's feed_child() takes exactly 1 argument
            # (data); passing a size causes a silent TypeError.
            terminal.feed_child(b"clear\r")
        except Exception:
            # Last-resort fallback: reset the widget entirely.
            try:
                terminal.reset(True, False)
            except Exception:
                pass

    def _vte_reset_all(self):
        """Clear every terminal tab (visible content + scrollback), keeping
        each shell prompt intact."""
        if self.notebook is None:
            return
        for i in range(self.notebook.get_n_pages()):
            page = self.notebook.get_nth_page(i)
            try:
                self._clear_terminal(page.terminal)
            except Exception:
                pass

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
        self._apply_music_bar_theme(theme)
        self._refresh_theme_picker_active()
        # Note: window opacity is controlled by the transparency slider,
        # not by theme changes, so we do NOT call _apply_opacity here.

    def _build_music_bar(self):
        """Create the bottom MusicBar; returns None when music is unusable.

        Every step is guarded: a missing/broken breeze.music module must
        never break the terminal.
        """
        if music_mod is None:
            return None
        try:
            bar = music_mod.MusicBar()
            bar.add_css_class("breeze-music-bar")
            # Restore persisted volume (cfg['volume'], default 1.0).
            try:
                vol = float(self.cfg.get("volume", 1.0))
            except (TypeError, ValueError):
                vol = 1.0
            try:
                bar.player.set_volume(max(0.0, min(1.0, vol)))
                bar._volume_scale.set_value(max(0.0, min(1.0, vol)))
            except Exception:
                pass
            # Persist volume changes back into the config file.
            try:
                bar._volume_scale.connect("value-changed",
                                          self._on_music_volume_changed)
            except Exception:
                pass
            try:
                folder = music_mod.default_folder()
            except Exception:
                folder = ""
            if folder:
                try:
                    bar.load_folder(folder)
                except Exception:
                    pass
            return bar
        except Exception:
            return None

    def _on_music_volume_changed(self, scale) -> None:
        """Music-bar volume slider moved: persist to config."""
        try:
            self.cfg["volume"] = max(0.0, min(1.0, float(scale.get_value())))
            cfg_mod.save_config(self.cfg)
        except Exception:
            pass

    def _apply_music_bar_theme(self, theme):
        """Push theme colors into the music bar, if present."""
        bar = getattr(self, "music_bar", None)
        if bar is None:
            return
        try:
            setter = getattr(bar, "set_theme_colors", None)
            if callable(setter):
                setter(theme)
                return
        except Exception:
            pass
        # Fallback: give the bar a themed CSS background via accent color.
        try:
            provider = Gtk.CssProvider()
            provider.load_from_string(
                f".breeze-music-bar {{ background: alpha({theme['accent']}, 0.12); }}"
            )
            Gtk.StyleContext.add_provider_for_display(
                Gdk.Display.get_default(),
                provider,
                Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
            )
        except Exception:
            pass

    def _apply_opacity(self, opacity):
        """Apply window transparency.

        GTK4: Gtk.Window exposes an 'opacity' property on some platforms;
        where unsupported we fall back to a translucent CSS background so
        the user still sees transparency via the compositor.
        """
        opacity = max(0.1, min(1.0, float(opacity)))
        if self.window is None:
            return
        # Apply opacity to the WINDOW so everything behind is visible.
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

    def _on_term_opacity_changed(self, scale):
        """Terminal-transparency slider moved: apply window opacity."""
        try:
            value = max(0.1, min(1.0, float(scale.get_value())))
        except (TypeError, ValueError):
            return
        self.cfg["term_opacity"] = value
        cfg_mod.save_config(self.cfg)
        # Apply window opacity so the user can see behind the terminal.
        self._apply_opacity(value)
        if self._term_opacity_label is not None:
            try:
                self._term_opacity_label.set_text("%d%%" % round(value * 100))
            except Exception:
                pass

    def _apply_term_opacity(self, opacity):
        """Set terminal (not window) transparency.

        The opacity is applied to the VTE terminal widget's own 'opacity'
        property, so the window chrome (header bar, music bar) stays fully
        opaque while the terminal content becomes translucent.
        """
        opacity = max(0.1, min(1.0, float(opacity)))
        try:
            self._term_opacity_value = opacity
            for i in range(self.notebook.get_n_pages()):
                page = self.notebook.get_nth_page(i)
                try:
                    page.terminal.set_property("opacity", opacity)
                except Exception:
                    pass
        except Exception:
            pass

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
        dialog.set_version("0.5.0")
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
        # Unparent the theme popover so GTK doesn't warn about leftover
        # children when the header button is finalized.
        try:
            pop = getattr(self, "_theme_popover", None)
            if pop is not None:
                pop.popdown()
                pop.set_parent(None)
                self._theme_popover = None
        except Exception:
            pass
        return False  # allow default close behavior

    def _install_css(self):
        provider = Gtk.CssProvider()
        provider.load_from_string("""
            notebook header tab { padding: 4px 10px; }
            notebook header tab:checked { background: alpha(@accent_bg_color, 0.25); }
            .breeze-music-bar {
                padding: 2px 8px;
                background: alpha(@accent_bg_color, 0.12);
                border-top: 1px solid alpha(@borders, 0.6);
            }
            row.breeze-theme-active { background: alpha(@accent_bg_color, 0.25); }
            row.breeze-theme-active-row {
                border-left: 3px solid @accent_bg_color;
                background: alpha(@accent_bg_color, 0.18);
            }
        """)
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(),
            provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )


def tab_label_widget(tab):
    """Build the notebook tab label: title + close button."""
    box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    box.add_css_class("breeze-tab-label")

    label = Gtk.Label(label=tab.title or "Tab")
    label.set_hexpand(False)
    label.set_halign(Gtk.Align.START)
    label.set_size_request(100, -1)
    # Keep a reference so the label can be renumbered when tabs close.
    tab._label = label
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