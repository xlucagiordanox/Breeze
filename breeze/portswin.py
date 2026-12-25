"""Breeze port viewer window (button next to the IP label).

Public API (contract implemented here):

    show_port_window(parent) -> None
        Open a GTK4 window listing the TCP/UDP ports this machine listens
        on, plus the processes owning them. ``parent`` is the main
        Gtk.ApplicationWindow (may be None). The listing runs in a
        background thread as soon as the window opens.

Implementation notes:
- The actual probing lives in breeze.ports (pure stdlib, headless-safe).
  This module only builds GTK widgets; importing it performs no widget
  instantiation, so it is safe to import without a display.
- The worker thread never touches GTK widgets directly: it publishes
  results through GLib.idle_add, keeping all UI mutation on the main
  thread (same pattern as breeze.nethosts).
- Column alignment: ONE shared Gtk.Grid holds every cell of every row
  (header + data). GTK measures the whole grid as a unit, so column N of
  every row lines up with column N of the header — real table alignment
  without ColumnView (whose column sizing misbehaves in some PyGObject
  bindings).
- No new dependencies: GTK4 + PyGObject only, same as the rest of Breeze.
"""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")

from gi.repository import GLib, Gtk  # noqa: E402

from breeze import locales, ports  # noqa: E402

# Column specs: (locale key, fixed width or 0 for flexible, min width)
_COLS = [
    ("ports_col_proto", 80, 0),
    ("ports_col_port", 80, 0),
    ("ports_col_address", 0, 120),   # flexible, grows
    ("ports_col_pid", 72, 0),
    ("ports_col_process", 0, 100),   # flexible, grows
]


class PortWindow(Gtk.Window):
    """Window listing local listening ports and their owning processes.

    Columns: protocol, port, bind address, PID, process name. The header
    shows the scan state (running / finished / error) and a rescan button.
    """

    def __init__(self, parent=None):
        super().__init__(title=locales.t("ports_title"))
        # Never show the generic python-logo icon for this window.
        try:
            self.set_default_icon_name("network-server-symbolic")
        except Exception:
            pass
        if parent is not None:
            self.set_transient_for(parent)
            self.set_modal(False)
        self.set_default_size(640, 480)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_top(12)
        box.set_margin_bottom(12)
        box.set_margin_start(12)
        box.set_margin_end(12)

        # Status row: state label + rescan button.
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._status = Gtk.Label(label=locales.t("ports_scan_running"),
                                 xalign=0.0)
        self._status.add_css_class("dim-label")
        self._status.set_hexpand(True)
        rescan = Gtk.Button(label=locales.t("network_rescan"))
        rescan.connect("clicked", lambda *_: self._start_scan())
        header.append(self._status)
        header.append(rescan)
        box.append(header)

        # Port list inside a scrolled window.
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scroll.set_vexpand(True)
        self._table = self._build_table()
        scroll.set_child(self._table)
        box.append(scroll)

        close_btn = Gtk.Button(label=locales.t("network_close"))
        close_btn.connect("clicked", lambda *_: self.close())
        box.append(close_btn)

        self.set_child(box)

        # Scan bookkeeping (guarded by the GLib main context).
        self._scan_generation = 0
        self._row_count = 0
        self._start_scan()

    # ------------------------------------------------------------------
    # Scanning
    # ------------------------------------------------------------------
    def _start_scan(self) -> None:
        """Kick off one background scan; stale results are ignored."""
        self._scan_generation += 1
        generation = self._scan_generation
        self._clear_rows()
        self._set_status(locales.t("ports_scan_running"))
        import threading

        def worker():
            try:
                socks = ports.listening_sockets()
                error = None
            except Exception as exc:  # noqa: BLE001
                socks, error = [], exc
            GLib.idle_add(self._on_scan_done, generation, socks, error)

        threading.Thread(target=worker, daemon=True).start()

    def _on_scan_done(self, generation, socks, error):
        """Main-thread callback delivering one finished scan's results."""
        if generation != self._scan_generation:
            return GLib.SOURCE_REMOVE  # a newer scan superseded this one
        if error is not None:
            self._set_status(locales.t("ports_scan_failed"))
            return GLib.SOURCE_REMOVE

        for sock in socks:
            self._add_row(sock)

        if socks:
            self._set_status(locales.t("ports_scan_done_n", n=len(socks)))
        else:
            self._set_status(locales.t("ports_scan_empty"))
        return GLib.SOURCE_REMOVE

    def _set_status(self, text: str) -> None:
        try:
            self._status.set_text(text)
        except Exception:
            pass

    def _clear_rows(self) -> None:
        # Remove every data cell, keeping the header row (row 0).
        # Iterate from the end so removals don't shift the cursor.
        children = []
        child = self._table.get_first_child()
        while child is not None:
            children.append(child)
            child = child.get_next_sibling()
        # Header occupies row 0; remove everything after it.
        for widget in children[len(_COLS):]:
            self._table.remove(widget)
        self._row_count = 0

    # ------------------------------------------------------------------
    # Table
    # ------------------------------------------------------------------
    def _build_table(self) -> Gtk.Grid:
        """One shared grid: header row + every data row's cells."""
        table = Gtk.Grid()
        table.set_column_spacing(12)
        table.set_row_spacing(2)

        # Header row (row 0).
        for col_idx, (key, fixed_w, min_w) in enumerate(_COLS):
            label = Gtk.Label(label=locales.t(key), xalign=0.0)
            label.add_css_class("dim-label")
            if fixed_w:
                label.set_size_request(fixed_w, -1)
            else:
                label.set_hexpand(True)
                if min_w:
                    label.set_size_request(min_w, -1)
            table.attach(label, col_idx, 0, 1, 1)
        return table

    def _add_row(self, sock: dict) -> None:
        """Attach one row's cells directly into the shared grid."""
        pid = sock.get("pid", 0)
        proc = sock.get("process", "") or ""
        if not proc and pid:
            proc = ports._process_name(pid)
        values = [
            sock.get("proto", ""),
            str(sock.get("port", 0)),
            sock.get("address", "") or "",
            str(pid) if pid else "",
            proc,
        ]

        row = self._row_count + 1
        for col_idx, value in enumerate(values):
            _key, fixed_w, min_w = _COLS[col_idx]
            label = Gtk.Label(label=value, xalign=0.0)
            label.set_ellipsize(3)  # PANGO_ELLIPSIZE_END
            if fixed_w:
                label.set_size_request(fixed_w, -1)
            else:
                label.set_hexpand(True)
                if min_w:
                    label.set_size_request(min_w, -1)
            self._table.attach(label, col_idx, row, 1, 1)
        self._row_count += 1


def show_port_window(parent) -> None:
    """Open the port viewer window (transient to parent)."""
    win = PortWindow(parent=parent)
    win.present()