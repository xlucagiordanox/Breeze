"""Contract tests for breeze.prefs.

Contract (per the stub docstring): breeze.prefs exposes
    show_preferences(parent, cfg, on_change) -> None
        GTK4-native preferences window; on_change(key, value) is invoked
        on every user setting change, with the SAME key names as cfg, and
        never for unchanged values. parent may be None.
    describe_settings() -> list[dict]
        Declarative UI description: [{"key", "label", "type"}, ...] where
        type is "choice" | "float" | "text" | "int"; choice settings
        carry "choices" filled from the REAL breeze.themes.list_themes()
        and breeze.locales.available_languages().

Widget interaction is exercised through the GTK property notify signals
(the same path a real user change takes), using a fake cfg dict.
Runnable both under pytest and plain: python3 tests/test_prefs.py
"""

import os
import sys

# Provide a display when run headless, mirroring tests/smoke_app.py.
os.environ.setdefault("DISPLAY", ":0")

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("GLib", "2.0")
from gi.repository import GLib, Gtk  # noqa: E402

# Make the project root importable when running as a plain script.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Config keys the contract requires the dialog to handle.
CONTRACT_KEYS = ("theme", "language", "font", "opacity", "shell",
                 "scrollback_lines")


def _fake_cfg():
    """A cfg dict shaped like breeze.config.load_config() output."""
    return {
        "theme": "dark",
        "font": "Monospace 11",
        "opacity": 1.0,
        "language": "en",
        "shell": "/bin/bash",
        "scrollback_lines": 1000,
        "window_size": [800, 600],
    }


def _changes():
    """Recorder for on_change(key, value) callbacks."""
    calls = []

    def on_change(key, value):
        calls.append((key, value))

    return calls, on_change


def test_describe_settings_returns_list_of_dicts():
    from breeze import prefs as prefs_mod

    specs = prefs_mod.describe_settings()
    assert isinstance(specs, list), "describe_settings() must return a list"
    assert specs, "describe_settings() must not be empty"
    for spec in specs:
        assert isinstance(spec, dict), "each entry must be a dict"
        assert isinstance(spec.get("key"), str) and spec["key"], \
            "each entry must have a non-empty string key"
        assert isinstance(spec.get("label"), str) and spec["label"], \
            f"setting {spec.get('key')!r} must have a non-empty label"
        assert spec.get("type") in ("choice", "float", "text", "int"), \
            f"setting {spec.get('key')!r} has invalid type {spec.get('type')!r}"


def test_describe_settings_covers_contract_keys():
    from breeze import prefs as prefs_mod

    keys = [spec["key"] for spec in prefs_mod.describe_settings()]
    for key in CONTRACT_KEYS:
        assert key in keys, f"describe_settings() missing setting {key!r}"


def test_describe_settings_theme_choices_are_real_themes():
    from breeze import prefs as prefs_mod
    from breeze import themes as themes_mod

    specs = {spec["key"]: spec for spec in prefs_mod.describe_settings()}
    assert specs["theme"]["type"] == "choice", \
        "theme must be described as a choice"
    choices = specs["theme"].get("choices")
    assert isinstance(choices, list), "theme choice must carry a choices list"
    assert list(themes_mod.list_themes()), "sanity: themes module must have themes"
    assert choices == list(themes_mod.list_themes()), \
        "theme choices must come from breeze.themes.list_themes()"


def test_describe_settings_language_choices_are_real_languages():
    from breeze import prefs as prefs_mod
    from breeze import locales as locales_mod

    specs = {spec["key"]: spec for spec in prefs_mod.describe_settings()}
    assert specs["language"]["type"] == "choice", \
        "language must be described as a choice"
    choices = specs["language"].get("choices")
    assert isinstance(choices, list), "language choice must carry a choices list"
    assert choices == list(locales_mod.available_languages()), \
        "language choices must come from breeze.locales.available_languages()"
    # Contract guarantees both exist in the locales module.
    assert "en" in choices and "it" in choices, \
        "language choices must include at least 'en' and 'it'"


def test_describe_settings_value_types_are_sane():
    from breeze import prefs as prefs_mod

    specs = {spec["key"]: spec for spec in prefs_mod.describe_settings()}
    assert specs["opacity"]["type"] == "float", "opacity must be a float setting"
    assert specs["scrollback_lines"]["type"] == "int", \
        "scrollback_lines must be an int setting"
    assert specs["font"]["type"] == "text", "font must be a text setting"
    assert specs["shell"]["type"] == "text", "shell must be a text setting"


def test_show_preferences_with_none_parent_and_on_change_callables():
    """Contract: parent may be None; show_preferences must not raise."""
    from breeze import prefs as prefs_mod

    cfg = _fake_cfg()
    calls, on_change = _changes()
    prefs_mod.show_preferences(None, cfg, on_change)
    # Opening the dialog alone must not modify cfg nor fire on_change.
    assert calls == [], "opening the dialog must not call on_change"


def test_show_preferences_seeds_widgets_without_notifying():
    """Creating the window must not fire on_change for unchanged values."""
    from breeze import prefs as prefs_mod

    cfg = _fake_cfg()
    calls, on_change = _changes()
    win = prefs_mod.PreferencesWindow(parent=None, cfg=cfg, on_change=on_change)
    assert calls == [], "seeding widgets must not call on_change"
    assert cfg == _fake_cfg(), "seeding widgets must not mutate cfg"
    win.destroy()


