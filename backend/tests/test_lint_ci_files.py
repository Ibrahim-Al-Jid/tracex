"""scripts/lint_ci_files.py catches the mistakes that left a workflow unable to run (invalid YAML, shell syntax)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("lint_ci_files", ROOT / "scripts" / "lint_ci_files.py")
assert spec and spec.loader
lint = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lint)


def _workflow(tmp_path: Path, text: str) -> Path:
    d = tmp_path / ".github" / "workflows"
    d.mkdir(parents=True)
    f = d / "w.yml"
    f.write_text(text, encoding="utf-8")
    return f


def test_the_repository_workflow_and_compose_file_are_clean() -> None:
    assert lint.main([]) == 0


def test_an_unquoted_colon_in_a_step_name_is_reported(tmp_path: Path) -> None:
    f = _workflow(tmp_path, "jobs:\n  a:\n    steps:\n      - name: Smoke (scripts/smoke.sh: liveness)\n        run: echo hi\n")
    assert any("mapping values are not allowed" in p for p in lint.check(f))
    f.write_text('jobs:\n  a:\n    steps:\n      - name: "Smoke (scripts/smoke.sh: liveness)"\n        run: echo hi\n', encoding="utf-8")
    assert lint.check(f) == []


def test_a_repeated_key_and_a_broken_run_block_are_reported_and_expressions_are_tolerated(tmp_path: Path) -> None:
    dup = _workflow(tmp_path, "jobs:\n  a:\n    steps: []\n  a:\n    steps: []\n")
    assert any("duplicate key 'a'" in p for p in lint.check(dup))
    dup.write_text("jobs:\n  a:\n    steps:\n      - run: if true; then echo ${{ github.sha }}\n", encoding="utf-8")
    assert any("jobs.a.steps[0]" in p for p in lint.check(dup))
    dup.write_text("jobs:\n  a:\n    steps:\n      - run: echo ${{ github.sha }} \"${{ env.X }}\"\n", encoding="utf-8")
    assert lint.check(dup) == []
