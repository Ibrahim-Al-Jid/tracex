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
import textwrap
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
WORKFLOW = REPO / ".github" / "workflows" / "ci.yml"


def selected(event: str) -> dict[str, str]:
    """The areas the workflow's own selection block writes for one event."""
    text = WORKFLOW.read_text(encoding="utf-8")
    block = re.search(r"python3 - <<'PYAREAS'\n(.*?)\n\s*PYAREAS", text, re.S)
    assert block is not None, "the selection block is not where this test reads it"
    out = REPO / "backend" / ".ci-areas"
    try:
        subprocess.run([sys.executable, "-c", textwrap.dedent(block.group(1))], check=True,
                       cwd=str(REPO), capture_output=True, text=True,
                       env={**os.environ, "EVENT": event, "BASE_REF": "", "GITHUB_OUTPUT": str(out)})
        written = out.read_text(encoding="utf-8")
    finally:
        out.unlink(missing_ok=True)
    return dict(line.split("=", 1) for line in written.splitlines() if "=" in line)


def test_a_push_to_main_selects_the_backend_and_the_frontend() -> None:
    areas = selected("push")
    assert areas["backend"] == "true" and areas["frontend"] == "true"


def test_the_gate_main_is_held_to_needs_both_of_them() -> None:
    jobs = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]
    assert {"backend", "web"} <= set(jobs["ci-required"]["needs"])
