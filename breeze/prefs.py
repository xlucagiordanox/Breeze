"""Breeze preferences dialog.

Public API (contract implemented here):

    show_preferences(parent, cfg: dict, on_change) -> None
        Open the GTK4 preferences window. ``parent`` is the main
        Gtk.ApplicationWindow (may be None), ``cfg`` is the live config
        dict (keys: theme, font, opacity, language, shell,
        scrollback_lines, window_size) and ``on_change`` is a callable
        ``(key: str, value)`` invoked EVERY time the user changes one
        setting, with the same key names as ``cfg``. It is never called
        for unchanged values.

    describe_settings() -> list[dict]
        Declarative description of the settings UI: one dict per setting
        with keys "key", "label", "type" ("choice" | "float" | "text" |
        "int") and, for choice settings, "choices" (the real options are
        taken from breeze.themes.list_themes() and
        breeze.locales.available_languages()).

Implementation notes:
- GTK4-native window (Gtk.Window with a Close button), no running
  Gtk.Application required. Widgets are wired to ``on_change`` via the
  ``notify`` signal of their underlying property, so a programmatic set
  of e.g. ``Gtk.Entry.text`` exercises the same path as user input.
- Importing the module is headless-safe: gi.require_version() happens at
  import time, no GTK widgets are instantiated until show_preferences().
- Pure stdlib + gi, no new dependencies.
"""

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk  # noqa: E402

from breeze import locales, themes  # noqa: E402

# Config keys handled by this dialog, in UI order.
SETTING_KEYS = ("theme", "language", "font", "opacity", "shell",
                "scrollback_lines")

# Human-readable labels.
_LABELS = {
    "theme": "Theme",
    "language": "Language",
    "font": "Font",
    "opacity": "Window Opacity",
    "shell": "Shell",
    "scrollback_lines": "Scrollback lines",
}


def describe_settings() -> list:
    """Return the declarative description of the settings UI.

    One dict per setting: {"key": str, "label": str, "type": str} plus
    "choices" (list) for choice settings. The theme and language choices
    are the real ones from breeze.themes / breeze.locales, evaluated on
    every call so dynamically registered themes/languages show up.
    """
    return [
        {"key": "theme", "label": _LABELS["theme"], "type": "choice",
         "choices": themes.list_themes()},
        {"key": "language", "label": _LABELS["language"], "type": "choice",
         "choices": locales.available_languages()},
        {"key": "font", "label": _LABELS["font"], "type": "text"},
        {"key": "opacity", "label": _LABELS["opacity"], "type": "float"},
        {"key": "shell", "label": _LABELS["shell"], "type": "text"},
        {"key": "scrollback_lines", "label": _LABELS["scrollback_lines"],
         "type": "int"},
    ]


class _ChangeNotifier:
    """Adapts a GTK widget ``notify::*`` signal to the on_change callback.

    ``blocked`` guards the seeding phase: while the widget is being
    populated with the current cfg values, no callback must fire.
    ``read`` extracts the effective value from the widget itself (the
    notify signal only carries the widget and the GParamSpec).
    """

    def __init__(self, on_change, cfg, kind, key, read):
        self._on_change = on_change
        self._cfg = cfg
        self._kind = kind  # "choice" | "float" | "text" | "int"
        self._key = key
        self._read = read
        self.blocked = True

    def __call__(self, widget, *args):
        if self.blocked:
            return
        value = self._convert(self._read(widget))
        if value is None:
            return
        old = self._cfg.get(self._key)
        if old == value:
            return  # never notify for unchanged values
        self._cfg[self._key] = value
        if self._on_change is not None:
            self._on_change(self._key, value)

    def _convert(self, value):
        if self._kind == "float":
            try:
                return float(value)
            except (TypeError, ValueError):
                return None
        if self._kind == "int":
            try:
                return int(value)
            except (TypeError, ValueError):
                return None
        if self._kind == "choice":
            return value
        return str(value)


