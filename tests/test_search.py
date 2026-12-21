"""Contract tests for breeze.search.

Contract (per the stub docstring): breeze.search exposes
    class TerminalSearch:
        __init__(terminal)     # store a Vte.Terminal; do not spawn
        start() -> None        # show search input UI, focused
        feed(text) -> None     # live query update (entry changed)
        next_match() -> None
        previous_match() -> None
        stop() -> None         # hide UI, clear highlight
Tests are written against the contract, not implementation details.
Runnable as a plain script: python3 tests/test_search.py
Tests needing a real Vte.Terminal skip gracefully when there is no
usable display (Vte.Terminal() segfaults headless on this box).
"""

import os
import sys

# Make the project root importable when running as a plain script.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _have_display():
    """True if a DISPLAY is set and Vte.Terminal can be constructed."""
    if not os.environ.get("DISPLAY"):
        return False
    try:
        import gi
        gi.require_version("Gtk", "4.0")
        gi.require_version("Vte", "3.91")
        from gi.repository import Vte
        Vte.Terminal()  # noqa: F841 — crash-safe check done by caller
        return True
    except Exception:
        return False


def test_module_imports_headless_safe():
    """`import breeze.search` must not crash without a display.

    The module is importable even when DISPLAY is unset (this test runs
    headless-safe by construction: it only imports, never instantiates).
    """
    saved = os.environ.pop("DISPLAY", None)
    try:
        import importlib
        import breeze.search as search_mod
        importlib.reload(search_mod)
        assert hasattr(search_mod, "TerminalSearch"), \
            "breeze.search must expose TerminalSearch"
    finally:
        if saved is not None:
            os.environ["DISPLAY"] = saved


def test_public_api_surface():
    from breeze import search as search_mod

    cls = search_mod.TerminalSearch
    for name in ("__init__", "start", "feed", "next_match",
                 "previous_match", "stop"):
        assert hasattr(cls, name), f"TerminalSearch missing method {name!r}"
        assert callable(getattr(cls, name)), f"{name} must be callable"


def test_constructor_accepts_terminal_and_exposes_pattern():
    """__init__ stores the terminal without spawning anything."""
    from breeze import search as search_mod

    if not _have_display():
        print("SKIP test_constructor_accepts_terminal_and_exposes_pattern "
              "(no usable DISPLAY)")
        return

    import gi
    gi.require_version("Vte", "3.91")
    from gi.repository import Vte

    term = Vte.Terminal()
    ts = search_mod.TerminalSearch(term)
    assert ts.terminal is term, "TerminalSearch must store the terminal"
    # Constructing must not raise and must not require start() first.
    assert ts.pattern == ""


def test_feed_and_state_tracking():
    """feed() updates the live query; empty text clears it."""
    from breeze import search as search_mod

    if not _have_display():
        print("SKIP test_feed_and_state_tracking (no usable DISPLAY)")
        return

    import gi
    gi.require_version("Vte", "3.91")
    from gi.repository import Vte

    term = Vte.Terminal()
    ts = search_mod.TerminalSearch(term)
    ts.feed("hello")
    assert ts.pattern == "hello", "feed() must record the query"
    ts.feed("")
    assert ts.pattern == "", "empty feed() must clear the query"
    ts.feed(None)  # tolerant of None
    assert ts.pattern == ""


def _pump(ms=200):
    """Run the GLib main context briefly so VTE processes pending work."""
    import time
    from gi.repository import GLib
    ctx = GLib.MainContext.default()
    end = time.time() + ms / 1000.0
    while time.time() < end:
        while ctx.pending():
            ctx.iteration(False)


def test_feed_invalid_regex_does_not_raise():
    """An invalid pattern must be tolerated (keep previous state)."""
    from breeze import search as search_mod

    if not _have_display():
        print("SKIP test_feed_invalid_regex_does_not_raise (no DISPLAY)")
        return

    import gi
    gi.require_version("Vte", "3.91")
    from gi.repository import Vte

    term = Vte.Terminal()
    ts = search_mod.TerminalSearch(term)
    ts.feed("valid")
    before = ts.pattern
    ts.feed("(")  # invalid PCRE2 pattern
    # Contract: must not raise; pattern state stays consistent.
    assert ts.pattern in (before, "("), "feed() must not corrupt state"


def test_next_previous_stop_on_empty_terminal():
    """next/previous/stop must be safe no-ops-ish on an empty terminal."""
    from breeze import search as search_mod

    if not _have_display():
        print("SKIP test_next_previous_stop_on_empty_terminal (no DISPLAY)")
        return

    import gi
    gi.require_version("Vte", "3.91")
    from gi.repository import Vte

    term = Vte.Terminal()
    ts = search_mod.TerminalSearch(term)
    ts.feed("abc")
    ts.next_match()       # must not raise on empty buffer
    ts.previous_match()    # must not raise on empty buffer
    ts.stop()              # must not raise
    assert ts.pattern == "", "stop() must clear the query"


def test_start_stop_lifecycle():
    """start()/stop() toggle session state without raising."""
    from breeze import search as search_mod

    if not _have_display():
        print("SKIP test_start_stop_lifecycle (no DISPLAY)")
        return

    import gi
    gi.require_version("Vte", "3.91")
    from gi.repository import Vte

    term = Vte.Terminal()
    ts = search_mod.TerminalSearch(term)
    ts.start()
    assert ts.is_active is True, "start() must activate the session"
    ts.feed("zz")
    ts.stop()
    assert ts.is_active is False, "stop() must deactivate the session"
    assert ts.pattern == ""


def test_search_regex_is_actually_applied_to_vte():
    """feed() must push a working regex into the Vte.Terminal backend.

    Verified via Vte.Terminal.search_get_regex() roundtrip: after a non-empty
    feed the terminal reports a non-null regex; after stop() it is cleared.
    """
    from breeze import search as search_mod

    if not _have_display():
        print("SKIP test_search_regex_is_actually_applied_to_vte (no DISPLAY)")
        return

    import gi
    gi.require_version("Vte", "3.91")
    from gi.repository import Vte

    term = Vte.Terminal()
    ts = search_mod.TerminalSearch(term)
    ts.feed("needle")
    _pump()  # let VTE process the search_set_regex call
    regex = term.search_get_regex()
    assert regex is not None, \
        "feed() must apply the search regex to the terminal"
    ts.stop()
    _pump()
    assert term.search_get_regex() is None, \
        "stop() must clear the search regex (highlight reset)"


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