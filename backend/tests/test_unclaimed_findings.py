"""What the report does with a finding no registered capability owns, and with a check below the old severity floor.

Two ways a real finding used to disappear: the scan was invoked with a severity floor, so anything below HIGH never
reached the normaliser, and an unregistered finding became a tool note, which made the run partial without saying what
was seen. Neither is a coverage gap. A capability's finding is published whatever its severity, and a check no
capability ships is recorded as unclaimed: the check id, its severity, how many, and one example path.
"""

from __future__ import annotations

import json
import uuid
from types import SimpleNamespace

from tracex.core.limits import repo_root
from tracex.deterministic.dispatch.normalizers.trivy import _trivy
from tracex.engine import checkpoints
from tracex.engine.stages.static import _unclaimed

TRIVY_CONFIG = repo_root() / "catalog" / "tools" / "trivy.json"
KUBERNETES_CAPABILITY = {"id": "CAP-WK-027-kubernetes-use-specific-tags",
                         "rule_id": "trivy.kubernetes-use-specific-tags", "tool_id": "trivy", "weakness_id": "WK-027"}


def _report(*findings: dict) -> dict:
    return {"Results": [{"Target": "deployment.yaml", "Type": "kubernetes", "Misconfigurations": list(findings)}]}


def _finding(check: str, severity: str, line: int = 12) -> dict:
    return {"ID": check, "Title": check, "Severity": severity, "Status": "FAIL",
            "CauseMetadata": {"StartLine": line, "EndLine": line}}


def test_the_trivy_tool_config_runs_the_scan_with_no_severity_filter() -> None:
    """The floor was the reason a MEDIUM finding the catalogue registers never reached the report."""
    argv = json.loads(TRIVY_CONFIG.read_text())["argv"]
    assert not [arg for arg in argv if arg.startswith("--severity")], argv
    assert "HIGH,CRITICAL" not in argv


def test_a_registered_check_is_attributed_whatever_its_severity() -> None:
    """KSV-0013 is MEDIUM, below the floor that was in the config; it still belongs to its capability."""
    (observation,) = _trivy(_report(_finding("KSV-0013", "MEDIUM")),
                            {"check_ids": {"KSV-0013": "trivy.kubernetes-use-specific-tags"}}).observations
    assert observation["payload"]["severity"] == "MEDIUM"
    reg = SimpleNamespace(capabilities={KUBERNETES_CAPABILITY["id"]: KUBERNETES_CAPABILITY})
    plan = SimpleNamespace(capabilities={})
    row = SimpleNamespace(rule_id=observation["rule_id"], tool_id="trivy", locator=observation["locator"],
                          payload=observation["payload"], tool_run_id=uuid.uuid4(), kind=observation.get("kind"),
                          identity=None)
    (attributed,) = checkpoints.publishable_observations(reg, plan, {"deployment.yaml": object()}, [row])
    assert attributed["weakness_id"] == "WK-027"
    assert attributed["capability"]["id"] == KUBERNETES_CAPABILITY["id"]


def test_a_check_no_capability_owns_is_recorded_as_unclaimed_once_per_check() -> None:
    """Three unregistered findings on two check ids become two rows, each with its count and one example path."""
    observations = _trivy(_report(_finding("KSV-0014", "HIGH"), _finding("KSV-0014", "HIGH", 20),
                                  _finding("KSV-0021", "LOW", 30)),
                          {"check_ids": {}}).observations
    reg = SimpleNamespace(capabilities={KUBERNETES_CAPABILITY["id"]: KUBERNETES_CAPABILITY})
    rows = _unclaimed([SimpleNamespace(tool_id="trivy", observations=observations)], reg)
    assert [(row["check"], row["severity"], row["count"]) for row in rows] == [
        ("KSV-0014", "HIGH", 2), ("KSV-0021", "LOW", 1)]
    assert {row["example_path"] for row in rows} == {"deployment.yaml"}
    assert all(row["tool_id"] == "trivy" for row in rows)


def test_a_registered_check_the_tool_never_reported_is_not_observed_and_the_run_is_partial() -> None:
    """Silence from the tool is not a clean file: a check it never mentioned is skipped, with the reason, and partial."""
    from tracex.deterministic.dispatch.runner import ToolResult
    from tracex.engine.stages.static import _unreported
    from tracex.modules.reviews.coverage import CoverageRecord, mark_unreported

    capability = {"id": "CAP-WK-027-kubernetes-use-specific-tags", "rule_id": "trivy.kubernetes-use-specific-tags",
                  "tool_id": "trivy", "weakness_id": "WK-027"}
    (record,) = mark_unreported([CoverageRecord(capability["id"], "executed", None, 1, 1)],
                                {"trivy.kubernetes-use-specific-tags"}, {capability["id"]: capability})
    assert record.state == "skipped"
    assert record.reason and "did not report this check at all" in record.reason
    # the same run says which registered checks trivy never mentioned, from the check ids it did report. The result is
    # the real one the stage holds, not a stand-in: the field it reads has to exist on what the runner returns.
    reg = SimpleNamespace(capabilities={capability["id"]: capability},
                          tools={"trivy": {"check_ids": {"KSV-0013": "trivy.kubernetes-use-specific-tags",
                                                         "KSV-0017": "trivy.kubernetes-no-privileged-containers"}}})
    reported = ToolResult("trivy", "0.77.0", "ok", 10, 5, 100, checks_seen=frozenset({"KSV-0017"}))
    assert _unreported([reported], reg) == ["trivy.kubernetes-use-specific-tags"]
    # a tool that reports nothing per check leaves the list empty, so nothing is downgraded on a guess
    assert _unreported([ToolResult("trivy", "0.77.0", "ok", 10, 5, 100)], reg) == []


def test_the_check_ids_the_normaliser_saw_are_carried_on_the_result() -> None:
    """The normaliser's answer used to stop at the normaliser: the result had no field for it, so coverage read none."""
    from dataclasses import fields

    from tracex.deterministic.dispatch.runner import ToolResult

    adapted = _trivy(_report(_finding("KSV-0013", "MEDIUM"),
                             {**_finding("KSV-0017", "HIGH"), "Status": "PASS"}), {"check_ids": {}})
    assert adapted.checks_seen == frozenset({"KSV-0013", "KSV-0017"})
    assert "checks_seen" in {field.name for field in fields(ToolResult)}


def test_the_static_stage_keeps_no_second_copy_of_the_publish_filter() -> None:
    """One filter decides what may be published; a second one in the stage drifted from it once already."""
    from tracex.engine.stages import static

    assert not hasattr(static, "_known_observations")
