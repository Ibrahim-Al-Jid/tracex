"""A protected value is scrubbed by comparing its real forms, and nothing derived from it outlives the block.

The gateway protects every prompt message for the length of a model call, and the scrubber replaces a protected value
on every line written while it is held, in up to eight escaped forms. These tests pin the three properties that make
that affordable and safe: the forms are derived once per block rather than per line, a value and every form of it are
still replaced at any length with the text around them kept, and everything derived from a value is released when the
block ends, on the normal path and on the exceptional one, so nothing of it is left in module state.
"""

from __future__ import annotations

import json
import threading

import pytest

from tracex.infrastructure.observability import logging as obslog

LONG = "PROMPT-START-" + "x" * 8192 + "-PROMPT-END"
TRICKY = 'PROMPT "quoted" \\ back\\slash\nnew line\ttab \u00e9 \u2713 ' + "x" * 9_000
MARK = "PROMPT-START-"


def _state_holding(marker: str) -> list[str]:
    """The names of module attributes whose value, or the strings inside it, still carry the marker."""
    found: list[str] = []
    for name, value in vars(obslog).items():
        if isinstance(value, str):
            if marker in value:
                found.append(name)
        elif isinstance(value, (list, tuple, set, frozenset)):
            if any(isinstance(item, str) and marker in item for item in value):
                found.append(name)
        elif isinstance(value, dict):
            for key, item in value.items():
                if isinstance(key, str) and marker in key:
                    found.append(name)
                    break
                if isinstance(item, str) and marker in item:
                    found.append(name)
                    break
                if isinstance(item, tuple) and any(isinstance(part, str) and marker in part for part in item):
                    found.append(name)
                    break
    return found


# ---- the forms are derived once per block, and only for the block ---------------------------------------------

