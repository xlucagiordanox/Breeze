"""Contract tests for breeze.config.

Contract (per task statement): breeze.config exposes
    DEFAULT_CONFIG        dict of default settings
    load_config() -> dict
    save_config(cfg) -> None
    validate(cfg)         normalizes wrong types in a config dict

The app relies on these keys existing in the loaded config (breeze/app.py):
    theme, font, opacity, language, window_size, scrollback_lines, shell
Tests are written against the contract only, not implementation details.
Runnable both under pytest and plain: python3 tests/test_config.py
"""

import os
import sys

# Make the project root importable when running as a plain script.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Keys the application actually reads from the config.
APP_KEYS = ("theme", "font", "opacity", "language", "window_size",
            "scrollback_lines", "shell")


def test_default_config_is_dict_with_app_keys():
    from breeze import config as cfg_mod

    defaults = cfg_mod.DEFAULT_CONFIG
    assert isinstance(defaults, dict), "DEFAULT_CONFIG must be a dict"
    for key in APP_KEYS:
        assert key in defaults, f"DEFAULT_CONFIG missing key {key!r}"


def test_default_config_value_types():
    from breeze import config as cfg_mod

    d = cfg_mod.DEFAULT_CONFIG
    assert isinstance(d["opacity"], (int, float)) and not isinstance(d["opacity"], bool), \
        "DEFAULT_CONFIG['opacity'] must be numeric"
    assert isinstance(d["language"], str) and d["language"] == "en", \
        "DEFAULT_CONFIG['language'] must default to 'en'"
    assert isinstance(d["theme"], str) and d["theme"], \
        "DEFAULT_CONFIG['theme'] must be a non-empty string"
    assert isinstance(d["font"], str) and d["font"], \
        "DEFAULT_CONFIG['font'] must be a non-empty string"
    assert isinstance(d["scrollback_lines"], int) and d["scrollback_lines"] > 0, \
        "DEFAULT_CONFIG['scrollback_lines'] must be a positive int"
    # window_size: sequence of two numbers (app does w, h = cfg["window_size"])
    ws = d["window_size"]
    assert isinstance(ws, (list, tuple)) and len(ws) == 2, \
        "DEFAULT_CONFIG['window_size'] must be a 2-element sequence"
    for v in ws:
        assert isinstance(v, (int, float)) and not isinstance(v, bool), \
            "DEFAULT_CONFIG['window_size'] entries must be numeric"


def test_load_config_returns_dict():
    from breeze import config as cfg_mod

    cfg = cfg_mod.load_config()
    assert isinstance(cfg, dict), "load_config() must return a dict"
    for key in APP_KEYS:
        assert key in cfg, f"load_config() result missing key {key!r}"


def test_load_config_twice_is_stable():
    from breeze import config as cfg_mod

    a = cfg_mod.load_config()
    b = cfg_mod.load_config()
    assert a == b, "load_config() must be deterministic/stable"


def test_save_load_roundtrip():
    """save_config(cfg) followed by load_config() must preserve values."""
    from breeze import config as cfg_mod

    original = cfg_mod.load_config()
    try:
        modified = dict(original)
        modified["scrollback_lines"] = 4321
        modified["opacity"] = 0.25
        modified["language"] = "it"
        modified["theme"] = "light"
        cfg_mod.save_config(modified)
        reloaded = cfg_mod.load_config()
        assert reloaded["scrollback_lines"] == 4321, \
            "roundtrip must preserve scrollback_lines"
        assert float(reloaded["opacity"]) == 0.25, \
            "roundtrip must preserve opacity"
        assert reloaded["language"] == "it", "roundtrip must preserve language"
        assert reloaded["theme"] == "light", "roundtrip must preserve theme"
    finally:
        # Restore the user's real config state.
        cfg_mod.save_config(original)
        restored = cfg_mod.load_config()
        assert restored["scrollback_lines"] == original["scrollback_lines"]


def test_validate_accepts_valid_config():
    from breeze import config as cfg_mod

    cfg = cfg_mod.load_config()
    # validate must not blow up on an already-valid config and must return
    # (or mutate into) a dict with the same effective values.
    result = cfg_mod.validate(dict(cfg))
    if result is not None:
        assert isinstance(result, dict), "validate() must return a dict"
        for key in ("opacity", "scrollback_lines", "language"):
            if key in cfg:
                assert result.get(key) == cfg[key] or str(result.get(key)) == str(cfg[key]), \
                    f"validate() must preserve valid value of {key!r}"


def test_validate_normalizes_wrong_types():
    """validate() must coerce obviously-wrong types (contract: normalizza tipi errati)."""
    from breeze import config as cfg_mod

    bad = {
        "theme": "dark",
        "font": "Monospace 11",
        "opacity": "0.8",          # string instead of float
        "language": "en",
        "window_size": "800x600",  # wrong shape entirely
        "scrollback_lines": "10000",  # string instead of int
        "shell": "/bin/bash",
    }
    result = cfg_mod.validate(dict(bad))
    cfg = result if isinstance(result, dict) else bad

    # After validation, opacity must be a float in [0, 1].
    assert isinstance(cfg["opacity"], (int, float)) and not isinstance(cfg["opacity"], bool), \
        "validate() must normalize opacity to a number"
    assert 0.0 <= float(cfg["opacity"]) <= 1.0, \
        "validate() must keep opacity within [0, 1]"
    # scrollback_lines must end up as a positive int.
    assert isinstance(cfg["scrollback_lines"], int) and not isinstance(cfg["scrollback_lines"], bool), \
        "validate() must normalize scrollback_lines to an int"
    assert cfg["scrollback_lines"] > 0, \
        "validate() must keep scrollback_lines positive"
    # language must remain a usable string.
    assert isinstance(cfg["language"], str) and cfg["language"], \
        "validate() must keep language a non-empty string"


def test_validate_clamps_opacity_range():
    from breeze import config as cfg_mod

    cfg = {
        "theme": "dark",
        "font": "Monospace 11",
        "opacity": 5.0,            # out of range high
        "language": "en",
        "window_size": [800, 600],
        "scrollback_lines": 1000,
        "shell": "/bin/bash",
    }
    result = cfg_mod.validate(dict(cfg))
    out = result if isinstance(result, dict) else cfg
    assert 0.0 <= float(out["opacity"]) <= 1.0, \
        "validate() must clamp/normalize out-of-range opacity into [0, 1]"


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