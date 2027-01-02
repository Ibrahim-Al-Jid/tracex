"""A tool's version is written once: in its record under ``catalog/tools/``.

The worker image, the Makefile's developer install, the CI jobs that install the analyzers and ``scripts/image_scan.sh``
all used to restate the versions and digests. A copy is how the tool a test ran and the tool the product shipped stop
being the same tool, and nothing notices: the suite stays green against a binary the image no longer installs.

``scripts/tool_pins.py`` renders those numbers out of the records into ``catalog/tools/tool-pins.env``, which the
consumers read. This test holds both halves of that: the committed file still matches the records, and no consumer has
started restating a number again.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RECORDS = ROOT / "catalog" / "tools"
CONSUMERS = (
    ROOT / "Makefile",
    ROOT / "backend" / "Dockerfile.worker",
    ROOT / ".github" / "workflows" / "ci.yml",
    ROOT / "scripts" / "image_scan.sh",
)


def test_the_committed_pins_match_the_records() -> None:
    finished = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "tool_pins.py"), "--check"], capture_output=True, text=True, check=False
    )
    assert finished.returncode == 0, finished.stderr


def test_semgrep_lock_tracks_the_catalogue_and_all_installers_use_it() -> None:
    version = json.loads((ROOT / "catalog/tools/semgrep.json").read_text())["version"]
    lock = (ROOT / "backend/analyzers.lock").read_text()
    assert f"semgrep=={version} " in lock
    for name in ("Makefile", ".github/workflows/ci.yml", "backend/Dockerfile.worker"):
        text = (ROOT / name).read_text()
        assert "--require-hashes" in text and "analyzers.lock" in text
        assert "semgrep==" not in text


def test_no_consumer_restates_a_pinned_version() -> None:
    records = [json.loads(path.read_text(encoding="utf-8")) for path in sorted(RECORDS.glob("*.json"))]
    # A record with a ``binary`` names an external tool the consumers download; the TraceX-authored checks carry a
    # ruleset version instead, and no consumer installs them.
    versions = {record["version"] for record in records if record.get("binary")}
    assert versions, "no record names a binary, so this test would pass without checking anything"
    offenders = [
        f"{path.relative_to(ROOT).as_posix()} names {version}"
        for path in CONSUMERS
        for version in versions
        if version in path.read_text(encoding="utf-8")
    ]
    assert offenders == [], f"a tool version is written outside its record: {offenders}"


def test_the_print_output_is_something_github_accepts_as_an_environment_file() -> None:
    """``--print`` goes to ``$GITHUB_ENV``, and GitHub rejects a file whose lines are not ``KEY=VALUE``.

    The committed file starts with a two-line header so a person opening it knows it is generated. Piping that header
    into the environment file failed every job that used it, which is how this test came to exist: the header is for the
    file, and ``--print`` emits only the assignments.
    """
    finished = subprocess.run([sys.executable, str(ROOT / "scripts" / "tool_pins.py"), "--print"],
                              capture_output=True, text=True, check=True)
    lines = [line for line in finished.stdout.splitlines() if line]
    assert lines, "no pins printed"
    assert all(re.fullmatch(r"[A-Z0-9_]+=\S+", line) for line in lines), finished.stdout
