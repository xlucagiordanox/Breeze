"""Breeze i18n (internationalization) module.

CONTRACT (do not change signatures, children fill implementation):

    from breeze.locales import available_languages, t, set_language

    available_languages() -> list[str]
        Returns sorted list of language codes shipped with Breeze.
        Always includes "en" (default) and "it".

    set_language(code: str) -> None
        Sets the active language. Unknown code falls back to "en".

    current_language() -> str

    t(key: str, **kwargs) -> str
        Translates key for the active language, formatting with kwargs.
        Missing keys fall back to the English string, then to the key itself.

Locale files live in breeze/locales/<code>.json (flat dict of key -> string).
Default UI language is English (menu labels).
"""

import json
import os

_LOCALES_DIR = os.path.dirname(os.path.abspath(__file__))
_DEFAULT_LANGUAGE = "en"

# Cache of loaded translation tables: language code -> flat dict of strings.
_translations: dict[str, dict[str, str]] = {}
_active_language: str = _DEFAULT_LANGUAGE


def _load_language(code: str) -> dict[str, str]:
    """Load (and cache) the flat translation table for a language code.

    Returns an empty dict when the locale file is missing or malformed so
    that callers can fall back gracefully.
    """
    if code not in _translations:
        path = os.path.join(_LOCALES_DIR, f"{code}.json")
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            _translations[code] = data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            _translations[code] = {}
    return _translations[code]


def available_languages() -> list[str]:
    """Return the sorted list of language codes shipped with Breeze."""
    codes = {f[: -len(".json")] for f in os.listdir(_LOCALES_DIR) if f.endswith(".json")}
    codes.add(_DEFAULT_LANGUAGE)  # English is always available, even without a file.
    return sorted(codes)


def set_language(code: str) -> None:
    """Set the active language; unknown codes fall back to English."""
    if code in available_languages():
        global _active_language
        _active_language = code
    else:
        _active_language = _DEFAULT_LANGUAGE


def current_language() -> str:
    """Return the currently active language code."""
    return _active_language


def t(key: str, **kwargs) -> str:
    """Translate key for the active language and format it with kwargs.

    Lookup order: active language table, English table, then the raw key.
    Values may contain placeholders formatted via str.format(**kwargs),
    e.g. t("window_title_tab_template", n=3).
    """
    value = _load_language(_active_language).get(key)
    if value is None:
        value = _load_language(_DEFAULT_LANGUAGE).get(key)
    if value is None:
        value = key
    if kwargs:
        try:
            return value.format(**kwargs)
        except (KeyError, IndexError, ValueError):
            return value
    return value
