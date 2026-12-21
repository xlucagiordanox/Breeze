# Breeze — User Guide

Breeze is a lightweight tabbed terminal for Linux, built on GTK4 and VTE 3.91.
This guide covers installation, day-to-day use, theming, language selection and
window transparency.

## Table of contents

1. [Getting started](#getting-started)
2. [Installation](#installation)
3. [The main window](#the-main-window)
4. [Managing tabs](#managing-tabs)
5. [Keyboard shortcuts](#keyboard-shortcuts)
6. [Themes](#themes)
7. [Language (English / Italian)](#language-english--italian)
8. [Window transparency](#window-transparency)
9. [Font size](#font-size)
10. [Configuration file](#configuration-file)
11. [Troubleshooting](#troubleshooting)

## Getting started

Breeze is a single-window terminal application. When you launch it you get one
GTK4 window containing a notebook of terminal tabs. Every tab is a fully
independent VTE terminal with its own shell process (PTY), so you can run
different commands, different shells or long-running jobs in parallel without
them interfering with each other.

## Installation

### Requirements

- Linux
- Python 3.10+
- GTK4 with GObject introspection (`gir1.2-gtk-4.0`)
- VTE 3.91 bindings (`vte-2.91` / `gir1.2-vte-3.91`)
- PyGObject (`python3-gi`)

### From source

```bash
cd /path/to/breeze
python3 -m breeze
```

Running from the source tree is the simplest option: no installation step is
required as long as the system provides GTK4, VTE and PyGObject.

### As a Python package

If the project ships a `pyproject.toml`, you can install it into your user
environment:

```bash
pip install --user .
breeze
```

## The main window

The window consists of:

- A **menu bar** (File / Edit / View / Help). Menu labels are translated into
  the active UI language (English by default, Italian available).
- A **notebook of tabs** along the top. Each tab label shows the tab title and
  a close button (×).
- The **terminal area**, which displays the active tab's VTE terminal.

The window title shows the number of open tabs, e.g. `Breeze — Terminal (3)`.

## Managing tabs

| Action | How |
|---|---|
| Open a new tab | `Ctrl+Shift+T` or **File → New Tab** |
| Close the current tab | `Ctrl+W` or the × button on the tab label |
| Next tab | `Ctrl+PageDown` |
| Previous tab | `Ctrl+PageUp` |

Each tab runs its own shell instance: typing in one tab never affects another.
When a shell exits (for example after `exit` or `Ctrl+D`), its tab is removed
automatically. Closing the last tab quits Breeze.

## Keyboard shortcuts

| Shortcut | Action |
|---|---|
| `Ctrl+Shift+T` | New tab |
| `Ctrl+W` | Close current tab |
| `Ctrl+PageDown` | Next tab |
| `Ctrl+PageUp` | Previous tab |
| `Ctrl+Shift+C` | Copy selection |
| `Ctrl+Shift+V` | Paste |
| `Ctrl+=` | Increase font size |
| `Ctrl+-` | Decrease font size |
| `Ctrl+L` | Reset (clear) terminal |
| `Ctrl+Q` | Quit |

A right-click context menu on the terminal also provides Copy / Paste / Clear.

## Themes

Six themes are built in. Choose one from **View → Theme**; the selection is
applied immediately to the current terminal and saved to the configuration file
so it persists across sessions.

| Theme id | Description |
|---|---|
| `dark` | Dracula/One Dark inspired dark theme with purple accents |
| `light` | Clean light theme similar to One Light / GitHub Light |
| `solarized-dark` | Ethan Schoonover's Solarized, dark base |
| `solarized-light` | Ethan Schoonover's Solarized, light base |
| `monochrome` | Pure black & white with gray ramps only |
| `ocean` | Deep blue theme with cool aquatic tones |

Each theme defines the terminal background, foreground, cursor color, accent
color and a full 16-color ANSI palette, so `ls --color`, vim, and other
color-aware programs render consistently with the chosen theme.

## Language (English / Italian)

Menu labels are internationalized. The default UI language is **English**.

To switch language, open **View → Language** and pick **EN** or **IT**. The
menu bar is rebuilt instantly with the new labels, and the choice is saved to
the configuration file, so the next launch starts in the language you selected.

Unknown or missing translations fall back to English gracefully.

## Window transparency

Breeze can make the whole window semi-transparent so you can see what is behind
it (useful on tiling window managers and desktops with compositing).

Open **View → Opacity** and use the slider:

- **1.0** — fully opaque (default behavior)
- **0.0** — fully transparent
- Values in between give graduated transparency.

On platforms where GTK4 supports window surface opacity, the effect is native.
Where it does not, Breeze falls back to a translucent CSS background, so the
effect is still visible through the compositor. The opacity value is persisted
in the configuration file.

## Font size

Use `Ctrl+=` to increase and `Ctrl+-` to decrease the terminal font size (minimum
6 pt). The chosen size is saved and restored on the next launch.

## Configuration file

All persistent settings live in:

```
~/.config/breeze/config.json
```

The file is created/updated automatically whenever a setting changes (theme,
language, font size, opacity, window size, scrollback). It is plain JSON and
can be edited by hand while Breeze is closed. Typical contents:

```json
{
  "theme": "dark",
  "language": "en",
  "font": "Monospace 11",
  "opacity": 1.0,
  "scrollback_lines": 10000,
  "window_size": [900, 600],
  "shell": ""
}
```

If the file is deleted, Breeze recreates it with default values on next launch.

## Troubleshooting

- **"Namespace Gtk 4.0 not available" / VTE import error** — the GTK4 or VTE
  typelibs are missing. Install the system packages for GTK4 and VTE 3.91
  (on Debian/Ubuntu: `gir1.2-gtk-4.0` and the VTE introspection package).
- **Transparency has no effect** — your compositor may not support window
  opacity; Breeze then uses a translucent background fallback, which requires a
  running compositor (picom, GNOME/KWin compositor, etc.).
- **Menu language did not change** — switch via **View → Language**; the menu
  bar updates immediately. If it still shows English, check that
  `~/.config/breeze/config.json` contains the desired `"language"` value and is
  writable.
- **Tab disappeared after typing `exit`** — expected behavior: closing the
  shell closes its tab. Closing the last tab exits Breeze.

## License

MIT — see the [LICENSE](../LICENSE) file.