"""Breeze themes module.

CONTRACT (do not change signatures, children fill implementation):

    from breeze.themes import list_themes, get_theme

    list_themes() -> list[str]
        Returns sorted theme ids (lowercase ascii, hyphen-separated).
        Always includes: "dark", "light".

    get_theme(theme_id: str) -> dict
        Returns a dict with keys:
            "id":       str  (theme id)
            "name":     str  (human readable name, English)
            "bg":       str  (hex color "#rrggbb" - terminal background)
            "fg":       str  (hex color "#rrggbb" - terminal foreground)
            "cursor":   str  (hex color "#rrggbb")
            "accent":   str  (hex color "#rrggbb" - UI accent color)
            "palette":  list[str]  (16 hex colors, ANSI order: black, red,
                                    green, yellow, blue, magenta, cyan, white,
                                    bright black, ... bright white)
            "transparency": float  (0.0 = opaque, 1.0 = fully transparent;
                                    suggested window opacity for this theme)

    register_theme(theme_id, data) -> None   # used by tests only
"""

from __future__ import annotations

import re

# Registry of built-in themes, keyed by theme id.
_THEMES: dict[str, dict] = {}

# Valid hex color pattern: "#rrggbb"
_HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

# Required keys every theme dict must provide.
_REQUIRED_KEYS = ("id", "name", "bg", "fg", "cursor", "accent",
                  "palette", "transparency")


def register_theme(theme_id: str, data: dict) -> None:
    """Register or replace a theme. Used by tests only.

    Args:
        theme_id: lowercase ascii, hyphen-separated identifier.
        data: dict containing at least the contract keys. A copy is stored
            so later mutation of the caller's dict cannot corrupt the
            registry, and "id" is forced to match theme_id.
    """
    missing = [k for k in _REQUIRED_KEYS if k not in data]
    if missing:
        raise ValueError(f"theme {theme_id!r} missing keys: {missing}")
    palette = data["palette"]
    if not isinstance(palette, (list, tuple)) or len(palette) != 16:
        raise ValueError(f"theme {theme_id!r} palette must have 16 colors")
    for color in [data["bg"], data["fg"], data["cursor"], data["accent"], *palette]:
        if not _HEX_RE.match(str(color)):
            raise ValueError(f"theme {theme_id!r} has invalid hex color: {color!r}")
    transparency = float(data["transparency"])
    if not 0.0 <= transparency <= 1.0:
        raise ValueError(f"theme {theme_id!r} transparency must be in [0.0, 1.0]")
    theme = {k: data[k] for k in _REQUIRED_KEYS}
    theme["id"] = theme_id
    theme["palette"] = list(theme["palette"])
    _THEMES[theme_id] = theme


def list_themes() -> list[str]:
    """Return sorted theme ids (lowercase ascii, hyphen-separated)."""
    return sorted(_THEMES)


def get_theme(theme_id: str) -> dict:
    """Return a defensive copy of the theme dict for the given id.

    Raises KeyError for unknown theme ids.
    """
    theme = _THEMES[theme_id]
    result = dict(theme)
    result["palette"] = list(theme["palette"])
    return result


# --------------------------------------------------------------------------
# Built-in themes
#
# Palette order follows the ANSI convention:
#   0 black, 1 red, 2 green, 3 yellow, 4 blue, 5 magenta, 6 cyan, 7 white,
#   8 bright black, 9 bright red, 10 bright green, 11 bright yellow,
#   12 bright blue, 13 bright magenta, 14 bright cyan, 15 bright white.
# --------------------------------------------------------------------------

register_theme("dark", {
    "id": "dark",
    "name": "Dark (Dracula-flavored)",
    # Dracula / One Dark inspired dark theme.
    "bg": "#282a36",
    "fg": "#f8f8f2",
    "cursor": "#f8f8f2",
    "accent": "#bd93f9",
    "palette": [
        "#21222c",  # black
        "#ff5555",  # red
        "#50fa7b",  # green
        "#f1fa8c",  # yellow
        "#bd93c9",  # blue (dracula purple-blue)
        "#ff79c6",  # magenta
        "#8be9fd",  # cyan
        "#f8f8f2",  # white
        "#6272a4",  # bright black
        "#ff6e6e",  # bright red
        "#69ff94",  # bright green
        "#ffffa5",  # bright yellow
        "#d6acff",  # bright blue
        "#ff92df",  # bright magenta
        "#a4ffff",  # bright cyan
        "#ffffff",  # bright white
    ],
    "transparency": 0.10,
})

