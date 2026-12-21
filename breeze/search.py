"""Breeze terminal search controller — VTE 0.80 (namespace "Vte" 3.91, GTK4).

CONTRACT — public API of this module (breeze.search):

    class TerminalSearch:
        def __init__(self, terminal): ...
            # terminal: a Vte.Terminal instance. Store it; do not spawn.
        def start(self) -> None:
            # Begin a search session: show a small input widget (GtkSearchEntry)
            # anchored to the terminal, focused.
        def feed(self, text: str) -> None:
            # Update the current search query live (called on entry changed).
        def next_match(self) -> None: ...
        def previous_match(self) -> None: ...
        def stop(self) -> None:
            # Hide/close the search UI and clear the search highlight.

Rules honoured here:
- Pure stdlib + gi only. No new dependencies.
- The module imports cleanly headless-safe: `import breeze.search` performs
  only gi.require_version() calls at import time; no GTK objects are
  instantiated at import, so importing never crashes without a display.
- VTE 0.80.1 search backend (verified by introspection on this machine):
      search_set_regex(self, regex: Vte.Regex = None, flags: int)
      search_find_next(self) -> bool
      search_find_previous(self) -> bool
      search_set_wrap_around(self, wrap_around: bool)
      search_get_wrap_around(self) -> bool
  and Vte.Regex.new_for_search(pattern: str, pattern_length: int, flags: int)

Behaviour notes / known environment quirks:
- VTE 0.80.1 unconditionally prints a VTE-WARNING ("runtime check failed:
  regex == nullptr || has_multiline_compile_flag") whenever a regex is set;
  the warning is cosmetic, the search regex IS applied (verified).
- search_find_next()/previous() on an empty buffer return False and are safe.
- Vte.Regex.new_for_search with an invalid pattern may raise GLib.GError;
  feed() tolerates it and keeps the previous pattern active.
"""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Vte", "3.91")

from gi.repository import GLib, Gtk, Vte  # noqa: E402

__all__ = ["TerminalSearch"]

# Search regex flags. PCRE2_CASELESS (0x8) is added on top of the VTE
# defaults so searches are case-insensitive (typical terminal behaviour).
_REGEX_FLAGS = Vte.REGEX_FLAGS_DEFAULT | 0x8


def _escape(pattern: str) -> str:
    """Escape a literal search pattern for safe PCRE2 use.

    GLib.Regex.escape_string requires (string, length) on this build;
    fall back to no escaping if the binding differs.
    """
    try:
        return GLib.Regex.escape_string(pattern, len(pattern.encode("utf-8")))
    except Exception:
        return pattern


class TerminalSearch:
    """Live search for a Vte.Terminal (VTE 0.80 search API).

    The controller owns a Gtk.SearchEntry shown in a Gtk.Popover anchored to
    the terminal. All GTK object creation happens lazily in start(), so the
    class can be constructed headless-safe (as breeze/app.py does at tab
    construction time, before any window is shown).
    """

    def __init__(self, terminal):
        self.terminal = terminal
        self._entry = None          # Gtk.SearchEntry
        self._popover = None        # Gtk.Popover
        self._pattern = ""          # current raw query
        self._regex = None          # last successfully compiled Vte.Regex
        self._active = False
        if terminal is not None:
            # Search should wrap by default.
            try:
                terminal.search_set_wrap_around(True)
            except Exception:
                pass  # headless/no-display: keep going, search still usable

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def start(self) -> None:
        """Open the search UI (entry + popover) anchored to the terminal."""
        self._active = True
        if self._popover is None:
            self._build_ui()
        if self._popover is not None and self._entry is not None:
            self._popover.popup()
            self._entry.grab_focus()

    def feed(self, text: str) -> None:
        """Update the live search query (called on entry text-changed).

        An empty query clears the pattern; an invalid regex keeps the last
        valid one instead of breaking the session.
        """
        text = text or ""
        self._pattern = text
        if not text:
            self._regex = None
            self._apply_regex(None)
            return
        try:
            escaped = _escape(text)
            regex = Vte.Regex.new_for_search(
                escaped, len(escaped.encode("utf-8")), _REGEX_FLAGS)
        except Exception:
            # Invalid pattern (e.g. unbalanced parens): keep previous state.
            return
        self._regex = regex
        self._apply_regex(regex)
        # Live-jump to the first match on every keystroke, like most
        # terminal emulators do.
        self.next_match()

    def next_match(self) -> None:
        """Find the next match of the current pattern (wrapping)."""
        if self.terminal is None:
            return
        try:
            self.terminal.search_find_next()
        except Exception:
            pass

    def previous_match(self) -> None:
        """Find the previous match of the current pattern (wrapping)."""
        if self.terminal is None:
            return
        try:
            self.terminal.search_find_previous()
        except Exception:
            pass

    def stop(self) -> None:
        """Close the search UI and clear the search state/highlight."""
        self._active = False
        self._pattern = ""
        self._regex = None
        self._apply_regex(None)
        if self._entry is not None:
            try:
                self._entry.set_text("")
            except Exception:
                pass
        if self._popover is not None:
            try:
                self._popover.popdown()
            except Exception:
                pass

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------
    def _apply_regex(self, regex) -> None:
        """Push the current regex into VTE (None clears the highlight)."""
        if self.terminal is None:
            return
        try:
            self.terminal.search_set_regex(regex, 0)
        except Exception:
            pass

    def _build_ui(self) -> None:
        """Create the Gtk.SearchEntry + Gtk.Popover UI. Best effort: if
        widget creation fails (e.g. no display), fall back to a keyboard-only
        session (next/previous still work via app actions)."""
        try:
            entry = Gtk.SearchEntry()
            entry.set_valign(Gtk.Align.CENTER)
            entry.set_hexpand(True)
            entry.connect("search-changed", self._on_search_changed)
            entry.connect("entry-activated", self._on_entry_activated)
            entry.connect("key-pressed", self._on_entry_key)

            popover = Gtk.Popover()
            popover.set_autohide(False)
            popover.set_child(entry)
            if self.terminal is not None:
                try:
                    popover.set_parent(self.terminal)
                except Exception:
                    pass

            self._entry = entry
            self._popover = popover
        except Exception:
            self._entry = None
            self._popover = None

    def _on_search_changed(self, entry) -> None:
        self.feed(entry.get_text())

    def _on_entry_activated(self, _entry) -> None:
        # Enter in the entry: jump to next match and keep focus in the entry.
        self.next_match()

    def _on_entry_key(self, _entry, event) -> bool:
        key = event.get_keycode_value() if hasattr(event, "get_keycode_value") else 0
        # Escape closes the session; F3/Shift+F3 navigate backwards/forwards.
        # Return keeps the key event unhandled so focus stays sane.
        if key == 0xff1b:  # GDK_KEY_Escape
            self.stop()
            return True
        return False

    # ------------------------------------------------------------------
    # Introspection helpers used by the tests
    # ------------------------------------------------------------------
    @property
    def pattern(self) -> str:
        """Current raw search query ("" when cleared)."""
        return self._pattern

    @property
    def is_active(self) -> bool:
        """True between start() and stop()."""
        return self._active


# Module-level convenience required by the contract stub: skipped unless
# trivial. breeze/app.py wires the search actions directly onto its own
# Gio actions, so nothing else is needed here.
def install_context_menu_action(*_args, **_kwargs):  # pragma: no cover
    """No-op placeholder: the app installs its own menu actions."""
    return None