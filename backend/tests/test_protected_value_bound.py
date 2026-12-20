"""A protected value is scrubbed without costing a scan per line it cannot appear in.

The gateway protects every prompt message for the length of a model call, and the scrubber replaces a protected value
on every line written while it is held, in up to eight escaped forms. A prompt is far longer than a log line, so most
of that work can never match anything. These tests pin the two bounds that keep that cost off the short lines: a value
longer than the text is not escaped at all, and a long value is not kept in the module-level form cache.
"""

from __future__ import annotations

import json

from tracex.infrastructure.observability import logging as obslog

LONG = "PROMPT-START-" + "x" * 8192 + "-PROMPT-END"


def test_a_value_longer_than_the_text_is_never_escaped(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """A short line cannot contain a long value, so nothing should be built to look for it."""
    calls: list[int] = []
    real = obslog._build_forms

    def counting(value: str) -> tuple[str, ...]:
        calls.append(len(value))
        return real(value)

    monkeypatch.setattr(obslog, "_build_forms", counting)
    with obslog.protect(LONG):
        line = "a short line with no prompt in it"
        assert obslog.scrub(line) == line
    assert calls == [], "the long value was escaped against a line it cannot appear in"


def test_a_long_value_is_not_kept_in_the_form_cache() -> None:
    """The cache holds a value that stays protected across many lines; a prompt is protected for one call."""
    before = obslog._cached_forms.cache_info().currsize
    with obslog.protect(LONG):
        assert obslog.scrub(LONG) == "[REDACTED]"
    assert obslog._cached_forms.cache_info().currsize == before, "the prompt text stayed in a module-level cache"


def test_a_long_value_that_does_appear_is_still_redacted() -> None:
    line = f"before {LONG} after"
    with obslog.protect(LONG):
        out = obslog.scrub(line)
    assert LONG not in out
    assert out == "before [REDACTED] after"


def test_an_escaped_form_of_a_long_value_is_still_redacted() -> None:
    value = "PROMPT " + "line\n" * 1200 + "END-TOKEN"
    line = json.dumps({"payload": value})
    with obslog.protect(value):
        out = obslog.scrub(line)
    assert value not in out and "line\\n" not in out
    assert "[REDACTED]" in out


def test_a_short_value_is_still_redacted_and_released() -> None:
    key = "correct-horse-battery-staple"
    with obslog.protect(key):
        assert obslog.scrub(f"header {key} end") == "header [REDACTED] end"
    assert key in obslog.scrub(key), "nothing stays protected after the block"
