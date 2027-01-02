"""What the pipeline selects, executed rather than read: a push to main runs the backend and the frontend.

The selection is a Python block inside the workflow, and the workflow used to send a push to main down a branch that
selected nothing but the image build and the secret scan, on the argument that a merge had already been through the
pipeline on its pull request. A merge commit is not the head that was tested, and a direct push never had a pull
request, so main was the one place a change could land unverified. This runs the shipped block with the event set to a
push, so a selection that quietly stops naming an area fails here instead of on main.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
WORKFLOW = REPO / ".github" / "workflows" / "ci.yml"


def selected(event: str, files: tuple[str, ...] = ()) -> dict[str, str]:
    """The areas the workflow's own selection block writes for one event, or for one given list of changed files.

    ``files`` is handed to the block through ``AREA_FILES``, the seam the block reads before it reaches for a diff, so
    what a given change selects is the shipped code answering, not a copy of its rules kept here.
    """
    text = WORKFLOW.read_text(encoding="utf-8")
    block = re.search(r"python3 - <<'PYAREAS'\n(.*?)\n\s*PYAREAS", text, re.S)
    assert block is not None, "the selection block is not where this test reads it"
    with tempfile.TemporaryDirectory() as directory:
        out = Path(directory) / "areas"
        subprocess.run([sys.executable, "-c", textwrap.dedent(block.group(1))], check=True,
                       cwd=str(REPO), capture_output=True, text=True,
                       env={**os.environ, "EVENT": event, "BASE_REF": "", "GITHUB_OUTPUT": str(out),
                            "AREA_FILES": "\n".join(files)})
        written = out.read_text(encoding="utf-8")
    return dict(line.split("=", 1) for line in written.splitlines() if "=" in line)


def test_a_push_to_main_selects_the_backend_and_the_frontend() -> None:
    areas = selected("push")
    assert areas["backend"] == "true" and areas["frontend"] == "true"


def test_the_gate_main_is_held_to_needs_both_of_them() -> None:
    jobs = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]
    assert {"backend", "web"} <= set(jobs["ci-required"]["needs"])


def test_a_corpus_record_selects_the_jobs_that_compare_it() -> None:
    """Every record in the corpus directory is backend, because a job reads it and compares against it.

    The two corpus jobs gate on the backend area and compare their measured numbers to near-miss-baseline.json and
    owasp-python-baseline.json; test_catalog_promotion.py reads the promotion evidence and both baselines. Each file is
    under docs/, so classified by its own path alone an edit to one is a documentation change: the jobs that would have
    compared the edited file are skipped, and the number nobody has read yet is the number that lands. Asked of every
    file in the directory, not one of them, so a record added later is covered without this test being edited.
    """
    corpus = REPO / "docs" / "records" / "corpus"
    records = sorted(p.relative_to(REPO).as_posix() for p in corpus.iterdir() if p.is_file())
    assert records, "the corpus directory holds no records, so this test would assert nothing"
    for record in records:
        areas = selected("pull_request", (record,))
        assert areas["backend"] == "true", f"{record} does not schedule the backend jobs that read it"
        assert areas["frontend"] == "false", f"{record} schedules the web jobs, which read no corpus record"


def test_a_live_record_used_by_the_worker_selects_backend_and_image_checks() -> None:
    areas = selected("pull_request", ("docs/records/live-runs/proof.md",))
    assert areas["backend"] == areas["infra"] == "true"


def test_a_documentation_page_on_its_own_still_selects_only_the_documentation() -> None:
    """The corpus entry above is a directory, not the whole of docs: a page no job compares stays a docs change."""
    areas = selected("pull_request", ("docs/architecture.md",))
    assert areas["backend"] == "false" and areas["frontend"] == "false"


def test_the_coverage_page_selects_the_check_that_compares_it() -> None:
    """docs/security.md is backend, because the only job that runs generate_coverage_matrix.py --check gates on it.

    The page carries a block generated from the registry, and coverage-matrix compares the committed block with the
    registry. The page is under docs/, so classified by its own path an edit to it was a documentation change and the
    job that compares it was skipped - including a hand-edit of the generated block, which is the drift the check exists
    to catch. Asked of the shipped block, so this is the classifier answering rather than a copy of its rules.
    """
    areas = selected("pull_request", ("docs/security.md",))
    assert areas["backend"] == "true", "docs/security.md does not schedule the coverage check that compares it"
    assert areas["frontend"] == "false", "docs/security.md schedules the web jobs, which read no part of it"
