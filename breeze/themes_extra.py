"""Breeze extra themes - 100 programmatically generated color combinations.

This module derives 100 distinct themes ("combo-001" ... "combo-100") from a
curated set of well-known base palettes (solarized, dracula, nord, gruvbox,
one-dark, monokai, ayu, tokyo-night, tomorrow-night, ...) applying small,
deterministic hue/lightness rotations to every color of each base.

Each generated theme satisfies the breeze.themes contract:
    id, name, bg, fg, cursor, accent, palette (16 hex strings),
    transparency (float in [0.0, 1.0]).

Themes are registered into breeze.themes via register_theme() on import.
No existing theme definitions are modified.
"""

from __future__ import annotations

import colorsys

from breeze.themes import register_theme


# ---------------------------------------------------------------------------
# Color helpers
# ---------------------------------------------------------------------------

def _hex_to_rgb(color: str) -> tuple[float, float, float]:
    """Convert '#rrggbb' to (r, g, b) floats in [0.0, 1.0]."""
    c = color.lstrip("#")
    return tuple(int(c[i:i + 2], 16) / 255.0 for i in (0, 2, 4))  # type: ignore[return-value]


def _rgb_to_hex(rgb: tuple[float, float, float]) -> str:
    """Convert (r, g, b) floats in [0.0, 1.0] to '#rrggbb' (lowercase)."""
    def clamp(v: float) -> int:
        return max(0, min(255, int(round(v * 255))))
    r, g, b = (clamp(v) for v in rgb)
    return f"#{r:02x}{g:02x}{b:02x}"


def _shift(color: str, hue_deg: float, sat_mul: float, val_mul: float) -> str:
    """Rotate hue (degrees) and scale saturation/value of a '#rrggbb' color."""
    r, g, b = _hex_to_rgb(color)
    h, s, v = colorsys.rgb_to_hsv(r, g, b)
    h = (h + hue_deg / 360.0) % 1.0
    s = max(0.0, min(1.0, s * sat_mul))
    v = max(0.0, min(1.0, v * val_mul))
    return _rgb_to_hex(colorsys.hsv_to_rgb(h, s, v))


# ---------------------------------------------------------------------------
# Curated base palettes (ANSI order: black, red, green, yellow, blue,
# magenta, cyan, white, then the bright variants).
# ---------------------------------------------------------------------------

