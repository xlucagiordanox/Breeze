"""Breeze local-network host scanner window (magnifier button).

Public API (contract implemented here):

    show_host_list(parent) -> None
        Open a GTK4 window that lists the hosts found on the local
        network. ``parent`` is the main Gtk.ApplicationWindow (may be
        None). The scan runs in a background thread as soon as the window
        opens; rows appear live as hosts are discovered.

Implementation notes:
- The actual discovery lives in breeze.network (pure stdlib, headless-safe).
  This module only builds GTK widgets; importing it performs no widget
  instantiation, so it is safe to import without a display.
- The scan thread never touches GTK widgets directly: it publishes
  progress through a GLib main-context timeout (thread-safe signal
  emission), keeping all UI mutation on the main thread.
- No new dependencies: GTK4 + PyGObject only, same as the rest of Breeze.
"""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")

from gi.repository import GLib, Gtk  # noqa: E402

from breeze import locales, network  # noqa: E402


class HostListWindow(Gtk.Window):
    """Window listing local-network hosts discovered by a background scan.

    Columns: IP address, hostname (when resolvable), MAC address (when
    known from the ARP/neighbor table). The header label shows the scan
    state (running / finished / error).
    """

    def __init__(self, parent=None):
        super().__init__(title=locales.t("network_hosts_title"))
        # Never show the generic python-logo icon for this window: use the
        # same symbolic search icon as the magnifier button.
        try:
            self.set_default_icon_name("system-search-symbolic")
        except Exception:
            pass
        if parent is not None:
            self.set_transient_for(parent)
            self.set_modal(False)
        self.set_default_size(560, 420)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_top(12)
        box.set_margin_bottom(12)
        box.set_margin_start(12)
        box.set_margin_end(12)

        # Status row: state label + rescan button.
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._status = Gtk.Label(label=locales.t("network_scan_running"),
                                 xalign=0.0)
        self._status.add_css_class("dim-label")
        self._status.set_hexpand(True)
        rescan = Gtk.Button(label=locales.t("network_rescan"))
        rescan.connect("clicked", lambda *_: self._start_scan())
        header.append(self._status)
        header.append(rescan)
        box.append(header)

        # Host list inside a scrolled window.
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scroll.set_vexpand(True)
        self._listbox = Gtk.ListBox()
        self._listbox.add_css_class("boxed-list")
        self._listbox.connect("row-activated", self._on_row_activated)
        scroll.set_child(self._listbox)
        box.append(scroll)

        close_btn = Gtk.Button(label=locales.t("network_close"))
        close_btn.connect("clicked", lambda *_: self.close())
        box.append(close_btn)

        self.set_child(box)

        # Scan bookkeeping (guarded by the GLib main context).
        self._scan_generation = 0
        self._host_count = 0
        self._start_scan()

    # ------------------------------------------------------------------
    # Scanning
    # ------------------------------------------------------------------
    def _start_scan(self) -> None:
        """Kick off one background scan; stale results are ignored."""
        self._scan_generation += 1
        generation = self._scan_generation
        self._host_count = 0
        self._clear_rows()
        self._set_status(locales.t("network_scan_running"))
        import threading

        def worker():
            try:
                hosts = network.discover_hosts()
                error = None
            except Exception as exc:  # noqa: BLE001
                hosts, error = [], exc
            GLib.idle_add(self._on_scan_done, generation, hosts, error)

        threading.Thread(target=worker, daemon=True).start()

    def _on_scan_done(self, generation, hosts, error):
        """Main-thread callback delivering one finished scan's results."""
        if generation != self._scan_generation:
            return GLib.SOURCE_REMOVE  # a newer scan superseded this one
        if error is not None:
            self._set_status(locales.t("network_scan_failed"))
            return GLib.SOURCE_REMOVE
        self._host_count = len(hosts)
        for host in hosts:
            self._add_row(host)
        if self._host_count:
            self._set_status(locales.t("network_scan_done_n",
                                       n=self._host_count))
        else:
            self._set_status(locales.t("network_scan_empty"))
        return GLib.SOURCE_REMOVE

    def _set_status(self, text: str) -> None:
        try:
            self._status.set_text(text)
        except Exception:
            pass

    def _clear_rows(self) -> None:
        child = self._listbox.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self._listbox.remove(child)
            child = nxt

    # ------------------------------------------------------------------
    # Rows
    # ------------------------------------------------------------------
    def _add_row(self, host: dict) -> None:
        """One list row: IP (bold), hostname, MAC."""
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        row.set_margin_top(4)
        row.set_margin_bottom(4)
        row.set_margin_start(8)
        row.set_margin_end(8)

        ip_label = Gtk.Label(label=host.get("ip", ""), xalign=0.0)
        ip_label.set_hexpand(True)
        row.append(ip_label)

        hostname = host.get("hostname", "") or ""
        name_label = Gtk.Label(label=hostname, xalign=0.0)
        name_label.add_css_class("dim-label")
        name_label.set_hexpand(True)
        name_label.set_visible(bool(hostname))
        row.append(name_label)

        mac = host.get("mac", "") or ""
        mac_label = Gtk.Label(label=mac, xalign=0.0)
        mac_label.add_css_class("dim-label")
        mac_label.set_hexpand(False)
        mac_label.set_visible(bool(mac))
        row.append(mac_label)

        # Copy the IP to the clipboard when the row is activated.
        row.set_tooltip_text(locales.t("network_row_tooltip"))
        self._listbox.append(row)
        self._listbox.show()

    def _on_row_activated(self, _listbox, row) -> None:
        """Double-click / Enter on a row copies its IP to the clipboard."""
        try:
            ip = None
            child = row.get_first_child()
            while child is not None:
                if isinstance(child, Gtk.Label):
                    ip = child.get_text()
                    break
                child = child.get_next_sibling()
            if not ip:
                return
            display = _get_default_display(self)
            if display is None:
                return
            clipboard = display.get_clipboard()
            clipboard.set_text(ip)
        except Exception:
            pass  # clipboard is best-effort only


def _get_default_display(widget):
    try:
        return widget.get_display()
    except Exception:
        return None


def show_host_list(parent) -> None:
    """Open the local-network hosts window (transient to parent)."""
    win = HostListWindow(parent=parent)
    win.present()