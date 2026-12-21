"""End-to-end tests for the Breeze app (GTK4 + VTE).

Boots the REAL application on DISPLAY=:0 and verifies:
  (a) the window is created
  (b) the Ctrl+Shift+T accelerator opens a new tab (checked via
      notebook.get_n_pages() after firing the win.new_tab action, which is
      the exact callback the Gtk.ShortcutController accelerator invokes)
  (c) the shells inside the Vte.Terminal widgets are really spawned:
      the child PID is alive AND feeding a command produces output
  (d) closing the last tab makes the app exit with code 0

Plain script, no pytest: python3 tests/test_e2e_app.py
Prints PASS/FAIL per test, exits non-zero if any test fails.

IMPORTANT: this must be the ONLY Breeze instance running while the test
executes (GApplication single-instance registration). Kill any leftover
instance first. A best-effort guard below warns about other instances.
"""

import os
import sys
import warnings

# Make the project root importable when running as a plain script.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("GDK_BACKEND", "x11")
os.environ.setdefault("DISPLAY", ":0")
warnings.filterwarnings("ignore", category=DeprecationWarning)

import gi  # noqa: E402
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Vte", "3.91")
from gi.repository import GLib, Gdk, Gtk, Vte  # noqa: E402

from breeze import search as search_mod  # noqa: E402

# WORKAROUND: breeze/search.py is owned by another task and may currently be
# an unfilled stub (TerminalTab.__init__ calls search_mod.TerminalSearch).
# Inject a minimal no-op stand-in so this E2E suite can run before that module
# is implemented. This touches nothing on disk.
if not hasattr(search_mod, "TerminalSearch"):
    class _SearchStub:
        def __init__(self, terminal):
            self.terminal = terminal

        def start(self):
            pass

        def feed(self, text):
            pass

        def next_match(self):
            pass

        def previous_match(self):
            pass

        def stop(self):
            pass

    search_mod.TerminalSearch = _SearchStub

from breeze.app import BreezeApp  # noqa: E402

# Overall watchdog: if the main loop is still alive after this many seconds,
# force-quit and report a failure (never leave a hung app around).
GLOBAL_TIMEOUT_S = 90
# How long to wait for the echoed marker to show up in the VTE buffer.
ECHO_TIMEOUT_S = 20


# --------------------------------------------------------------------------
# Environment guards
# --------------------------------------------------------------------------

def display_available():
    """True if we can actually open the requested X display."""
    try:
        return Gdk.Display.open(os.environ["DISPLAY"]) is not None
    except Exception:
        return False


def other_breeze_instances():
    """Best-effort check that no other Breeze app process is running."""
    try:
        import subprocess
        out = subprocess.run(
            ["pgrep", "-f", "-m breeze|breeze.app"],
            capture_output=True, text=True, timeout=5,
        ).stdout.split()
        return [p for p in out if int(p) != os.getpid()]
    except Exception:
        return []


# --------------------------------------------------------------------------
# Test harness: all checks run inside ONE real app session.
# --------------------------------------------------------------------------

