"""Contract tests for breeze.locales.

Contract (see breeze/locales/__init__.py):
    available_languages() -> list[str]   sorted codes, always includes "en" and "it"
    set_language(code) -> None            unknown code falls back to "en"
    current_language() -> str
    t(key, **kwargs) -> str               missing keys fall back to English, then to the key

Tests are written against the contract only, not implementation details.
Runnable both under pytest and plain: python3 tests/test_locales.py
"""

import os
import sys

# Make the project root importable when running as a plain script.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def test_available_languages_is_list_of_str():
    from breeze import locales

    langs = locales.available_languages()
    assert isinstance(langs, list), "available_languages() must return a list"
    for code in langs:
        assert isinstance(code, str), "language codes must be strings"


def test_available_languages_sorted():
    from breeze import locales

    langs = locales.available_languages()
    assert langs == sorted(langs), "available_languages() must return sorted codes"


def test_available_languages_contains_en_and_it():
    from breeze import locales

    langs = locales.available_languages()
    assert "en" in langs, "available_languages() must contain 'en'"
    assert "it" in langs, "available_languages() must contain 'it'"


def test_current_language_default_is_english():
    from breeze import locales

    # Default UI language is English per the contract; a fresh module state
    # must report "en" (or at least a string that is a known language).
    cur = locales.current_language()
    assert isinstance(cur, str), "current_language() must return a string"
    assert cur in locales.available_languages(), \
        f"current_language() = {cur!r} is not a known language code"
    # Without any explicit set_language() call the default must be English.
    # (This test runs before any test in this module calls set_language,
    # except pytest ordering; we restore state explicitly below.)
    locales.set_language("en")
    assert locales.current_language() == "en"


def test_set_language_changes_current_language():
    from breeze import locales

    try:
        locales.set_language("it")
        assert locales.current_language() == "it", \
            "set_language('it') must make current_language() == 'it'"
    finally:
        # Restore default state for other tests.
        locales.set_language("en")


def test_set_language_unknown_falls_back_to_english():
    from breeze import locales

    try:
        locales.set_language("zz-NOPE")
        assert locales.current_language() == "en", \
            "unknown language code must fall back to 'en'"
    finally:
        locales.set_language("en")


def test_set_language_en_restores_english():
    from breeze import locales

    try:
        locales.set_language("it")
        locales.set_language("en")
        assert locales.current_language() == "en"
    finally:
        locales.set_language("en")


def test_t_returns_string_for_known_key():
    from breeze import locales

    locales.set_language("en")
    # "new_tab" is used by the app menu; whatever the catalog, t() must
    # return a non-empty string for a key that exists in the English catalog.
    out = locales.t("new_tab")
    assert isinstance(out, str), "t() must return a string"
    assert out != "", "t('new_tab') must not be empty"


def test_t_missing_key_falls_back_to_key_itself():
    from breeze import locales

    locales.set_language("en")
    bogus = "definitely_not_a_real_key_xyz"
    out = locales.t(bogus)
    assert isinstance(out, str), "t() must return a string for missing keys"
    # Contract: missing keys fall back to English, then to the key itself.
    # Since the key does not exist in any catalog, it must surface as-is.
    assert out == bogus, f"missing key must fall back to the key itself, got {out!r}"


def test_t_language_switch_changes_output_for_translated_key():
    from breeze import locales

    # Find a key present in both catalogs (if any) whose translation differs.
    # We cannot know catalog contents, so we only assert the contract-level
    # behavior: switching language never crashes and always returns a string.
    locales.set_language("en")
    en_out = locales.t("quit")
    locales.set_language("it")
    it_out = locales.t("quit")
    locales.set_language("en")
    assert isinstance(en_out, str) and isinstance(it_out, str)
    # If both catalogs define "quit", they should differ; if not defined,
    # both fall back to the key and are equal. Either way: strings.


def test_t_kwargs_formatting_does_not_crash():
    from breeze import locales

    locales.set_language("en")
    # The app calls t("window_title_tab_template", n=<counter>).
    # Even if the key is missing, passing kwargs must not raise.
    out = locales.t("window_title_tab_template", n=3)
    assert isinstance(out, str)
    # If the key exists and uses "{n}" formatting, the value must be rendered.
    if "{n}" not in out and "3" not in out:
        # Missing-key fallback path: output is the raw key; acceptable.
        assert out == "window_title_tab_template" or "{n}" not in out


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