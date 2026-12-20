"""A check a tool gave no verdict for is unknown, and only an exhaustive tool's silence is evidence (ERR-14).

Trivy lists the checks its findings could have come from, and the passes it evaluated on the resource types it found.
It does not name every check it evaluated: on a bucket-only tree the security-group and task-definition checks are
absent because there is nothing for them to read. So absence from its report establishes nothing either way, and the
first version of this code read it as "did not run", which made nearly every run partial for a reason no tree could fix.

Two answers now, and the tool's own output contract decides which:
  * a tool that does not claim exhaustiveness leaves the check unknown: coverage omits the record entirely - calling it
    executed would invent a verdict, calling it skipped would invent the other one - and the run carries a note naming
    the tool, which does not make the run partial;
  * a tool that declares it names every check it evaluated is held to that: silence from it is evidence the check did
    not run, the record becomes skipped with its reason, and the run is partial.

These tests hold both, and they exercise the exhaustive side through a synthetic result rather than through trivy,
because trivy is no longer on that side of the line.
"""

from __future__ import annotations

from types import SimpleNamespace

from tracex.deterministic.dispatch.normalizers.trivy import _trivy
from tracex.deterministic.dispatch.runner import ToolResult, merge_results
from tracex.engine.stages.static import _unreported
from tracex.modules.reviews.coverage import CoverageRecord, IncompleteReporting, mark_unreported, penalise_unreported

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
    assert adapted.reports_checks is False, "trivy does not claim to name every check it evaluated"


def test_the_dispatcher_result_carries_them_and_a_merge_unions_them() -> None:
    one = ToolResult("trivy", "0.60.0", "ok", 1, 1, 1, checks_seen=frozenset({"DS-0002"}))
    two = ToolResult("trivy", "0.60.0", "ok", 1, 1, 1, checks_seen=frozenset({"DS-0026"}))
    assert one.checks_seen == frozenset({"DS-0002"})
    assert merge_results([one, two]).checks_seen == frozenset({"DS-0002", "DS-0026"})


def test_a_non_exhaustive_tool_leaves_the_check_unknown_rather_than_unreported() -> None:
    result = ToolResult("trivy", "0.60.0", "ok", 1, 1, 1, checks_seen=frozenset({"DS-0002"}), reports_checks=False,
                        names_verdicts=True)
    unknown, penalised, notes = _unreported([result], _registry())

    assert unknown == ["trivy.dockerfile-no-healthcheck"]
    assert penalised == [], "silence from a findings-only tool is not evidence that the check did not run"
    assert [(n.tool_id, n.checks) for n in notes] == [("trivy", 1)]


def test_an_exhaustive_tool_is_still_held_to_its_silence() -> None:
    result = ToolResult("trivy", "0.60.0", "ok", 1, 1, 1, checks_seen=frozenset({"DS-0002"}), reports_checks=True,
                        names_verdicts=True)
    unknown, penalised, notes = _unreported([result], _registry())

    assert (unknown, notes) == ([], [])
    assert penalised == ["trivy.dockerfile-no-healthcheck"]


def test_a_check_the_tool_reported_passing_is_never_unreported() -> None:
    result = ToolResult("trivy", "0.60.0", "ok", 1, 1, 1, checks_seen=frozenset({"DS-0002", "DS-0026"}),
                               names_verdicts=True)
    assert _unreported([result], _registry()) == ([], [], [])


def test_a_tool_that_names_no_checks_infers_nothing() -> None:
    """Semgrep and gitleaks report findings, not a per-check verdict, so no check is called anything from silence."""
    result = ToolResult("semgrep", "1.0", "ok", 1, 1, 1)
    assert _unreported([result], SimpleNamespace(tools={"semgrep": {"check_ids": {"R": "semgrep.r"}}},
                                                 capabilities={})) == ([], [], [])


def test_an_unknown_check_is_omitted_from_the_per_check_result() -> None:
    capability = {"id": "CAP-WK-026-dockerfile-no-healthcheck", "rule_id": "trivy.dockerfile-no-healthcheck"}
    records = [CoverageRecord(capability["id"], "executed", None, 1, 1)]
    marked = mark_unreported(records, {"trivy.dockerfile-no-healthcheck"}, {capability["id"]: capability})

    assert marked == [], "unknown is neither executed nor skipped, so there is no record to make either claim"


def test_an_exhaustive_tools_silence_still_becomes_a_skipped_record() -> None:
    capability = {"id": "CAP-WK-026-dockerfile-no-healthcheck", "rule_id": "trivy.dockerfile-no-healthcheck"}
    records = [CoverageRecord(capability["id"], "executed", None, 1, 1)]
    marked = penalise_unreported(records, {"trivy.dockerfile-no-healthcheck"}, {capability["id"]: capability})

    assert (marked[0].state, marked[0].reason is not None) == ("skipped", True)
    assert "did not evaluate it" in marked[0].reason


def test_the_note_names_the_tool_and_claims_nothing_about_its_internals() -> None:
    note = IncompleteReporting("trivy", 3).limitation()

    assert note.startswith("trivy: "), "the limitation has to name the tool a reader should look at"
    assert "reported no verdict for 3 registered checks" in note
    assert "does not claim exhaustive reporting" in note
    assert "unknown" in note
    for claim in ("did not run", "failed", "skipped", "did not evaluate"):
        assert claim not in note, f"the note must not assert what the tool did internally: {claim!r}"


def test_a_trivy_report_with_verdicts_names_only_what_it_evaluated() -> None:
    adapted = _trivy(REPORT, TOOL)  # one check passing, one failing, both named
    result = ToolResult("trivy", "0.60.0", "ok", 1, 1, 1, checks_seen=adapted.checks_seen,
                        reports_checks=adapted.reports_checks, names_verdicts=adapted.names_verdicts)
    assert _unreported([result], _registry()) == ([], [], [])


def test_an_empty_trivy_report_is_not_a_claim_that_nothing_ran() -> None:
    """A report that lists nothing says nothing: it is not the tool declaring that every check failed to run."""
    empty = _trivy({"Results": []}, TOOL)
    assert empty.checks_seen == frozenset() and empty.reports_checks is False
    unknown, penalised, notes = _unreported([ToolResult("trivy", "0.60.0", "ok", 1, 1, 1,
                                                       checks_seen=empty.checks_seen,
                                                       reports_checks=empty.reports_checks,
                                                       names_verdicts=empty.names_verdicts)], _registry())
    # Every registered check trivy could answer for is unknown, and the note names the tool. What it does not say is
    # that the checks failed to run - that is the claim this case has always refused to make.
    assert unknown == sorted(TOOL["check_ids"].values())
    assert penalised == [] and len(notes) == 1 and notes[0].tool_id == "trivy"
