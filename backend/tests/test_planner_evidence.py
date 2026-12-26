"""A manifest the planner could not read is an evidence gap, not an absent dependency (UNC-06).

Dependency checks apply when the package they need is declared or imported. The planner read package.json files and
skipped the ones it could not open, so a malformed or unreadable manifest produced "neither declared nor imported" -
a statement about the project, made from evidence that was never read. Blueprint 04 says an unreadable file stays
unknown rather than empty; this is the planner obeying that.
"""
from __future__ import annotations

from pathlib import Path

from tracex.core.snapshot import SnapshotFile
from tracex.deterministic.plan import MAX_READ_BYTES, plan_scan

#: The ceiling the planner puts on one rendered gap clause (GAP_CLAUSE_CHARS there), pinned here so that raising it is
#: a change to a test rather than a change nobody notices.
GAP_CEILING = 240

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


def test_a_manifest_the_planner_did_not_read_is_named_in_the_answer(tmp_path: Path) -> None:
    """The answer is a statement about the evidence that was read, and it names what it did not read (UNC-06).

    A manifest the planner did not open contributes nothing to the answer, so the answer has to say that file was not
    read rather than let the package's absence sound like a fact about the project.
    """
    (tmp_path / "node_modules" / "vendor").mkdir(parents=True)
    (tmp_path / "app.js").write_text("const x = 1;\n")
    (tmp_path / "package.json").write_text('{"dependencies": {"lodash": "1.0.0"}}')
    (tmp_path / "node_modules" / "vendor" / "package.json").write_text('{"name": "vendor"}')
    files = [SnapshotFile("app.js", "a" * 64, 12, "javascript"),
             SnapshotFile("package.json", "b" * 64, 37, "json"),
             SnapshotFile("node_modules/vendor/package.json", "c" * 64, 34, "json")]
    entry = plan_scan(_Registry(), files, tmp_path).capabilities[CAPABILITY["id"]]
    assert entry.state == "not_applicable", entry.state  # the answer for the rest of the tree is still the right one
    assert "neither declared" in entry.reason, entry.reason
    assert "node_modules/vendor/package.json" in entry.reason, entry.reason
    assert "not read" in entry.reason, entry.reason


def test_a_file_whose_imports_were_not_read_is_named_in_the_answer(tmp_path: Path) -> None:
    """A file the planner did not read for imports is named, so the answer carries what it is missing (UNC-06).

    The size comes from the snapshot entry, which is what the planner decides on, so the test needs no large file and
    the file's content plays no part in the answer.
    """
    (tmp_path / "app.js").write_text("const x = 1;\n")
    (tmp_path / "unread.js").write_text("// not read for imports\n")
    (tmp_path / "package.json").write_text('{"dependencies": {"lodash": "1.0.0"}}')
    files = [SnapshotFile("app.js", "a" * 64, 12, "javascript"),
             SnapshotFile("unread.js", "d" * 64, MAX_READ_BYTES + 1, "javascript"),
             SnapshotFile("package.json", "b" * 64, 37, "json")]
    entry = plan_scan(_Registry(), files, tmp_path).capabilities[CAPABILITY["id"]]
    assert entry.state == "not_applicable", entry.state
    assert "unread.js" in entry.reason, entry.reason
    assert "not read" in entry.reason, entry.reason


def test_an_answer_with_nothing_left_unread_is_unchanged(tmp_path: Path) -> None:
    """Nothing was left unread, so the reason is the one it always was (UNC-06)."""
    (tmp_path / "app.js").write_text("const x = 1;\n")
    (tmp_path / "package.json").write_text('{"dependencies": {"lodash": "1.0.0"}}')
    files = [SnapshotFile("app.js", "a" * 64, 12, "javascript"),
             SnapshotFile("package.json", "b" * 64, 37, "json")]
    entry = plan_scan(_Registry(), files, tmp_path).capabilities[CAPABILITY["id"]]
    assert entry.reason == "express is neither declared in a package.json nor imported by a source file"