_BASE_PALETTES = [
    {
        "label": "Solarized Dark",
        "bg": "#002b36", "fg": "#839496", "cursor": "#93a1a1",
        "accent": "#268bd2", "transparency": 0.05,
        "palette": [
            "#073642", "#dc322f", "#859900", "#b58900",
            "#268bd2", "#d33682", "#2aa198", "#eee8d5",
            "#002b36", "#cb4b16", "#586e75", "#657b83",
            "#839496", "#6c71c4", "#93a1a1", "#fdf6e3",
        ],
    },
    {
        "label": "Dracula",
        "bg": "#282a36", "fg": "#f8f8f2", "cursor": "#f8f8f2",
        "accent": "#bd93f9", "transparency": 0.10,
        "palette": [
            "#21222c", "#ff5555", "#50fa7b", "#f1fa8c",
            "#bd93c9", "#ff79c6", "#8be9fd", "#f8f8f2",
            "#6272a4", "#ff6e6e", "#69ff94", "#ffffa5",
            "#d6acff", "#ff92df", "#a4ffff", "#ffffff",
        ],
    },
    {
        "label": "Nord",
        "bg": "#2e3440", "fg": "#d8dee9", "cursor": "#d8dee9",
        "accent": "#88c0d0", "transparency": 0.08,
        "palette": [
            "#3b4252", "#bf616a", "#a3be8c", "#ebcb8b",
            "#81a1c1", "#b48ead", "#8fbcbb", "#e5e9f0",
            "#4c566a", "#bf616a", "#a3be8c", "#ebcb8b",
            "#81a1c1", "#b48ead", "#8fbcbb", "#eceff4",
        ],
    },
    {
        "label": "Gruvbox Dark",
        "bg": "#282828", "fg": "#ebdbb2", "cursor": "#ebdbb2",
        "accent": "#83a598", "transparency": 0.05,
        "palette": [
            "#282828", "#cc241d", "#98971a", "#d79921",
            "#458588", "#b16286", "#689d6a", "#a89984",
            "#928374", "#fb4934", "#b8bb26", "#fabd2f",
            "#83a598", "#d3869b", "#8ec07c", "#ebdbb2",
        ],
    },
    {
        "label": "One Dark",
        "bg": "#282c34", "fg": "#abb2bf", "cursor": "#528bff",
        "accent": "#61afef", "transparency": 0.06,
        "palette": [
            "#121417", "#e06c75", "#98c379", "#e5c07b",
            "#61afef", "#c678dd", "#56b6c2", "#abb2bf",
            "#5c6370", "#e06c75", "#98c379", "#e5c07b",
            "#61afef", "#c678dd", "#56b6c2", "#ffffff",
        ],
    },
    {
        "label": "Monokai",
        "bg": "#272822", "fg": "#f8f8f2", "cursor": "#f8f8f2",
        "accent": "#66d9ef", "transparency": 0.10,
        "palette": [
            "#272822", "#f92672", "#a6e22e", "#f4bf75",
            "#66d9ef", "#ae81ff", "#a1efe4", "#f8f8f2",
            "#75715e", "#fd971f", "#bf74c2", "#cbe1e5",
            "#a6e22e", "#ae81ff", "#a1efe4", "#f9f8f5",
        ],
    },
    {
        "label": "Ayu Dark",
        "bg": "#0a0e14", "fg": "#b3b1ad", "cursor": "#f29718",
        "accent": "#59c2ff", "transparency": 0.12,
        "palette": [
            "#1f2430", "#f07178", "#aad94c", "#ffb454",
            "#59c2ff", "#d2a6ff", "#95e6cb", "#f3f4f5",
            "#33415e", "#ff3333", "#86b300", "#e6c07b",
            "#73d0ff", "#b8a1ff", "#75dcc0", "#ffffff",
        ],
    },
    {
        "label": "Tokyo Night",
        "bg": "#1a1b26", "fg": "#c0caf5", "cursor": "#c0caf5",
        "accent": "#7aa2f7", "transparency": 0.08,
        "palette": [
            "#15161e", "#f7768e", "#9ece6a", "#e0af68",
            "#7aa2f7", "#bb9af7", "#7dcfff", "#a9b1d6",
            "#414868", "#f7768e", "#9ece6a", "#e0af68",
            "#7aa2f7", "#bb9af7", "#7dcfff", "#c0caf5",
        ],
    },
    {
        "label": "Tomorrow Night",
        "bg": "#1d1f21", "fg": "#c5c8c6", "cursor": "#c5c8c6",
        "accent": "#81a2be", "transparency": 0.05,
        "palette": [
            "#1d1f21", "#cc6666", "#b5bd68", "#e6c547",
            "#81a2be", "#b294bb", "#70c0b1", "#c5c8c6",
            "#969896", "#cc6666", "#b5bd68", "#e6c547",
            "#81a2be", "#b294bb", "#70c0b1", "#ffffff",
        ],
    },
    {
        "label": "Material Dark",
        "bg": "#212121", "fg": "#eeffff", "cursor": "#ffcb6b",
        "accent": "#82aaff", "transparency": 0.07,
        "palette": [
            "#212121", "#f07178", "#c3e88d", "#ffcb6b",
            "#82aaff", "#c792ea", "#89ddff", "#eeffff",
            "#4a4a4a", "#f07178", "#c3e88d", "#ffcb6b",
            "#82aaff", "#c792ea", "#89ddff", "#ffffff",
        ],
    },
]


# ---------------------------------------------------------------------------
# Generation
# ---------------------------------------------------------------------------

_VARIATIONS_PER_BASE = 10  # 10 bases x 10 variations = 100 themes


def _build_theme(base: dict, label: str, hue_shift: float,
                 sat_mul: float, val_mul: float) -> dict:
    """Build one theme dict by rotating a base palette's colors."""
    palette = [_shift(c, hue_shift, sat_mul, val_mul) for c in base["palette"]]
    return {
        "id": "",  # forced by register_theme
        "name": f"{label} Shifted {hue_shift:+.0f}°",
        "bg": _shift(base["bg"], hue_shift, sat_mul, val_mul),
        "fg": _shift(base["fg"], hue_shift * 0.25, 1.0, val_mul),
        "cursor": _shift(base["cursor"], hue_shift, sat_mul, min(1.0, val_mul * 1.05)),
        "accent": _shift(base["accent"], hue_shift, sat_mul, val_mul),
        "palette": palette,
        "transparency": float(base["transparency"]),
    }


def generate_themes() -> list[dict]:
    """Generate the 100 'combo-NNN' themes deterministically."""
    themes = []
    for n in range(1, 101):
        base = _BASE_PALETTES[(n - 1) % len(_BASE_PALETTES)]
        var = (n - 1) // len(_BASE_PALETTES)  # 0..9 within each base
        # Deterministic per-variation tweak: hue rotation, saturation and
        # value scaling produce 100 distinct combos.
        hue_shift = var * 9.0
        sat_mul = 0.9 + 0.03 * var
        val_mul = 0.92 + 0.02 * var
        theme = _build_theme(base, base["label"], hue_shift, sat_mul, val_mul)
        theme["id"] = f"combo-{n:03d}"
        theme["name"] = f"Combo {n:03d} ({base['label']})"
        themes.append(theme)
    return themes


def register_all() -> None:
    """Register all 100 generated themes into breeze.themes."""
    for theme in generate_themes():
        register_theme(theme["id"], theme)


# Auto-register on import so simply importing the package/app picks them up.
register_all()