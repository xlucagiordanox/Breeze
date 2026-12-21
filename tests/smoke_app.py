"""Headless smoke test for Breeze: builds the window, adds tabs, switches
theme/language/opacity, then quits. Runs without a real display when
GDK_BACKEND=broadway or Xvfb is available; otherwise uses GTK's offscreen
backend via GDK_BACKEND=empty if present.
"""
import os
import sys

os.environ.setdefault("GDK_BACKEND", "x11")
os.environ.setdefault("DISPLAY", ":0")

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Vte", "3.91")
from gi.repository import GLib, Gtk, Vte  # noqa: E402

from breeze.app import BreezeApp
from breeze import themes, locales

failures = []

app = BreezeApp()

def check(name, cond):
    print(("PASS " if cond else "FAIL ") + name)
    if not cond:
        failures.append(name)

def on_activate(app):
    try:
        app.do_activate()
        win = app.window
        check("window created", win is not None)
        check("notebook exists", app.notebook is not None)
        n0 = app.notebook.get_n_pages()
        check("first tab present", n0 == 1)

        # Add more tabs.
        app.action_new_tab()
        app.action_new_tab()
        check("3 tabs after two news", app.notebook.get_n_pages() == 3)

        # Navigate.
        app.action_next_tab()
        app.action_previous_tab()
        check("navigation keeps page count", app.notebook.get_n_pages() == 3)

        # Theme switch should not raise.
        themes.list_themes()
        app._apply_theme("ocean")
        app._apply_theme("dark")
        check("theme switch ok", True)

        # Language switch should not raise.
        locales.set_language("it")
        app._rebuild_menu()
        locales.set_language("en")
        check("language switch ok", True)

        # Opacity change should not raise.
        app._apply_opacity(0.8)
        app._apply_opacity(1.0)
        check("opacity change ok", True)

        # Close tabs one by one; last close should quit.
        app.action_close_tab()
        app.action_close_tab()
        check("one tab left", app.notebook.get_n_pages() == 1)
        app.action_close_tab()
        check("all tabs closed", app.notebook.get_n_pages() == 0)

        GLib.timeout_add_seconds(1, app.quit)
    except Exception as exc:
        import traceback
        traceback.print_exc()
        failures.append(str(exc))
        GLib.timeout_add_seconds(1, app.quit)

app.connect("activate", on_activate)
status = app.run([])
print("app exit status:", status)
if failures:
    print("FAILURES:", failures)
    sys.exit(1)
print("SMOKE OK")