def test_the_forms_of_a_value_are_derived_once_and_not_per_line(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """A line shorter than the value must cost a comparison, not a rebuild of the value's forms."""
    calls: list[int] = []
    real = obslog._build_forms

    def counting(value: str) -> tuple[str, ...]:
        calls.append(len(value))
        return real(value)

    monkeypatch.setattr(obslog, "_build_forms", counting)
    with obslog.protect(LONG):
        derived = len(calls)
        assert derived == 1, "the block derived the forms more than once"
        for _ in range(200):
            line = "a short line with no prompt in it"
            assert obslog.scrub(line) == line
    assert len(calls) == derived, "a line shorter than the value rebuilt the forms"


def test_nothing_derived_from_a_value_survives_the_block() -> None:
    """The registry is empty, the block object holds nothing, and no module attribute carries the text."""
    block = obslog.protect(TRICKY)
    with block:
        assert obslog.scrub(f"before {TRICKY} after") == "before [REDACTED] after"
        assert obslog._protected, "the value is not registered while the block is open"
    assert obslog._protected == {}, "a value stayed registered after the block"
    assert block._held == [], "the block object kept what it derived"
    assert _state_holding(MARK) == [], "a form of the value survived in module state"


def test_nothing_derived_from_a_value_survives_a_block_that_raises() -> None:
    block = obslog.protect(TRICKY)
    with pytest.raises(RuntimeError), block:
        raise RuntimeError("boom")
    assert obslog._protected == {}, "a value stayed registered after a block that raised"
    assert block._held == [], "the block object kept what it derived after it raised"
    assert _state_holding(MARK) == [], "a form of the value survived a block that raised"


def test_an_object_that_is_never_entered_derives_nothing(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Holding a protect(...) result without entering it must derive no form and retain nothing derived."""
    calls: list[int] = []
    real = obslog._build_forms

    def counting(value: str) -> tuple[str, ...]:
        calls.append(len(value))
        return real(value)

    monkeypatch.setattr(obslog, "_build_forms", counting)
    block = obslog.protect(TRICKY)
    assert calls == [], "a block that was never entered derived forms"
    assert block._held == [], "an object that was never entered held derived forms"
    assert obslog._protected == {}, "an object that was never entered registered its value"
    assert _state_holding(MARK) == [], "an unentered object left a form in module state"


def test_a_second_block_holding_the_same_value_is_unaffected_by_the_first_ending() -> None:
    outer = obslog.protect(TRICKY)
    with outer:
        with obslog.protect(TRICKY):
            assert obslog.scrub(f"x {TRICKY} y") == "x [REDACTED] y"
        assert obslog.scrub(f"x {TRICKY} y") == "x [REDACTED] y", "the inner block ending released the outer one"
    assert obslog._protected == {}
    assert _state_holding(MARK) == []


def test_two_threads_protecting_different_values_do_not_release_each_others() -> None:
    other = "OTHER-START-" + "y" * 9_000
    seen: list[str] = []
    ready = threading.Barrier(2)

    def hold(value: str, marker: str) -> None:
        with obslog.protect(value):
            ready.wait(timeout=10)
            seen.append(obslog.scrub(f"before {value} after"))

    threads = [threading.Thread(target=hold, args=(TRICKY, MARK)),
               threading.Thread(target=hold, args=(other, "OTHER-START-"))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)
    assert seen == ["before [REDACTED] after", "before [REDACTED] after"], seen
    assert obslog._protected == {}, "a value stayed registered after both blocks ended"


def test_two_equal_length_values_are_searched_in_the_order_they_were_protected() -> None:
    """Ties keep registration order, as at the base.

    Which of two overlapping equal-length values is replaced first decides what text is left behind, so the order
    must come from the order they were protected and never from the forms themselves.
    """
    first, second = "AAAABBBB", "BBBBAAAA"
    line = "AAAABBBBAAAA"
    with obslog.protect(first, second):
        assert obslog.scrub(line) == "[REDACTED]AAAA"
    with obslog.protect(second, first):
        assert obslog.scrub(line) == "AAAA[REDACTED]"


def test_an_extra_longer_than_the_line_is_not_derived(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """An extra that cannot occur in the line must cost a length comparison, not a rebuild of its forms."""
    calls: list[int] = []
    real = obslog._build_forms

    def counting(value: str) -> tuple[str, ...]:
        calls.append(len(value))
        return real(value)

    monkeypatch.setattr(obslog, "_build_forms", counting)
    assert obslog.scrub("hi", extra=["Z" * 5_000]) == "hi"
    assert calls == [], "an extra longer than the line was derived anyway"
    assert obslog.scrub("hi" + "Z" * 5_000, extra=["Z" * 5_000]).count("[REDACTED]") == 1
    assert calls == [5_000], "an extra that fits the line was not derived"


def test_a_candidate_is_measured_against_the_line_as_it_arrived() -> None:
    """The guard uses the original text, as at the base, not the text after earlier replacements.

    A protected eight-character value is replaced by a ten-character marker, so the line grows. An extra of nine
    characters was too long for the original line and must still be skipped, rather than matching the marker the first
    replacement wrote.
    """
    with obslog.protect("AAAAAAAA"):
        assert obslog.scrub("AAAAAAAA", extra=["[REDACTED"]) == "[REDACTED]"


def test_the_active_values_are_snapshotted_before_the_extras_are_read() -> None:
    """The base took its snapshot of the active values before it materialised the extras, and that order is load-bearing.

    An extra iterable that ends a protection scope while it is being read must not remove the value from the line that
    is being written.
    """
    value = "SNAPSHOT-FIRST-1234"
    block = obslog.protect(value)
    state = {"block": block}

    def gen():
        state["block"].__exit__(None, None, None)
        yield "unrelated-extra-value"

    block.__enter__()
    assert obslog.scrub(f"pre {value} post", extra=gen()) == "pre [REDACTED] post"
    assert obslog._protected == {}


def test_an_extra_iterable_is_consumed_the_way_the_base_consumed_it() -> None:
    """Extras are materialised before use, as the base's concatenation did, so a generator is consumed once."""
    value = "GENERATOR-EXTRA-1234"
    seen: list[str] = []

    def gen():
        for item in (value,):
            seen.append(item)
            yield item

    assert obslog.scrub(f"before {value} after", extra=gen()) == "before [REDACTED] after"
    assert seen == [value]


def test_a_block_cannot_be_entered_twice_and_does_not_strand_its_registration() -> None:
    """One-shot, as the generator manager was: a second entry raises and the registry still ends empty."""
    block = obslog.protect(TRICKY)
    with block:
        with pytest.raises(RuntimeError):
            block.__enter__()
        assert obslog.scrub(f"x {TRICKY} y") == "x [REDACTED] y", "the rejected entry disturbed the open block"
    assert obslog._protected == {}, "a re-entry attempt stranded a registration"
    assert block._held == [] and block._values == (), "the finished block kept something"
    with pytest.raises(RuntimeError):
        block.__enter__()
    assert obslog._protected == {}


def test_a_block_whose_derivation_raises_holds_nothing(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """If deriving fails while the block opens there is no __exit__, so the object must drop the caller's strings."""
    def failing(value: str) -> tuple[str, ...]:
        raise ValueError("cannot derive")

    monkeypatch.setattr(obslog, "_build_forms", failing)
    block = obslog.protect(TRICKY)
    with pytest.raises(ValueError), block:
        pass
    assert obslog._protected == {}
    assert block._held == [] and block._values == (), "a failed entry kept the caller's strings"


# ---- the value and every form of it are replaced, at any length, with the text around them kept ---------------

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


def test_every_transformed_form_of_a_long_value_is_replaced_and_the_text_around_it_survives() -> None:
    forms = [form for form in obslog._build_forms(TRICKY) if form != TRICKY]
    assert forms, "no maintained form transformed this value, so this test would prove nothing"
    for form in forms:
        with obslog.protect(TRICKY):
            out = obslog.scrub(f"before {form} after")
        assert out == "before [REDACTED] after", f"a transformed form survived: {form[:40]!r}"


def test_a_value_at_both_edges_of_the_line_is_removed() -> None:
    with obslog.protect(LONG):
        assert obslog.scrub(f"{LONG} after") == "[REDACTED] after"
        assert obslog.scrub(f"before {LONG}") == "before [REDACTED]"
        assert obslog.scrub(LONG) == "[REDACTED]"


def test_two_occurrences_of_a_value_in_one_line_are_both_removed() -> None:
    with obslog.protect(LONG):
        out = obslog.scrub(f"{LONG} and again {LONG} end")
    assert out == "[REDACTED] and again [REDACTED] end"
    assert LONG not in out


def test_adjacent_occurrences_of_a_value_are_both_removed() -> None:
    with obslog.protect(LONG):
        out = obslog.scrub(f"{LONG}{LONG}")
    assert out == "[REDACTED][REDACTED]"
    assert LONG not in out


def test_a_value_that_contains_another_protected_value_is_removed_whole() -> None:
    inner, outer = "sharedprefix-12345", "sharedprefix-12345-and-the-rest-67890"
    with obslog.protect(inner, outer):
        assert obslog.scrub(f"a {outer} b") == "a [REDACTED] b"
        assert obslog.scrub(f"a {inner} b") == "a [REDACTED] b"


def test_an_occurrence_inside_a_longer_line_keeps_the_rest_of_the_line() -> None:
    line = "start " + "filler " * 2000 + LONG + " tail"
    with obslog.protect(LONG):
        out = obslog.scrub(line)
    assert LONG not in out
    assert out.startswith("start filler ") and out.endswith(" tail")
    assert out.count("[REDACTED]") == 1


# ---- bounds that keep the cost predictable --------------------------------------------------------------------

def test_a_value_has_a_bounded_number_of_forms() -> None:
    values = ["x", "short", 'quote " here', "back\\slash", "new\nline", "\u00e9\u2713", "a" * 5000, TRICKY]
    for value in values:
        assert len(obslog._build_forms(value)) <= 10, f"more than ten forms for a value of {len(value)} chars"


def test_a_line_shorter_than_every_form_does_no_work(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """The common case: a prompt held across many short lines must not be scanned for on any of them."""
    searched: list[int] = []
    real = obslog._build_forms

    def counting(value: str) -> tuple[str, ...]:
        searched.append(len(value))
        return real(value)

    monkeypatch.setattr(obslog, "_build_forms", counting)
    with obslog.protect(LONG):
        derived = len(searched)
        targets = obslog._targets()
        assert targets and all(length > 30 for length, _forms in targets), "the value is not longer than the line"
        for _ in range(50):
            assert obslog.scrub("a short line with no prompt in it") == "a short line with no prompt in it"
    assert len(searched) == derived, "a short line derived forms for a value it cannot contain"


def test_no_module_cache_retains_the_forms_of_a_protected_value() -> None:
    """The leak the old module-level form cache carried: a short value's forms stayed in it after the block ended."""
    value = "PROMPT-" + "z" * 200
    with obslog.protect(value):
        assert obslog.scrub(f"x {value} y") == "x [REDACTED] y"
    caches = [name for name, attr in vars(obslog).items()
              if callable(attr) and hasattr(attr, "cache_info") and attr.cache_info().currsize]
    assert caches == [], f"a module-level cache still holds forms: {caches}"


def test_a_short_value_is_still_redacted_and_released() -> None:
    key = "correct-horse-battery-staple"
    with obslog.protect(key):
        assert obslog.scrub(f"header {key} end") == "header [REDACTED] end"
    assert key in obslog.scrub(key), "nothing stays protected after the block"
