<p align="center">
  <img src="docs/img/breeze-icon.png" alt="Breeze icon" width="128" height="128">
</p>

<h1 align="center">Breeze</h1>

A lightweight Linux terminal built with **GTK4** and **VTE 3.91**, designed around
a single window with multiple independent terminal tabs, selectable color themes,
an integrated music player bar and window transparency.

Breeze is a plain Python package: it uses the system GTK4 and VTE libraries
through PyGObject, so there is nothing to compile and no pip dependencies to install.

## Features

- **Single window, multiple tabs** — one GTK4 application window hosts a notebook
  of VTE terminal tabs. Each tab runs its own PTY shell instance, so tabs are fully
  independent terminals that share one window (and one transparency setting).
- **Six built-in themes** — `dark` (Dracula-flavored), `light`,
  `solarized-dark`, `solarized-light`, `monochrome` and `ocean`, plus
  **100 extra generated color-combination themes** (106 in total).
  Pick one from the theme selector.
- **Music player bar** — a GStreamer-backed audio bar under the terminal: open
  audio file, previous/play-pause/stop/next, a draggable seek bar, playback time
  ('position / duration'), volume control and automatic queue looping across all
  audio files of the loaded folder.
- **System stats strip** — optional CPU / GPU / GPU temperature / RAM / network
  readouts above the music bar, each toggleable from the **View** menu.
- **Local network scanner** — a magnifier button in the menu bar opens a window
  listing every host on the local network: IP address, hostname (resolved via
  /etc/hosts, mDNS and reverse DNS) and MAC address. Background scan with a
  rescan button; click a row to copy its IP.
- **In-terminal search** — find text in the active tab (`Ctrl+Shift+F`).
- **Window transparency** — an **Opacity** slider in the **View** menu sets the
  transparency of the whole window; on compositors without surface opacity,
  Breeze falls back to a translucent CSS background.
- **Persistent configuration** — theme, language, font size, opacity, scrollback
  and window size are saved to `~/.config/breeze/config.json` and restored on
  the next launch.

## Requirements

- Linux
- Python 3.10 or newer
- GTK4 (`gir1.2-gtk-4.0`)
- VTE 3.91 (`gir1.2-vte-3.91` or the `vte-2.91` typelib package)
- PyGObject (`python3-gi`)

On Debian/Ubuntu:

```bash
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-gtksource-4 vte-2.91 typelib-Vte-3.91
```

(Package names may vary by distribution; the essential pieces are GTK4, VTE and
the GObject introspection bindings.)

## Installation

From the project root:

```bash
# Run directly from the source tree
python3 -m breeze
```

Or install it as a package (optional):

```bash
pip install .
breeze   # entry point provided by the package
```

## Quick start

```bash
python3 -m breeze
```

Breeze opens a single window with one terminal tab. Use the keyboard shortcuts
below to manage tabs, or the menu bar (File / Edit / View / Help).

## Keyboard shortcuts

| Shortcut | Action |
|---|---|
| `Ctrl+Shift+T` | New tab (independent terminal instance) |
| `Ctrl+W` | Close the current tab |
| `Ctrl+PageDown` | Next tab |
| `Ctrl+PageUp` | Previous tab |
| `Ctrl+Shift+C` | Copy selection to clipboard |
| `Ctrl+Shift+V` | Paste from clipboard |
| `Ctrl+=` | Increase font size |
| `Ctrl+-` | Decrease font size |
| `Ctrl+L` | Reset (clear) the terminal |
| `Ctrl+Q` | Quit Breeze |

Closing the last tab exits the application; exiting a shell (`exit`, `Ctrl+D`)
closes its tab.

## Menus

- **File** — placeholder (reserved for future entries).
- **View** — system-stats checkboxes: CPU, GPU, GPU temperature, RAM, network.
- **Help** — placeholder (reserved for future entries).

Theme selection and the opacity slider live in the tab-bar / header area, and
keyboard shortcuts below cover tab management.

A right-click context menu on the terminal also offers Copy / Paste / Clear.

## Configuration

All settings are persisted in `~/.config/breeze/config.json` (created on first
change). You can edit the file while Breeze is not running, for example to set
a specific font or scrollback length.

## Documentation

- [docs/usage.md](docs/usage.md) — full user guide.

## License

See [LICENSE](LICENSE).