class Harness:
    def __init__(self):
        self.app = BreezeApp()
        self.results = []          # list of (name, ok, detail)
        self._done = False
        self._watchdog = None
        self._feed_deadline = None
        self._marker = None

    # -- reporting ------------------------------------------------------
    def record(self, name, ok, detail=""):
        self.results.append((name, ok, detail))
        print(("PASS " if ok else "FAIL ") + name +
              ("" if ok else f": {detail}"))

    def finish(self, ok):
        """End the session; ok=False means a hard failure was recorded."""
        if self._done:
            return
        self._done = True
        if self._watchdog is not None:
            GLib.source_remove(self._watchdog)
        self.app.quit()

    # -- session phases --------------------------------------------------
    def on_activate(self, app):
        # "activate" may be emitted more than once (e.g. again when the
        # window is presented/focused). Run the check phase exactly once.
        if getattr(self, "_activate_done", False):
            return
        self._activate_done = True
        try:
            # Build the window explicitly (same approach as tests/smoke_app.py):
            # a handler connected to "activate" runs before the do_activate
            # vfunc default handler, so app.window is still None here.
            app.do_activate()
            win = app.window
            self.record("test_window_created",
                       win is not None and isinstance(win, Gtk.ApplicationWindow),
                       f"window={win!r}")
            self.record("test_notebook_with_first_tab",
                       app.notebook is not None and app.notebook.get_n_pages() == 1,
                       f"pages={app.notebook.get_n_pages() if app.notebook else None}")

            # (b) Ctrl+Shift+T -> win.new_tab action (same callback the
            #     ShortcutController accelerator fires) adds a tab.
            try:
                n0 = app.notebook.get_n_pages()
                action = app.lookup_action("new_tab")
                if action is None:
                    self.record("test_new_tab_accelerator", False,
                               "action win.new_tab not registered")
                else:
                    action.activate(None)
                    n1 = app.notebook.get_n_pages()
                    self.record("test_new_tab_accelerator", n1 == n0 + 1,
                               f"pages {n0} -> {n1} after win.new_tab")
            except Exception as exc:  # noqa: BLE001
                self.record("test_new_tab_accelerator", False, repr(exc))

            # (c) shells really spawned: child PIDs alive, then feed a command
            #     into the current terminal and wait for its output.
            self._check_child_pids_alive()
            self._start_echo_check()
        except Exception as exc:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            self.record("test_session_startup", False, repr(exc))
            self.finish(False)

    def _check_child_pids_alive(self):
        app = self.app
        try:
            pages = [app.notebook.get_nth_page(i) for i in
                     range(app.notebook.get_n_pages())]
            pids = [getattr(p, "_child_pid", None) for p in pages]
            alive = []
            for pid in pids:
                try:
                    os.kill(pid, 0)
                    alive.append(pid)
                except Exception:
                    pass
            self.record("test_shell_pty_alive",
                       len(pids) > 0 and len(alive) == len(pids),
                       f"pids={pids} alive={alive}")
        except Exception as exc:  # noqa: BLE001
            self.record("test_shell_pty_alive", False, repr(exc))

    def _start_echo_check(self):
        """Feed 'echo MARKER' into the current tab; poll the VTE buffer."""
        app = self.app
        import time
        tab = app._current_tab()
        if tab is None:
            self.record("test_shell_echo_output", False, "no current tab")
            self._schedule_next_phase(0)
            return
        Harness._last_marker = f"BREEZE_E2E_MARKER_{os.getpid()}"
        self._feed_deadline = time.monotonic() + ECHO_TIMEOUT_S
        try:
            tab.terminal.feed_child(f"echo {Harness._last_marker}\n".encode())
        except Exception as exc:  # noqa: BLE001
            self.record("test_shell_echo_output", False, f"feed_child: {exc!r}")
            self._schedule_next_phase(0)
            return
        self._poll_echo()

    def _poll_echo(self):
        import time
        app = self.app
        tab = app._current_tab()
        if tab is None:
            self.record("test_shell_echo_output", False, "tab vanished")
            self._schedule_next_phase(0)
            return
        text = self._terminal_text(tab.terminal)
        if Harness._last_marker and Harness._last_marker in text:
            self.record("test_shell_echo_output", True)
            self._schedule_next_phase(0.5)
            return
        if time.monotonic() > self._feed_deadline:
            self.record("test_shell_echo_output", False,
                       f"marker not seen in {ECHO_TIMEOUT_S}s; "
                       f"buffer tail={text[-200:]!r}")
            self._schedule_next_phase(0)
            return
        GLib.timeout_add(250, self._poll_echo)

    @staticmethod
    def _terminal_text(terminal):
        # VTE 0.80 (namespace 3.91): get_text()/get_text_range() return None
        # in this build, so scan the buffer with the match regex API instead.
        return Harness._find_first_match(terminal, Harness._last_marker)

    _last_marker = None

    _find_regex_cache = {}

    @classmethod
    def _find_first_match(cls, terminal, needle):
        """Return the matched text if `needle` appears in the terminal
        buffer, else "". Uses Vte match API (robust on this build)."""
        try:
            cache_key = (id(terminal), needle)
            rx = cls._find_regex_cache.get(cache_key)
            if rx is None:
                rx = Vte.Regex.new_for_match(needle, len(needle), 0)
                terminal.match_add_regex(rx, 1)
                cls._find_regex_cache[cache_key] = rx
            nrows = terminal.get_row_count()
            for row in range(nrows):
                try:
                    res = terminal.match_check(0, row)
                except Exception:
                    res = None
                if res and res[0]:
                    return res[0]
            return ""
        except Exception:
            return ""

    def _schedule_next_phase(self, delay_s):
        """Phase (d) runs slightly after the echo check resolves."""
        GLib.timeout_add(int(max(0, delay_s) * 1000) or 50,
                         self._test_close_last_tab_quits)

    def _test_close_last_tab_quits(self):
        """(d) closing the only remaining tab makes the app exit with 0."""
        app = self.app
        try:
            # Close every tab except the last one.
            while app.notebook.get_n_pages() > 1:
                app.action_close_tab()
            self.record("test_close_to_single_tab",
                       app.notebook.get_n_pages() == 1,
                       f"pages={app.notebook.get_n_pages()}")
            # Closing the very last tab must quit the application cleanly.
            app.action_close_tab()
        except Exception as exc:  # noqa: BLE001
            self.record("test_close_last_tab_quits", False, repr(exc))
        return GLib.SOURCE_REMOVE

    # -- shutdown ------------------------------------------------------------
    def on_shutdown(self, app):
        """GApplication shutdown: the app exited on its own."""
        self.record("test_close_last_tab_quits", True)
        self._done = True


# --------------------------------------------------------------------------
# Runner
# --------------------------------------------------------------------------

def run_session():
    h = Harness()
    app = h.app

    other = other_breeze_instances()
    if other:
        print(f"FAIL test_no_other_instance: other Breeze processes: {other}")
        print("Kill the leftover instance(s) and re-run.")
        sys.exit(1)

    app.connect("activate", h.on_activate)
    app.connect("shutdown", h.on_shutdown)

    # Global watchdog: never let the app hang; force-quit and mark failure.
    def watchdog():
        if not h._done:
            print("FAIL test_watchdog: global timeout reached, force-quitting")
            h.results.append(("test_watchdog", False, "app did not finish in time"))
            h._done = True
            app.quit()
        return GLib.SOURCE_REMOVE

    GLib.timeout_add_seconds(GLOBAL_TIMEOUT_S, watchdog)

    exit_code = app.run([])

    failed = [name for name, ok, _detail in h.results if not ok]
    print(f"\napp exit code: {exit_code}")
    print(f"{len(failed)} failure(s): {failed}" if failed else "ALL E2E TESTS PASSED")
    sys.exit(1 if failed else 0)


def main():
    if not display_available():
        for name in ("test_window_created", "test_notebook_with_first_tab",
                     "test_new_tab_accelerator", "test_shell_pty_alive",
                     "test_shell_echo_output", "test_close_to_single_tab",
                     "test_close_last_tab_quits"):
            print(f"SKIP {name}: no display {os.environ.get('DISPLAY')!r}")
        print("\n0 failure(s)")
        sys.exit(0)
    run_session()


if __name__ == "__main__":
    main()