"""A manifest the planner could not read is an evidence gap, not an absent dependency (UNC-06).

Dependency checks apply when the package they need is declared or imported. The planner read package.json files and
skipped the ones it could not open, so a malformed or unreadable manifest produced "neither declared nor imported" -
a statement about the project, made from evidence that was never read. Blueprint 04 says an unreadable file stays
unknown rather than empty; this is the planner obeying that.
"""
from __future__ import annotations

from pathlib import Path

from tracex.core.snapshot import SnapshotFile
from tracex.deterministic.plan import plan_scan

CAPABILITY = {
    "id": "CAP-TEST-express", "tool_id": "semgrep", "rule_id": "semgrep.express", "support_state": "implemented",
    "languages": ["javascript"], "applicability": {"requires_any_dependency": ["express"]},
}


class _Registry:
    def __init__(self) -> None:
        self.capabilities = {CAPABILITY["id"]: CAPABILITY}
        self.weaknesses: dict = {}


def _snapshot(tmp_path: Path, manifest: str | None) -> list[SnapshotFile]:
    (tmp_path / "app.js").write_text("const x = 1;\n")
    files = [SnapshotFile("app.js", "a" * 64, 12, "javascript")]
    if manifest is not None:
        (tmp_path / "package.json").write_text(manifest)
        files.append(SnapshotFile("package.json", "b" * 64, len(manifest), "json"))
    return files


def test_a_readable_manifest_without_the_package_is_not_applicable(tmp_path: Path) -> None:
    plan = plan_scan(_Registry(), _snapshot(tmp_path, '{"dependencies": {"lodash": "1.0.0"}}'), tmp_path)
    entry = plan.capabilities[CAPABILITY["id"]]
    assert entry.state == "not_applicable" and "neither declared" in entry.reason


def test_a_manifest_that_cannot_be_read_is_a_skip_with_the_gap_named(tmp_path: Path) -> None:
    plan = plan_scan(_Registry(), _snapshot(tmp_path, "{not json"), tmp_path)
    entry = plan.capabilities[CAPABILITY["id"]]
    assert entry.state == "skipped", "the planner could not establish the answer, so the check is not clean either"
    assert "could not be read" in entry.reason and "could not be established" in entry.reason


def test_a_declared_dependency_is_applicable_even_beside_an_unreadable_manifest(tmp_path: Path) -> None:
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "package.json").write_text("{not json")
    (tmp_path / "package.json").write_text('{"dependencies": {"express": "4.0.0"}}')
    (tmp_path / "app.js").write_text("require('express');\n")
    files = [SnapshotFile("app.js", "a" * 64, 19, "javascript"),
             SnapshotFile("package.json", "b" * 64, 32, "json"),
             SnapshotFile("sub/package.json", "c" * 64, 9, "json")]
    plan = plan_scan(_Registry(), files, tmp_path)
    assert plan.capabilities[CAPABILITY["id"]].state == "applicable"
