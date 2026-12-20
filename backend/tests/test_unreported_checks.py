"""A check the tool never reported is not a check that ran (ERR-14).

Trivy names every check it evaluated, passed or failed, in its report. The normaliser already collected those ids into
``ToolOutput.checks_seen``, and then the chain dropped them: the dispatcher result had no field for them, the merge had
nothing to union, and the static stage read the attribute off a class that did not have it, so its list of unreported
checks was always empty. A registered check that trivy never mentioned was therefore published as executed on the files
it read, which is the one thing coverage exists to prevent.

These tests hold the chain end to end: the normaliser's ids reach the dispatcher result, survive a merge of two
invocations, and turn the unreported check into a skipped record with a reason rather than an executed one.
"""

from __future__ import annotations

from types import SimpleNamespace

from tracex.deterministic.dispatch.normalizers.trivy import _trivy
from tracex.deterministic.dispatch.runner import ToolResult, merge_results
from tracex.engine.stages.static import _unreported
from tracex.modules.reviews.coverage import CoverageRecord, mark_unreported

TOOL = {"id": "trivy", "check_ids": {"DS-0002": "trivy.dockerfile-root-user",
                                     "DS-0026": "trivy.dockerfile-no-healthcheck"}}

REPORT = {"Results": [{"Target": "Dockerfile", "Type": "dockerfile", "Misconfigurations": [
    {"ID": "DS-0002", "Title": "Image user should not be 'root'", "Severity": "HIGH", "Status": "PASS"},
    {"ID": "DS-0026", "Title": "No HEALTHCHECK", "Severity": "LOW", "Status": "FAIL",
     "CauseMetadata": {"StartLine": 1, "EndLine": 1}},
]}]}


def _registry() -> SimpleNamespace:
    return SimpleNamespace(tools={"trivy": TOOL}, capabilities={})


def test_the_normaliser_keeps_every_check_the_tool_named() -> None:
    adapted = _trivy(REPORT, TOOL)
    assert adapted.checks_seen == frozenset({"DS-0002", "DS-0026"}), "a check that passed is a check the tool evaluated"


def test_the_dispatcher_result_carries_them_and_a_merge_unions_them() -> None:
    one = ToolResult("trivy", "0.60.0", "ok", 1, 1, 1, checks_seen=frozenset({"DS-0002"}))
    two = ToolResult("trivy", "0.60.0", "ok", 1, 1, 1, checks_seen=frozenset({"DS-0026"}))
    assert one.checks_seen == frozenset({"DS-0002"})
    assert merge_results([one, two]).checks_seen == frozenset({"DS-0002", "DS-0026"})


def test_a_check_the_tool_never_mentioned_is_unreported() -> None:
    result = ToolResult("trivy", "0.60.0", "ok", 1, 1, 1, checks_seen=frozenset({"DS-0002"}))
    assert _unreported([result], _registry()) == ["trivy.dockerfile-no-healthcheck"]


def test_a_check_the_tool_reported_passing_is_not_unreported() -> None:
    result = ToolResult("trivy", "0.60.0", "ok", 1, 1, 1, checks_seen=frozenset({"DS-0002", "DS-0026"}))
    assert _unreported([result], _registry()) == []


def test_a_tool_that_names_no_checks_infers_nothing() -> None:
    """Semgrep and gitleaks report findings, not a per-check verdict, so no check is called unreported from silence."""
    result = ToolResult("semgrep", "1.0", "ok", 1, 1, 1)
    assert _unreported([result], SimpleNamespace(tools={"semgrep": {"check_ids": {"R": "semgrep.r"}}},
                                                 capabilities={})) == []


def test_an_unreported_check_becomes_skipped_with_its_reason() -> None:
    capability = {"id": "CAP-WK-026-dockerfile-no-healthcheck", "rule_id": "trivy.dockerfile-no-healthcheck"}
    records = [CoverageRecord(capability["id"], "executed", None, 1, 1)]
    marked = mark_unreported(records, {"trivy.dockerfile-no-healthcheck"}, {capability["id"]: capability})
    assert (marked[0].state, marked[0].reason is not None) == ("skipped", True)
    assert "did not report this check" in marked[0].reason


def test_a_tool_whose_report_holds_verdicts_and_names_none_reports_none() -> None:
    """An empty verdict list is a tool that evaluated nothing, not a tool that never reports per check (ERR-14)."""
    empty = _trivy({"Results": []}, TOOL)
    assert empty.checks_seen == frozenset() and empty.reports_checks is True
    result = ToolResult("trivy", "0.60.0", "ok", 1, 1, 1, checks_seen=empty.checks_seen,
                        reports_checks=empty.reports_checks)
    assert _unreported([result], _registry()) == ["trivy.dockerfile-no-healthcheck", "trivy.dockerfile-root-user"]


def test_a_tool_that_does_not_report_per_check_still_infers_nothing() -> None:
    """The same empty set from a tool whose output carries no verdicts means nothing at all."""
    result = ToolResult("semgrep", "1.0", "ok", 1, 1, 1, checks_seen=frozenset(), reports_checks=False)
    assert _unreported([result], SimpleNamespace(tools={"semgrep": {"check_ids": {"R": "semgrep.r"}}},
                                                 capabilities={})) == []


def test_a_trivy_report_with_verdicts_still_marks_only_the_unmentioned_ones() -> None:
    adapted = _trivy(REPORT, TOOL)  # one check passing, one failing, both named
    result = ToolResult("trivy", "0.60.0", "ok", 1, 1, 1, checks_seen=adapted.checks_seen,
                        reports_checks=adapted.reports_checks)
    assert adapted.reports_checks is True
    assert _unreported([result], _registry()) == []
