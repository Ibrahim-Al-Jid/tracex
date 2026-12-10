"""The dockerfile-checks adapter: the reader's own report becomes observations, or the run stops.

The reader ships two rules, one per capability, and its output is the shape internal-checks reports: results with a
rule id and a span, the files it read, and the files it could not parse. What is held here is that a result becomes one
observation at the line the instruction starts on, that a result the adapter cannot read stops the run instead of
disappearing, and that the accounting the adapter hands back is the tool's own count.
"""

from __future__ import annotations

import pytest

from tracex.deterministic.catalog import load_registry
from tracex.deterministic.dispatch.failure import ToolFailure
from tracex.deterministic.dispatch.normalizers import NORMALIZERS

REPO_ROOT = None

RAW = {
    "results": [
        {"check_id": "df.dockerfile.remote-add", "path": "positive/Dockerfile", "start": 11, "end": 11},
        {"check_id": "df.dockerfile.fetch-and-execute", "path": "positive/Dockerfile", "start": 9, "end": 9},
    ],
    "scanned": ["positive/Dockerfile"],
    "parse_errors": [],
}


def _tool() -> dict:
    return load_registry().tools["dockerfile-checks"]


def test_a_result_becomes_one_observation_at_its_line():
    out = NORMALIZERS["dockerfile-checks"](RAW, _tool())
    assert [(o["rule_id"], o["locator"]["path"], o["locator"]["start_line"]) for o in out.observations] == [
        ("df.dockerfile.fetch-and-execute", "positive/Dockerfile", 9),
        ("df.dockerfile.remote-add", "positive/Dockerfile", 11),
    ]
    assert out.scanned == ["positive/Dockerfile"]
    assert out.reported == 2
    # the weakness is decided at the registry boundary from the tool's builtin rules, never here
    assert {o["weakness_id"] for o in out.observations} == {None}
    assert out.observations[0]["kind"] == "rule_match"


def test_the_two_rules_the_reader_reports_are_the_ones_the_record_declares():
    declared = set(_tool()["builtin_rules"])
    reported = {r["check_id"] for r in RAW["results"]}
    assert reported == declared


def test_a_path_inside_the_sandbox_is_stripped_to_the_snapshot_relative_one():
    raw = {"results": [{"check_id": "df.dockerfile.remote-add", "path": "/work/src/app/Dockerfile",
                        "start": 3, "end": 3}], "scanned": ["/work/src/app/Dockerfile"]}
    out = NORMALIZERS["dockerfile-checks"](raw, _tool())
    assert out.observations[0]["locator"]["path"] == "app/Dockerfile"
    assert out.scanned == ["app/Dockerfile"]


def test_a_result_with_no_rule_or_no_path_stops_the_run():
    for broken in ({"path": "a/Dockerfile", "start": 1, "end": 1},
                   {"check_id": "df.dockerfile.remote-add", "start": 1, "end": 1},
                   {"check_id": "", "path": "a/Dockerfile", "start": 1, "end": 1}):
        with pytest.raises(ToolFailure) as caught:
            NORMALIZERS["dockerfile-checks"]({"results": [broken], "scanned": []}, _tool())
        assert caught.value.status == "tool_reported_unexpected_output"


def test_output_that_is_not_the_readers_shape_stops_the_run():
    for raw in ([], {"scanned": []}, {"results": {}}, {"results": [1]}):
        with pytest.raises(ToolFailure) as caught:
            NORMALIZERS["dockerfile-checks"](raw, _tool())
        assert caught.value.status == "tool_reported_unexpected_output"


def test_a_span_the_reader_did_not_report_is_a_file_locator_and_not_a_null_span():
    raw = {"results": [{"check_id": "df.dockerfile.remote-add", "path": "a/Dockerfile"}], "scanned": []}
    out = NORMALIZERS["dockerfile-checks"](raw, _tool())
    assert out.observations[0]["locator"] == {"path": "a/Dockerfile"}
