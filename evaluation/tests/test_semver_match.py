"""The independent version matchers: OSV event semantics and the npm range language."""

import pytest
from tracex_eval import semver_match as sm

INTRO_FIX = [{"introduced": "0"}, {"fixed": "4.2.0"}]


@pytest.mark.parametrize("version,expected", [
    ("0.0.1", True), ("4.1.9", True), ("4.2.0", False), ("4.2.1", False),
    ("4.2.0-beta.1", True),  # a prerelease sorts below the release that fixed it
    ("3.1.9-1", True),
])
def test_introduced_zero_then_fixed(version, expected):
    assert sm.in_range(version, INTRO_FIX) is expected


def test_several_intervals_last_affected_and_open_ended_ranges():
    two = [{"introduced": "1.0.0"}, {"fixed": "1.2.0"}, {"introduced": "2.0.0"}, {"fixed": "2.1.0"}]
    assert [sm.in_range(v, two) for v in ("0.9.0", "1.0.0", "1.2.0", "2.0.5", "2.1.0")] == [False, True, False, True, False]
    last = [{"introduced": "1.0.0"}, {"last_affected": "1.4.2"}]
    assert [sm.in_range(v, last) for v in ("1.4.2", "1.4.3")] == [True, False]
    assert sm.in_range("99.0.0", [{"introduced": "5.0.0"}]) is True
    assert sm.in_range("4.9.9", [{"introduced": "5.0.0"}]) is False


def test_events_are_applied_in_version_order_not_listed_order():
    assert sm.in_range("1.5.0", [{"fixed": "2.0.0"}, {"introduced": "1.0.0"}]) is True


def test_prerelease_identifiers_order_as_semver_says():
    order = ["1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-alpha.beta", "1.0.0-beta", "1.0.0-beta.2", "1.0.0-beta.11", "1.0.0-rc.1", "1.0.0"]
    keys = [sm.parse(v) for v in order]
    assert keys == sorted(keys) and len(set(keys)) == len(keys)


def test_a_version_that_is_not_semver_is_unknown_not_false():
    assert sm.parse("not-a-version") is None and sm.in_range("", INTRO_FIX) is None
    assert sm.affected_by("1.0", {"ranges": [{"type": "GIT", "events": [{"introduced": "0"}]}]}) is False
    assert sm.affected_by("weird", {"ranges": [{"type": "SEMVER", "events": INTRO_FIX}]}) is None


def test_affected_by_honours_an_explicit_versions_list():
    entry = {"versions": ["1.0.0", "1.0.1"], "ranges": []}
    assert sm.affected_by("1.0.1", entry) is True and sm.affected_by("1.0.2", entry) is False


@pytest.mark.parametrize("version,expression,expected", [
    ("1.1.2", ">=1.0.0 <1.2.11", True), ("1.2.11", ">=1.0.0 <1.2.11", False),
    ("3.9.0", ">=0.0.0", True), ("2.0.0", "<1.0.0 || >=2.0.0 <2.1.0", True), ("2.1.0", "<1.0.0 || >=2.0.0 <2.1.0", False),
    ("1.0.0", "*", True),
])
def test_npm_ranges(version, expression, expected):
    assert sm.npm_range_satisfies(version, expression) is expected


def test_npm_ranges_leave_prereleases_out_unless_the_range_names_one_of_the_same_core():
    assert sm.npm_range_satisfies("3.1.9-1", ">=0.0.0 <4.0.0") is False  # node-semver's rule, which OSV's does not share
    assert sm.npm_range_satisfies("3.1.9-1", ">=3.1.9-0 <4.0.0") is True
    assert sm.has_prerelease("3.1.9-1") and not sm.has_prerelease("3.1.9")
