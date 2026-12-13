"""A check that reads a format the scanner does not analyse is still planned against those files (step 1.1).

The analysed-source list decides what the source scanner is pointed at and what a model request may contain. It is not
the set of files a check may read: a Terraform or YAML check would otherwise be recorded `not_applicable` on every
snapshot, which is the "wired and never applied" failure the `any` sentinel was introduced for.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tracex.core.snapshot import SnapshotFile
from tracex.deterministic.catalog import ANY_LANGUAGE
from tracex.deterministic.plan import ScanPlan, plan_scan
from tracex.deterministic.vocabulary import languages


def _file(path: str, language: str | None) -> SnapshotFile:
    return SnapshotFile(path=path, digest="0" * 64, size=1, language=language)


def _capability(cap_id: str, declared: list[str], **applicability: Any) -> dict[str, Any]:
    return {"id": cap_id, "languages": declared, "applicability": applicability, "tool_id": "semgrep"}


def _plan(root: Path, capability: dict[str, Any], files: list[SnapshotFile]) -> ScanPlan:
    class _Registry:
        capabilities = {capability["id"]: capability}

    return plan_scan(_Registry(), files, root, modules=set())  # type: ignore[arg-type]


def test_the_shipped_vocabulary_declares_yaml_and_terraform_as_read_but_not_analysed() -> None:
    read = languages()
    for token, extension in (("yaml", ".yaml"), ("yaml", ".yml"), ("terraform", ".tf"), ("terraform", ".tfvars")):
        assert read.by_extension[extension] == token
        assert token in read.declared and token not in read.analysed


def test_a_terraform_check_is_planned_against_the_terraform_files(tmp_path: Path) -> None:
    capability = _capability("CAP-TEST-terraform", ["terraform"])
    files = [_file("infra/main.tf", "terraform"), _file("app/main.py", "python")]
    plan = _plan(tmp_path, capability, files)
    assert plan.capabilities["CAP-TEST-terraform"].state == "applicable"
    assert plan.capabilities["CAP-TEST-terraform"].eligible == ("infra/main.tf",)


def test_a_source_check_does_not_gain_the_read_only_formats(tmp_path: Path) -> None:
    capability = _capability("CAP-TEST-python", ["python"])
    files = [_file("infra/main.tf", "terraform"), _file("app/main.py", "python")]
    plan = _plan(tmp_path, capability, files)
    assert plan.capabilities["CAP-TEST-python"].eligible == ("app/main.py",)


def test_a_read_only_format_the_check_does_not_name_is_not_eligible(tmp_path: Path) -> None:
    capability = _capability("CAP-TEST-yaml", ["yaml"])
    files = [_file("infra/main.tf", "terraform"), _file("ci/pipeline.yaml", "yaml")]
    plan = _plan(tmp_path, capability, files)
    assert plan.capabilities["CAP-TEST-yaml"].eligible == ("ci/pipeline.yaml",)


def test_the_any_sentinel_plans_the_whole_snapshot(tmp_path: Path) -> None:
    """`any` is the token a check that reads every file uses, so it is planned against the snapshot itself.

    This used to plan only the analysed sources, and the cost was measured: a tree whose only file was `.env` was
    skipped as having nothing eligible, so the secrets check that does read the whole tree never saw the file a
    leaked credential actually lives in. The read-only formats named by a record (`terraform`, `yaml`) and this
    token are different claims: one says "these files", the other says "all of them".
    """
    capability = _capability("CAP-TEST-any", [ANY_LANGUAGE])
    files = [_file("app/main.py", "python"), _file("infra/main.tf", "terraform"), _file(".env", None)]
    plan = _plan(tmp_path, capability, files)
    assert plan.capabilities["CAP-TEST-any"].eligible == ("app/main.py", "infra/main.tf", ".env")


def test_a_named_file_route_still_wins_over_the_language(tmp_path: Path) -> None:
    capability = _capability("CAP-TEST-dockerfile", ["dockerfile"],
                            requires_any_file_named=["Dockerfile"])
    files = [_file("Dockerfile", None), _file("deploy/app.dockerfile", "dockerfile")]
    plan = _plan(tmp_path, capability, files)
    assert plan.capabilities["CAP-TEST-dockerfile"].eligible == ("Dockerfile",)


@pytest.mark.parametrize("state", ["planned", "unsupported"])
def test_a_check_the_engine_cannot_run_is_not_planned_at_all(tmp_path: Path, state: str) -> None:
    """REQ-025: the plan carries the checks the engine can run, and a check it cannot run is not in it.

    Left to the applicability rules, such a check came out `not_applicable` with a reason about languages or packages,
    which reads as "considered and found inapplicable" rather than "this check cannot run". The exclusion is named for
    the two states that mean that, and it does not reach `implemented`: a check that is implemented but not yet proved
    is planned, because it runs.
    """
    files = [_file("src/app.js", "javascript")]
    capability = _capability("CAP-X", ["javascript"], requires_any_file_matching=["*.js"])
    capability["support_state"] = state
    assert _plan(tmp_path, capability, files).capabilities == {}


def test_an_implemented_check_is_still_planned(tmp_path: Path) -> None:
    files = [_file("src/app.js", "javascript")]
    capability = _capability("CAP-Y", ["javascript"], requires_any_file_matching=["*.js"])
    capability["support_state"] = "implemented"
    plan = _plan(tmp_path, capability, files)
    assert plan.capabilities["CAP-Y"].state == "applicable"
