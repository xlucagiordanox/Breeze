"""Breeze - a novel Linux terminal with tabs, themes, i18n and transparency.

GUI toolkit: GTK4 + VTE 3.91 (system libraries, no pip installs).
"""

import os
import shutil


def icon_path(size: int | None = None) -> str:
    """Absolute path to the bundled app icon PNG ("" when missing).

    Looks for breeze/data/icons/breeze-<size>.png next to this module;
    falls back to the largest available size. Returns "" when no icon is
    bundled so callers can degrade gracefully.
    """
    icons_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "data", "icons")
    if size is not None:
        candidate = os.path.join(icons_dir, f"breeze-{size}.png")
        if os.path.exists(candidate):
            return candidate
    # Largest-first fallback chain.
    for s in (512, 256, 128, 64, 48, 32, 24, 16):
        candidate = os.path.join(icons_dir, f"breeze-{s}.png")
        if os.path.exists(candidate):
            return candidate
    return ""


def install_icon(name: str = "breeze") -> None:
    """Make the bundled icon resolvable by GTK's icon theme.

    GTK resolves icon names through the system icon theme only, so running
    from the source tree (no .deb installed) would show no window icon.
    This installs the bundled PNGs into the user icon theme
    (~/.local/share/icons/hicolor/<size>x<size>/apps/<name>.png), which
    every GTK4 app on the desktop then picks up automatically. Best effort:
    any failure is silently ignored.
    """
    try:
        icons_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                 "data", "icons")
        base = os.path.expanduser("~/.local/share/icons/hicolor")
        for size in (16, 24, 32, 48, 64, 128, 256, 512):
            src = os.path.join(icons_dir, f"{name}-{size}.png")
            if not os.path.exists(src):
                continue
            dst_dir = os.path.join(base, f"{size}x{size}", "apps")
            os.makedirs(dst_dir, exist_ok=True)
            dst = os.path.join(dst_dir, f"{name}.png")
            if not os.path.exists(dst) or \
                    os.path.getmtime(src) > os.path.getmtime(dst):
                shutil.copyfile(src, dst)
    except Exception:
        pass