def test_a_long_list_of_unread_manifests_is_counted_not_recited(tmp_path: Path) -> None:
    """A reason names a few paths and counts the rest, so its length does not grow with the tree (UNC-06).

    Naming every path would put a dependency directory's whole manifest list into one sentence, and there is one
    such sentence per check that needs a dependency.
    """
    (tmp_path / "app.js").write_text("const x = 1;\n")
    (tmp_path / "package.json").write_text('{"dependencies": {"lodash": "1.0.0"}}')
    files = [SnapshotFile("app.js", "a" * 64, 12, "javascript"),
             SnapshotFile("package.json", "b" * 64, 37, "json")]
    for i in range(5):
        rel = f"node_modules/pkg-{i}/package.json"
        (tmp_path / "node_modules" / f"pkg-{i}").mkdir(parents=True)
        (tmp_path / rel).write_text("{")
        files.append(SnapshotFile(rel, "c" * 64, 1, "json"))
    entry = plan_scan(_Registry(), files, tmp_path).capabilities[CAPABILITY["id"]]
    assert entry.state == "not_applicable", entry.state
    assert "node_modules/pkg-0/package.json" in entry.reason, entry.reason
    assert "node_modules/pkg-2/package.json" in entry.reason, entry.reason
    assert "node_modules/pkg-3/package.json" not in entry.reason, entry.reason
    assert "and 2 more" in entry.reason, entry.reason


def test_a_long_path_does_not_lengthen_the_answer(tmp_path: Path) -> None:
    """The sentence is bounded in characters, not only in how many paths it names (UNC-06).

    A path can be long on its own, so a count of named paths is not a bound on the sentence a reader gets.
    """
    (tmp_path / "app.js").write_text("const x = 1;\n")
    (tmp_path / "package.json").write_text('{"dependencies": {"lodash": "1.0.0"}}')
    files = [SnapshotFile("app.js", "a" * 64, 12, "javascript"),
             SnapshotFile("package.json", "b" * 64, 37, "json")]
    for i in range(5):
        rel = f"node_modules/{'a-rather-long-directory-name-' * 4}{i}/package.json"
        (tmp_path / rel).parent.mkdir(parents=True)
        (tmp_path / rel).write_text("{")
        files.append(SnapshotFile(rel, "c" * 64, 1, "json"))
    entry = plan_scan(_Registry(), files, tmp_path).capabilities[CAPABILITY["id"]]
    assert entry.state == "not_applicable", entry.state
    assert "the evidence is incomplete: " in entry.reason, entry.reason
    clause = entry.reason.split("the evidence is incomplete: ", 1)[1]
    assert len(clause) <= GAP_CEILING, clause
    assert "more" in clause, clause


def test_a_path_too_long_to_name_is_counted_instead(tmp_path: Path) -> None:
    """One path longer than the ceiling leaves the clause counting, because the ceiling is a bound on the sentence.

    The first candidate is measured like any other: a path that cannot be named within the ceiling is not named, and
    the subject says how many there are instead.
    """
    (tmp_path / "app.js").write_text("const x = 1;\n")
    (tmp_path / "package.json").write_text('{"dependencies": {"lodash": "1.0.0"}}')
    rel = "node_modules/" + "/".join("a" * 80 for _ in range(4)) + "/package.json"
    assert len(rel) > GAP_CEILING
    (tmp_path / rel).parent.mkdir(parents=True)
    (tmp_path / rel).write_text("{}")
    files = [SnapshotFile("app.js", "a" * 64, 12, "javascript"),
             SnapshotFile("package.json", "b" * 64, 37, "json"),
             SnapshotFile(rel, "c" * 64, 2, "json")]
    entry = plan_scan(_Registry(), files, tmp_path).capabilities[CAPABILITY["id"]]
    assert entry.state == "not_applicable", entry.state
    assert rel not in entry.reason, entry.reason
    assert "1 manifest was not read because it is in an excluded directory" in entry.reason, entry.reason
    assert len(entry.reason.split("the evidence is incomplete: ", 1)[1]) <= GAP_CEILING, entry.reason