register_theme("light", {
    "id": "light",
    "name": "Light",
    # Clean light theme, similar to One Light / GitHub Light.
    "bg": "#fafafa",
    "fg": "#24292e",
    "cursor": "#24292e",
    "accent": "#005cc5",
    "palette": [
        "#24292e",  # black
        "#d03050",  # red
        "#22863a",  # green
        "#b08800",  # yellow
        "#005cc5",  # blue
        "#5a32a3",  # magenta
        "#008080",  # cyan
        "#6a737d",  # white
        "#9aa0a6",  # bright black
        "#ff3860",  # bright red
        "#28a745",  # bright green
        "#dbab09",  # bright yellow
        "#005f99",  # bright blue
        "#8a42ff",  # bright magenta
        "#31b3b3",  # bright cyan
        "#ffffff",  # bright white
    ],
    "transparency": 0.0,
})

register_theme("solarized-dark", {
    "id": "solarized-dark",
    "name": "Solarized Dark",
    # Ethan Schoonover's Solarized, dark base.
    "bg": "#002b36",
    "fg": "#839496",
    "cursor": "#93a1a1",
    "accent": "#268bd2",
    "palette": [
        "#073642",  # black
        "#dc322f",  # red
        "#859900",  # green
        "#b58900",  # yellow
        "#268bd2",  # blue
        "#d33682",  # magenta
        "#2aa198",  # cyan
        "#eee8d5",  # white
        "#002b36",  # bright black
        "#cb4b16",  # bright red
        "#586e75",  # bright green
        "#657b83",  # bright yellow
        "#839496",  # bright blue
        "#6c71c4",  # bright magenta
        "#93a1a1",  # bright cyan
        "#fdf6e3",  # bright white
    ],
    "transparency": 0.05,
})

register_theme("solarized-light", {
    "id": "solarized-light",
    "name": "Solarized Light",
    # Ethan Schoonover's Solarized, light base.
    "bg": "#fdf6e3",
    "fg": "#657b83",
    "cursor": "#586e75",
    "accent": "#268bd2",
    "palette": [
        "#073642",  # black
        "#dc322f",  # red
        "#859900",  # green
        "#b58900",  # yellow
        "#268bd2",  # blue
        "#d33682",  # magenta
        "#2aa198",  # cyan
        "#eee8d5",  # white
        "#002b36",  # bright black
        "#cb4b16",  # bright red
        "#586e75",  # bright green
        "#657b83",  # bright yellow
        "#839496",  # bright blue
        "#6c71c4",  # bright magenta
        "#93a1a1",  # bright cyan
        "#fdf6e3",  # bright white
    ],
    "transparency": 0.05,
})

register_theme("monochrome", {
    "id": "monochrome",
    "name": "Monochrome",
    # Pure black & white theme with gray ramps only.
    "bg": "#000000",
    "fg": "#e0e0e0",
    "cursor": "#ffffff",
    "accent": "#ffffff",
    "palette": [
        "#000000",  # black
        "#606060",  # red
        "#808080",  # green
        "#a0a0a0",  # yellow
        "#b0b0b0",  # blue
        "#c0c0c0",  # magenta
        "#d0d0d0",  # cyan
        "#ffffff",  # white
        "#404040",  # bright black
        "#707070",  # bright red
        "#909090",  # bright green
        "#b8b8b8",  # bright yellow
        "#c8c8c8",  # bright blue
        "#d8d8d8",  # bright magenta
        "#e8e8e8",  # bright cyan
        "#ffffff",  # bright white
    ],
    "transparency": 0.0,
})

register_theme("ocean", {
    "id": "ocean",
    "name": "Ocean",
    # Deep blue theme with cool aquatic tones.
    "bg": "#0b1d33",
    "fg": "#c5d8f0",
    "cursor": "#4fc3f7",
    "accent": "#4fc3f7",
    "palette": [
        "#0a2933",  # black
        "#ff6e6e",  # red
        "#5eeaa8",  # green
        "#ffd166",  # yellow
        "#3a7bd5",  # blue
        "#c792ea",  # magenta
        "#56d4dd",  # cyan
        "#d7e6fa",  # white
        "#51697e",  # bright black
        "#ff9492",  # bright red
        "#7dffbe",  # bright green
        "#ffe08a",  # bright yellow
        "#6fa8ff",  # bright blue
        "#e1b3ff",  # bright magenta
        "#8ae9f0",  # bright cyan
        "#ffffff",  # bright white
    ],
    "transparency": 0.15,
})