class PreferencesWindow(Gtk.Window):
    """GTK4-native preferences window for Breeze.

    Instantiating the window does NOT call ``on_change``: initial widget
    values are written with notifications blocked, so only subsequent
    (user-driven or programmatic) changes fire the callback.
    """

    def __init__(self, parent=None, cfg=None, on_change=None):
        super().__init__(title="Breeze Preferences")
        if parent is not None:
            self.set_transient_for(parent)
            self.set_modal(True)
        self.set_default_size(460, -1)

        self._cfg = cfg if isinstance(cfg, dict) else {}
        self._on_change = on_change

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.set_margin_top(12)
        box.set_margin_bottom(12)
        box.set_margin_start(12)
        box.set_margin_end(12)
        grid = Gtk.Grid(row_spacing=8, column_spacing=12)
        row = 0
        for spec in describe_settings():
            row = self._add_row(grid, row, spec)
        box.append(grid)

        close_btn = Gtk.Button(label="Close")
        close_btn.connect("clicked", lambda *_: self.close())
        box.append(close_btn)

        self.set_child(box)

    # -- row builders ----------------------------------------------------

    def _add_row(self, grid, row, spec):
        label = Gtk.Label(label=spec["label"], xalign=1.0)
        grid.attach(label, 0, row, 1, 1)
        widget = self._build_widget(spec)
        if widget is not None:
            grid.attach(widget, 1, row, 1, 1)
        return row + 1

    def _build_widget(self, spec):
        kind = spec["type"]
        key = spec["key"]
        if kind == "choice":
            return self._build_choice(spec, key)
        if kind == "float":
            return self._build_opacity(key)
        if kind == "text":
            return self._build_entry(key)
        if kind == "int":
            return self._build_spin(key)
        return None

    def _build_choice(self, spec, key):
        choices = list(spec.get("choices") or [])
        combo = Gtk.ComboBoxText.new()
        for value in choices:
            combo.append_text(str(value))
        notifier = _ChangeNotifier(self._on_change, self._cfg, "choice", key,
                                   lambda w: w.get_active_text())
        combo.connect("notify::active", notifier)
        # Seed current value without firing the callback.
        current = self._cfg.get(key)
        for i, value in enumerate(choices):
            if value == current:
                combo.set_active(i)
                break
        notifier.blocked = False
        return combo

    def _build_entry(self, key):
        entry = Gtk.Entry()
        notifier = _ChangeNotifier(self._on_change, self._cfg, "text", key,
                                   lambda w: w.get_text())
        entry.connect("notify::text", notifier)
        current = self._cfg.get(key)
        entry.set_text("" if current is None else str(current))
        notifier.blocked = False
        return entry

    def _build_spin(self, key):
        adjustment = Gtk.Adjustment(lower=1, upper=10_000_000,
                                     step_increment=1, page_increment=100)
        spin = Gtk.SpinButton.new(adjustment=adjustment, climb_rate=1, digits=0)
        notifier = _ChangeNotifier(self._on_change, self._cfg, "int", key,
                                   lambda w: w.get_value())
        spin.connect("notify::value", notifier)
        current = self._cfg.get(key)
        try:
            spin.set_value(int(current))
        except (TypeError, ValueError):
            spin.set_value(1000)
        notifier.blocked = False
        return spin

    def _build_opacity(self, key):
        adjustment = Gtk.Adjustment(lower=0.0, upper=1.0,
                                    step_increment=0.01, page_increment=0.1)
        scale = Gtk.Scale.new(Gtk.Orientation.HORIZONTAL, adjustment)
        scale.set_draw_value(True)
        scale.set_digits(2)
        notifier = _ChangeNotifier(self._on_change, self._cfg, "float", key,
                                   lambda a: a.get_value())
        adjustment.connect("notify::value", notifier)
        try:
            value = float(self._cfg.get(key))
        except (TypeError, ValueError):
            value = 1.0
        scale.set_value(min(1.0, max(0.0, value)))
        notifier.blocked = False
        return scale


def show_preferences(parent, cfg: dict, on_change) -> None:
    """Open the Breeze preferences window (GTK4-native, modal if parent).

    Every user-driven setting change invokes ``on_change(key, value)``
    with the cfg key names; unchanged values never fire the callback.
    """
    win = PreferencesWindow(parent=parent, cfg=cfg, on_change=on_change)
    win.present()