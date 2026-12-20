"""The static stage asks coverage one question: had anything anything to run on?

``_no_applicable_files`` decides whether the stage row is ``skipped`` with ``no_applicable_files`` or ``completed``.
The answer comes from applicability alone - a check with nothing to run on, or a declared skip - so the caller supplies
no per-tool read sets, and nothing a tool said about its reads can move the answer. A check with something to run on is
neither not_applicable nor a declared skip, whether its tool read the tree or said nothing about what it read.
"""

from __future__ import annotations

from types import SimpleNamespace

from tracex.core.snapshot import SnapshotFile
from tracex.engine.stages.static import _no_applicable_files

TERRAFORM_CHECK = {"id": "CAP-WK-039-tf-no-public-acl", "tool_id": "trivy", "rule_id": "trivy.tf-no-public-acl",
                   "weakness_id": "WK-039", "applicability": {}, "languages": ["terraform"]}
JAVASCRIPT_CHECK = {"id": "CAP-WK-001-express-session", "tool_id": "semgrep", "rule_id": "semgrep.express-session",
                    "weakness_id": "WK-001", "applicability": {}, "languages": ["javascript"]}
LOCKFILE_CHECK = {"id": "CAP-WK-003-lockfile-advisory", "tool_id": "osv-scanner", "rule_id": "osv.lockfile-advisory",
                  "weakness_id": "WK-003", "languages": ["terraform"],
                  "applicability": {"when_missing": {"state": "skipped", "reason": "no lockfile to read"}}}
PY_FILE = SnapshotFile("app.py", "a" * 64, 10, "python")
TF_FILE = SnapshotFile("main.tf", "b" * 64, 10, "terraform")


def _answer(capabilities: dict[str, dict], files: list[SnapshotFile], scanned: set[str]) -> bool:
    """The stage's question, asked the way the stage asks it: registry, snapshot, read set, plan, index."""
    return _no_applicable_files(SimpleNamespace(capabilities=capabilities), SimpleNamespace(files=files), scanned,
                                SimpleNamespace(capabilities={}), SimpleNamespace(external_modules=[]))


def test_a_tree_no_registered_check_can_run_on_reports_no_applicable_files() -> None:
    capabilities = {TERRAFORM_CHECK["id"]: TERRAFORM_CHECK, JAVASCRIPT_CHECK["id"]: JAVASCRIPT_CHECK}
    assert _answer(capabilities, [PY_FILE], set()) is True


def test_a_declared_skip_counts_as_nothing_to_run_on() -> None:
    assert _answer({LOCKFILE_CHECK["id"]: LOCKFILE_CHECK}, [PY_FILE], set()) is True


def test_a_check_with_a_file_to_run_on_is_not_no_applicable_files_even_when_its_tool_read_nothing() -> None:
    """The sharp case: a tool that read none of its eligible files is a skip, and it is not a declared one."""
    assert _answer({TERRAFORM_CHECK["id"]: TERRAFORM_CHECK}, [TF_FILE], set()) is False
    assert _answer({TERRAFORM_CHECK["id"]: TERRAFORM_CHECK}, [TF_FILE], {"main.tf"}) is False
