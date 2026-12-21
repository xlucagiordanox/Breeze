"""Contract tests for breeze.themes.

Contract (see breeze/themes/__init__.py):
    list_themes() -> list[str]     sorted theme ids, always includes dark+light
    get_theme(theme_id) -> dict     keys: id, name, bg, fg, cursor, accent,
                                    palette (16 hex colors), transparency (float)

Tests are written against the contract only, not implementation details.
Runnable both under pytest and plain: python3 tests/test_themes.py
"""

import os
import re
import sys

# Make the project root importable when running as a plain script.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import re as _re  # noqa: E402

HEX_RE = _re.compile(r"^#[0-9a-fA-F]{6}$")

REQUIRED_STR_KEYS = ("id", "name", "bg", "fg", "cursor", "accent")


def _is_hex(color):
    """True if color is a '#rrggbb' hex string."""
    return isinstance(color, str) and bool(HEX_RE.match(color))


def test_list_themes_is_list_of_str():
    from breeze.themes import list_themes

    themes = list_themes()
    assert isinstance(themes, list), "list_themes() must return a list"
    for tid in themes:
        assert isinstance(tid, str), "theme ids must be strings"


def test_list_themes_sorted():
    from breeze.themes import list_themes

    themes = list_themes()
    assert themes == sorted(themes), "list_themes() must return sorted ids"


def test_list_themes_ids_lowercase_ascii_hyphen():
    from breeze.themes import list_themes

    pattern = _re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
    for tid in list_themes():
        assert pattern.match(tid), f"theme id {tid!r} must be lowercase ascii, hyphen-separated"


def test_list_themes_contains_dark_and_light():
    from breeze.themes import list_themes

    themes = list_themes()
    assert "dark" in themes, "list_themes() must contain 'dark'"
    assert "light" in themes, "list_themes() must contain 'light'"


def test_get_theme_required_keys():
    from breeze.themes import get_theme, list_themes

    for tid in list_themes():
        theme = get_theme(tid)
        assert isinstance(theme, dict), f"get_theme({tid!r}) must return a dict"
        for key in REQUIRED_STR_KEYS:
            assert key in theme, f"theme {tid!r} missing key {key!r}"
            assert isinstance(theme[key], str), f"theme {tid!r}[{key!r}] must be a str"
        assert "palette" in theme, f"theme {tid!r} missing 'palette'"
        assert "transparency" in theme, f"theme {tid!r} missing 'transparency'"


def test_get_theme_id_matches_request():
    from breeze.themes import get_theme, list_themes

    for tid in list_themes():
        theme = get_theme(tid)
        assert theme["id"] == tid, "theme dict 'id' must match the requested theme id"


def test_get_theme_colors_are_valid_hex():
    from breeze.themes import get_theme, list_themes

    for tid in list_themes():
        theme = get_theme(tid)
        # bg, fg, cursor, accent must all be valid "#rrggbb" hex colors.
        for key in ("bg", "fg", "cursor", "accent"):
            assert _is_hex(theme[key]), \
                f"theme {tid!r}[{key!r}] = {theme[key]!r} is not a valid #rrggbb hex color"


def test_get_theme_palette_has_16_valid_hex_colors():
    from breeze.themes import get_theme, list_themes

    for tid in list_themes():
        theme = get_theme(tid)
        palette = theme["palette"]
        assert isinstance(palette, list), f"theme {tid!r} palette must be a list"
        assert len(palette) == 16, \
            f"theme {tid!r} palette must have 16 colors, got {len(palette)}"
        for i, color in enumerate(palette):
            assert _is_hex(color), \
                f"theme {tid!r} palette[{i}] = {color!r} is not a valid #rrggbb hex color"


def test_get_theme_transparency_is_float_in_range():
    from breeze.themes import get_theme, list_themes

    for tid in list_themes():
        theme = get_theme(tid)
        transparency = theme["transparency"]
        assert isinstance(transparency, (int, float)) and not isinstance(transparency, bool), \
            f"theme {tid!r} transparency must be a float"
        assert 0.0 <= float(transparency) <= 1.0, \
            f"theme {tid!r} transparency must be within [0.0, 1.0]"


def test_get_theme_dark_and_light_are_distinct():
    from breeze.themes import get_theme

    dark = get_theme("dark")
    light = get_theme("light")
    # Sanity: the two shipped themes should not be identical dicts.
    assert dark != light, "'dark' and 'light' themes must differ"


def test_register_theme_roundtrip():
    """register_theme(theme_id, data) is documented as test-only helper."""
    from breeze.themes import get_theme, list_themes, register_theme

    data = {
        "id": "pytest-theme",
        "name": "Pytest Theme",
        "bg": "#000000",
        "fg": "#ffffff",
        "cursor": "#ff0000",
        "accent": "#00ff00",
        "palette": ["#000000"] * 16,
        "transparency": 0.5,
    }
    register_theme("pytest-theme", data)
    themes = list_themes()
    assert "pytest-theme" in themes, "registered theme must appear in list_themes()"
    got = get_theme("pytest-theme")
    assert got["id"] == "pytest-theme"
    for key in ("name", "bg", "fg", "cursor", "accent"):
        assert got[key] == data[key], f"registered theme field {key!r} not preserved"
    assert list(got["palette"]) == data["palette"], "registered palette not preserved"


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