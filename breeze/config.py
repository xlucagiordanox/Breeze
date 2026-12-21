"""Configuration persistence for Breeze.

Public API:
    DEFAULT_CONFIG   -- dict with all known keys and their default values
    load_config()    -- read ~/.config/breeze/config.json (tolerant of corruption)
    save_config(cfg) -- atomic write (tmp + os.replace), dir creation, chmod 600
    validate(cfg)     -- normalize an arbitrary dict into a valid config

Only stdlib is used (json, os, pathlib, stat). No GTK or breeze imports.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List

# Location of the config file: ~/.config/breeze/config.json
CONFIG_DIR = Path.home() / ".config" / "breeze"
CONFIG_PATH = CONFIG_DIR / "config.json"

# Canonical defaults. validate() merges user values on top of these.
DEFAULT_CONFIG: Dict[str, Any] = {
    "theme": "dark",
    "language": "en",
    "font": "Monospace 11",
    "opacity": 1.0,
    "term_opacity": 1.0,
    "volume": 1.0,
    "scrollback_lines": 10000,
    "shell": "",
    "window_size": [900, 600],
    # Which system stats are shown in the stats bar (View menu).
    # All enabled by default; each toggle persists here.
    "stats": {
        "cpu": True,
        "gpu": True,
        "gpu_temp": True,
        "ram": True,
        "net": True,
    },
}


def validate(cfg: Any) -> Dict[str, Any]:
    """Normalize an arbitrary dict into a valid Breeze config.

    - Unknown keys are dropped.
    - Wrong types fall back to the default (or are coerced where safe).
    - 'opacity' is clamped to [0.0, 1.0].
    - 'scrollback_lines' must be a positive integer.
    - 'window_size' is coerced to a [w, h] list of positive ints.
    - 'shell' is coerced to a string ('' means "use $SHELL or /bin/bash").
    """
    if not isinstance(cfg, dict):
        cfg = {}

    out: Dict[str, Any] = dict(DEFAULT_CONFIG)  # start from defaults

    # --- theme: non-empty string ---
    theme = cfg.get("theme")
    if isinstance(theme, str) and theme.strip():
        out["theme"] = theme

    # --- language: non-empty string ---
    language = cfg.get("language")
    if isinstance(language, str) and language.strip():
        out["language"] = language

    # --- font: non-empty string ---
    font = cfg.get("font")
    if isinstance(font, str) and font.strip():
        out["font"] = font

    # --- opacity: float clamped to [0.0, 1.0] ---
    opacity = cfg.get("opacity")
    if isinstance(opacity, bool) or not isinstance(opacity, (int, float)):
        pass  # keep default
    else:
        out["opacity"] = max(0.0, min(1.0, float(opacity)))

    # --- volume: float clamped to [0.0, 1.0] ---
    volume = cfg.get("volume")
    if isinstance(volume, bool) or not isinstance(volume, (int, float)):
        pass  # keep default
    else:
        out["volume"] = max(0.0, min(1.0, float(volume)))

    # --- term_opacity: float clamped to [0.0, 1.0] ---
    term_opacity = cfg.get("term_opacity")
    if isinstance(term_opacity, bool) or not isinstance(term_opacity, (int, float)):
        pass  # keep default
    else:
        out["term_opacity"] = max(0.0, min(1.0, float(term_opacity)))

    # --- scrollback_lines: positive int ---
    lines = cfg.get("scrollback_lines")
    if isinstance(lines, bool) or not isinstance(lines, int):
        pass
    elif lines > 0:
        out["scrollback_lines"] = lines

    # --- shell: string ('' = use $SHELL or /bin/bash) ---
    shell = cfg.get("shell")
    if isinstance(shell, str):
        out["shell"] = shell

    # --- window_size: [int w, int h] with positive dimensions ---
    size = cfg.get("window_size")
    if isinstance(size, (list, tuple)) and len(size) == 2:
        try:
            w, h = int(size[0]), int(size[1])
            if w > 0 and h > 0:
                out["window_size"] = [w, h]
        except (TypeError, ValueError):
            pass

    # --- stats: per-key booleans (View-menu checkboxes) ---
    stats = cfg.get("stats")
    if isinstance(stats, dict):
        merged = dict(DEFAULT_CONFIG["stats"])  # start from all-True
        for k in merged:
            v = stats.get(k)
            if isinstance(v, bool):
                merged[k] = v
        out["stats"] = merged

    return out


def load_config() -> Dict[str, Any]:
    """Read the config file; fall back to defaults on missing/corrupt file.

    Unknown keys are ignored and values are type-checked via validate().
    """
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        # Missing file, unreadable, or corrupt JSON: use validated defaults.
        data = {}
    return validate(data)


def save_config(cfg: Dict[str, Any]) -> None:
    """Atomically persist the config: write to a temp file then rename.

    Creates ~/.config/breeze if needed and sets mode 600 on the final file.
    The stored config is passed through validate() first, so only known,
    well-typed keys are written.
    """
    data = validate(cfg)
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    tmp_path = CONFIG_PATH.with_name(CONFIG_PATH.name + ".tmp")
    try:
        with open(tmp_path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, CONFIG_PATH)
    except BaseException:
        # Clean up the temp file on any failure; re-raise.
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise