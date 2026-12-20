"""A coverage gap is a measured difference, never a subtraction from a silence.

ERR-14, one layer above the per-check verdict: a tool that does not report which files it read leaves ``reviewed`` at
zero because there is no count, not because it counted zero. The eligible count is real, so subtracting the two
produces a number, and a number is what the run's partial flag and its limitations read. ``None`` and ``[]`` are
therefore different facts and only ``[]`` is a measurement (ERR-01).
"""

from __future__ import annotations

from types import SimpleNamespace

from tracex.core.snapshot import SnapshotFile
from tracex.modules.reviews.coverage import compute_coverage, coverage_rows, measured_gaps, unknown_read_tools

CAP = {"id": "CAP-WK-039-aws-s3-no-public-access-with-acl", "tool_id": "trivy",
       "rule_id": "trivy.aws-s3-no-public-access-with-acl", "weakness_id": "WK-039", "applicability": {},
       "languages": ["terraform"]}
CAPS = {CAP["id"]: CAP}
#: A second capability whose tool does report its reads, so the mixed case below has both answers in one run.
REPORTING_CAP = {"id": "CAP-WK-001-express-session", "tool_id": "semgrep", "rule_id": "semgrep.express-session",
                 "weakness_id": "WK-001", "applicability": {}, "languages": ["javascript"]}
PLAN = SimpleNamespace(capabilities={CAP["id"]: SimpleNamespace(eligible=["main.tf", "bucket.tf"], state="applicable")})
FILES = [SnapshotFile("main.tf", "a" * 64, 10, "terraform"), SnapshotFile("bucket.tf", "b" * 64, 10, "terraform")]


def _records(tool_scanned):
    return compute_coverage(CAPS, FILES, {"main.tf", "bucket.tf"}, PLAN, set(), tool_scanned=tool_scanned)


def test_an_unreported_read_set_is_not_a_gap() -> None:
    """The tool ran and did not say what it read: the record says so, and the difference is not counted."""
    records = _records({"trivy": None})
    assert [(r.state, r.eligible, r.reviewed) for r in records] == [("executed", 2, 0)]
    assert "does not report which files it read" in records[0].reason
    assert measured_gaps(records, CAPS, {"trivy": None}) == []
    # The same signal decides the per-target rows, so the two readers cannot disagree about what was measured.
    assert unknown_read_tools({"trivy": None, "semgrep": []}) == {"trivy"}
    assert [row["target"] for row in coverage_rows(CAPS, FILES, records, {"trivy": None})] == ["."]


def test_a_measured_shortfall_is_still_a_gap() -> None:
    """The tool reported reading one of the two eligible files: that is a real gap and the run is partial for it."""
    records = _records({"trivy": ["main.tf"]})
    assert [(r.state, r.eligible, r.reviewed) for r in records] == [("executed", 2, 1)]
    gaps = measured_gaps(records, CAPS, {"trivy": ["main.tf"]})
    assert [g.check_id for g in gaps] == [CAP["id"]]
    # And the target the tool did not open is named in its own row, which is what the report prints.
    assert {row["target"]: row["state"] for row in coverage_rows(CAPS, FILES, records, {"trivy": ["main.tf"]})} == {
        "main.tf": "executed", "bucket.tf": "skipped"}


def test_a_measured_zero_is_a_skip_with_its_own_reason() -> None:
    """A tool that says it read none of the eligible files is not silence, and the record carries it as a skip."""
    records = _records({"trivy": []})
    assert [(r.state, r.eligible, r.reviewed) for r in records] == [("skipped", 2, 0)]
    assert records[0].reason == "the analyser read none of the eligible files"
    assert records[0].declared is False, "a skip the tool caused is not a documented skip, so it still makes the run partial"
    # It is a skip rather than an executed record, so the gap list is not where it is reported; the run's partial flag
    # reads the skipped-with-a-reason records too, which is why this case must not be folded into the gap list.
    assert measured_gaps(records, CAPS, {"trivy": []}) == []


def test_the_signal_is_per_tool_not_per_run() -> None:
    """One tool reporting its reads must not make another tool's silence look measured.

    The two answers are in one run here, because a predicate that asked "did any tool report reads" would pass the
    single-tool tests above and fail this one: the reporting tool's records would be counted correctly either way, and
    the silent tool's zero would be read as a shortfall.
    """
    caps = {CAP["id"]: CAP, REPORTING_CAP["id"]: REPORTING_CAP}
    plan = SimpleNamespace(capabilities={
        CAP["id"]: SimpleNamespace(eligible=["main.tf", "bucket.tf"], state="applicable"),
        REPORTING_CAP["id"]: SimpleNamespace(eligible=["main.tf", "bucket.tf"], state="applicable")})
    scanned = {"trivy": None, "semgrep": ["main.tf"]}
    records = compute_coverage(caps, FILES, {"main.tf", "bucket.tf"}, plan, set(), tool_scanned=scanned)
    by_check = {r.check_id: (r.state, r.eligible, r.reviewed) for r in records}
    assert by_check[CAP["id"]] == ("executed", 2, 0)
    assert by_check[REPORTING_CAP["id"]] == ("executed", 2, 1)
    assert [g.check_id for g in measured_gaps(records, caps, scanned)] == [REPORTING_CAP["id"]]


def test_a_tool_the_map_does_not_mention_is_unknown_and_not_a_measured_zero() -> None:
    """An executed tool with no entry in the map at all: the producer named nothing about it, so it is unknown.

    The map is expected to carry an entry for every tool that ran, but a reader must not depend on that: an absent key
    and an explicit ``None`` both say the read set is unknown, while a present empty list says the tool read nothing.
    Reading the absence as zero would turn a missing entry into a measured shortfall and a partial run.
    """
    records = _records({"semgrep": ["main.tf"]})  # trivy ran, and the map does not mention it
    assert [(r.state, r.eligible, r.reviewed) for r in records] == [("executed", 2, 0)]
    assert "does not report which files it read" in records[0].reason
    assert measured_gaps(records, CAPS, {"semgrep": ["main.tf"]}) == []
    # The per-target rows agree: no target is named as unread for a tool that never said what it read.
    assert [row["target"] for row in coverage_rows(CAPS, FILES, records, {"semgrep": ["main.tf"]})] == ["."]
    # And a tool that IS in the map with an empty list stays a measured zero, which is the case that must not move.
    measured = _records({"trivy": []})
    assert [(r.state, r.reviewed) for r in measured] == [("skipped", 0)]


def test_a_run_with_no_per_tool_map_at_all_is_unreported_rather_than_measured() -> None:
    """The whole map is None: the caller has no per-tool answer, so no tool's reads are counted against the tree.

    One scanned set for the whole run is not a read set. It is the tree the tools were handed, and counting it is the
    inference ERR-01 refuses, so a None map is unreported for every tool: the check executed, nothing is counted, no
    gap is measured and no target is named as unread. A capability with no tool behind it is the one exception, and it
    is not a read set either.
    """
    records = _records(None)
    assert [(r.state, r.eligible, r.reviewed) for r in records] == [("executed", 2, 0)]
    assert "does not report which files it read" in records[0].reason
    assert records[0].state != "skipped", "a check that ran is not a skip, so a run is not partial for it"
    assert measured_gaps(records, CAPS, None) == []
    # The per-target rows agree with the record: one row, the record's verdict, no target named as unread.
    assert [row["target"] for row in coverage_rows(CAPS, FILES, records, None)] == ["."]