def test_on_change_fires_on_widget_change_with_cfg_keys():
    """Changing a widget value must invoke on_change(key, value) live."""
    from breeze import prefs as prefs_mod

    cfg = _fake_cfg()
    calls, on_change = _changes()
    win = prefs_mod.PreferencesWindow(parent=None, cfg=cfg, on_change=on_change)

    # Find the font entry by walking the widget tree: it is an Entry whose
    # text equals the cfg value.
    entries = _collect_by_type(win, Gtk.Entry)
    assert entries, "the dialog must contain a font entry"
    entry = None
    for w in entries:
        if w.get_text() == cfg["font"]:
            entry = w
            break
    assert entry is not None, "a font entry seeded with cfg['font'] must exist"

    entry.set_text("Monospace 14")
    _pump()
    assert ("font", "Monospace 14") in calls, \
        "changing the font entry must call on_change('font', new value)"
    assert cfg.get("font") == "Monospace 14", \
        "the live cfg dict must be updated on change"

    # Setting the same value again must NOT fire on_change (unchanged rule).
    n_before = len(calls)
    entry.set_text("Monospace 14")
    assert len(calls) == n_before, \
        "on_change must not fire for unchanged values"
    win.destroy()


def test_on_change_fires_for_int_setting():
    """scrollback_lines change must arrive as an int with the cfg key."""
    from breeze import prefs as prefs_mod

    cfg = _fake_cfg()
    calls, on_change = _changes()
    win = prefs_mod.PreferencesWindow(parent=None, cfg=cfg, on_change=on_change)

    spins = _collect_by_type(win, Gtk.SpinButton)
    assert spins, "the dialog must contain a spin button for scrollback_lines"
    spin = spins[0]
    spin.set_value(4321)
    _pump()
    assert ("scrollback_lines", 4321) in calls, \
        "changing scrollback_lines must call on_change with an int"
    assert isinstance(cfg["scrollback_lines"], int), \
        "cfg['scrollback_lines'] must stay an int after change"
    win.destroy()


def test_on_change_fires_for_float_setting():
    """opacity change must arrive as a float in [0, 1]."""
    from breeze import prefs as prefs_mod

    cfg = _fake_cfg()
    calls, on_change = _changes()
    win = prefs_mod.PreferencesWindow(parent=None, cfg=cfg, on_change=on_change)

    scales = _collect_by_type(win, Gtk.Scale)
    assert scales, "the dialog must contain a scale for opacity"
    scales[0].set_value(0.5)
    _pump()
    found = [v for (k, v) in calls if k == "opacity"]
    assert found, "changing opacity must call on_change('opacity', value)"
    assert isinstance(found[0], float) or isinstance(found[0], int), \
        "opacity value must be numeric"
    assert 0.0 <= float(found[0]) <= 1.0, "opacity must stay within [0, 1]"
    win.destroy()


def test_on_change_fires_for_choice_setting():
    """theme/language combo changes must deliver the real theme id."""
    from breeze import prefs as prefs_mod
    from breeze import themes as themes_mod

    cfg = _fake_cfg()
    calls, on_change = _changes()
    win = prefs_mod.PreferencesWindow(parent=None, cfg=cfg, on_change=on_change)

    combos = _collect_by_type(win, Gtk.ComboBoxText)
    assert len(combos) >= 2, "the dialog must contain theme and language combos"
    # First combo corresponds to theme (UI order in describe_settings()).
    theme_combo = combos[0]
    choices = themes_mod.list_themes()
    # Pick an index whose value differs from the current cfg theme.
    idx = next((i for i, t in enumerate(choices) if t != cfg["theme"]), None)
    assert idx is not None, "sanity: at least one other theme must exist"
    theme_combo.set_active(idx)
    _pump()
    assert ("theme", choices[idx]) in calls, \
        "changing the theme combo must call on_change('theme', theme_id)"
    assert cfg.get("theme") == choices[idx], \
        "cfg['theme'] must be updated to the selected theme id"
    win.destroy()


def test_on_change_never_fires_for_unchanged_values():
    """No callback when the widget is set to the value already in cfg."""
    from breeze import prefs as prefs_mod

    cfg = _fake_cfg()
    calls, on_change = _changes()
    win = prefs_mod.PreferencesWindow(parent=None, cfg=cfg, on_change=on_change)

    entries = _collect_by_type(win, Gtk.Entry)
    for entry in entries:
        entry.set_text(entry.get_text())  # same value -> no notify change
    _pump()
    assert calls == [], "setting a widget to its current value must not notify"
    win.destroy()


def test_module_imports_headless_safe():
    """Importing breeze.prefs must not instantiate widgets or need a display."""
    import importlib

    from breeze import prefs as prefs_mod

    importlib.reload(prefs_mod)  # must succeed without a running application
    assert callable(prefs_mod.show_preferences)
    assert callable(prefs_mod.describe_settings)


def _pump():
    """Let the main context deliver queued property notifications."""
    ctx = GLib.MainContext.default()
    while ctx.pending():
        ctx.iteration(False)


def _collect_by_type(widget, cls):
    """Walk the GTK widget tree and return children of the given class."""
    found = []

    def visit(node):
        if isinstance(node, cls):
            found.append(node)
        child = node.get_first_child()
        while child is not None:
            visit(child)
            child = child.get_next_sibling()

    visit(widget)
    return found


if __name__ == "__main__":
    # Plain-python runner: execute every test function in this module.
    failures = []
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"PASS {name}")
            except Exception as exc:  # noqa: BLE001
                failures.append((name, exc))
                print(f"FAIL {name}: {exc}")
    print(f"\n{len(failures)} failure(s)")
    sys.exit(1 if failures else 0)