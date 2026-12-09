"""The generated seeded repository: one tree, built from the manifest, that the engine has to be right about.

The fixture suite proves one capability at a time, on a tree built to hold that capability's case and nothing else. That
is the right shape for a unit of proof and the wrong shape for the claim a support state makes, because a real tree is
not one check's fixture: it holds several problems at once, files that look like them and are not, and a project's own
manifests that every check reads. This module builds that tree from `catalog/seeded/manifest.json` so the tree and the
assertions cannot disagree: the manifest is the map, the checked-in files under `catalog/seeded/files/` are the content,
and the run reads the manifest to know what must be found, where, and what must stay quiet.

Deterministic and offline. The sources are files in this repository, the git identity and dates are fixed, and nothing is
fetched: the same manifest and sources give the same tree on any machine, which is what makes a dated record of a run
mean something later.

The tree is a real git repository, with history: a commit that lays the project down and a commit that introduces each
phase's problems, so a reader can see what the phase added. The scan reads the working tree and not the history, because
an upload has no history - gitleaks runs with `--no-git` for the same reason - so `archive()` zips the tree without
`.git`.
"""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import zipfile
from pathlib import Path
from typing import Any

from tracex.core.limits import repo_root

MANIFEST = Path("catalog") / "seeded" / "manifest.json"
SOURCES = Path("catalog") / "seeded" / "files"

#: Fixed so two builds of the same manifest are the same repository, history included.
GIT_ENV = {
    "GIT_AUTHOR_NAME": "TraceX seeded repository",
    "GIT_AUTHOR_EMAIL": "seeded@tracex.invalid",
    "GIT_COMMITTER_NAME": "TraceX seeded repository",
    "GIT_COMMITTER_EMAIL": "seeded@tracex.invalid",
    "GIT_AUTHOR_DATE": "2026-01-01T00:00:00+00:00",
    "GIT_COMMITTER_DATE": "2026-01-01T00:00:00+00:00",
}


class ManifestError(RuntimeError):
    """The manifest names something the tree cannot hold: a missing source, a phase out of order, a bad line span."""


def load(root: Path | None = None) -> dict[str, Any]:
    """The manifest, checked against the sources it names, so a broken row fails here and not inside a run."""
    root = root or repo_root()
    path = root / MANIFEST
    document = json.loads(path.read_text(encoding="utf-8"))
    phases = document.get("phases") or []
    if not phases:
        raise ManifestError(f"{MANIFEST}: no phases")
    seen: set[str] = set()
    for row in document.get("files", []):
        for key in ("path", "source", "kind", "phase"):
            if not row.get(key):
                raise ManifestError(f"{MANIFEST}: a row is missing {key}: {row}")
        if row["path"] in seen:
            raise ManifestError(f"{MANIFEST}: {row['path']} is listed twice")
        seen.add(row["path"])
        if row["kind"] not in ("problem", "clean"):
            raise ManifestError(f"{MANIFEST}: {row['path']} has kind {row['kind']!r}")
        if row["phase"] not in phases:
            raise ManifestError(f"{MANIFEST}: {row['path']} names phase {row['phase']!r}, which the phases list does not")
        source = root / SOURCES / row["source"]
        if not source.is_file():
            raise ManifestError(f"{MANIFEST}: {row['path']} names a source that is not there: {SOURCES / row['source']}")
        if row["kind"] == "problem":
            for key in ("capability_id", "weakness_id", "start_line", "end_line"):
                if key not in row:
                    raise ManifestError(f"{MANIFEST}: problem {row['path']} is missing {key}")
            lines = len(source.read_text(encoding="utf-8").splitlines())
            if not 1 <= row["start_line"] <= row["end_line"] <= lines:
                raise ManifestError(
                    f"{MANIFEST}: {row['path']} claims lines {row['start_line']}-{row['end_line']} of a {lines}-line source")
    return document


def rows_for(manifest: dict[str, Any], phase: str) -> list[dict[str, Any]]:
    """The rows a run at this phase covers: this phase's and every phase before it, in the manifest's order."""
    phases = manifest["phases"]
    if phase not in phases:
        raise ManifestError(f"unknown phase {phase!r}; the manifest has {', '.join(phases)}")
    upto = phases.index(phase)
    return [row for row in manifest["files"] if phases.index(row["phase"]) <= upto]


def build(manifest: dict[str, Any], phase: str, target: Path, root: Path | None = None) -> Path:
    """Write the repository for this phase at `target`, as a git repository with one commit per phase."""
    root = root or repo_root()
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True)
    all_phases = manifest["phases"]
    if phase not in all_phases:
        raise ManifestError(f"unknown phase {phase!r}; the manifest has {', '.join(all_phases)}")
    for index, name in enumerate(all_phases[: all_phases.index(phase) + 1]):
        for row in (r for r in manifest["files"] if r["phase"] == name):
            destination = target / row["path"]
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(root / SOURCES / row["source"], destination)
        _commit(target, f"{name}: {len([r for r in manifest['files'] if r['phase'] == name])} files", index)
    return target


def _commit(target: Path, message: str, index: int) -> None:
    env = {**os.environ, **GIT_ENV}
    if not (target / ".git").exists():
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=target, env=env, check=True, capture_output=True)
    subprocess.run(["git", "add", "-A"], cwd=target, env=env, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-q", "--allow-empty", "-m", message], cwd=target, env=env, check=True,
                   capture_output=True)


def archive(target: Path) -> bytes:
    """The tree as an upload: every file except `.git`, which a scan has no history to read anyway."""
    buffer = io.BytesIO()
    files = sorted(p for p in target.rglob("*") if p.is_file() and ".git" not in p.relative_to(target).parts)
    if not files:
        raise ManifestError(f"nothing to archive under {target}")
    with zipfile.ZipFile(buffer, "w") as z:
        for path in files:
            z.write(path, path.relative_to(target).as_posix())
    return buffer.getvalue()
