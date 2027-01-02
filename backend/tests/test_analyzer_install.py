"""Verify the actual Make recipe with local fixtures only. No tool is downloaded or installed."""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("bad", [None, "osv-scanner", "gitleaks.tar.gz", "trivy.tar.gz"])
@pytest.mark.skipif(os.name == "nt", reason="requires Linux make and sha256sum")
def test_verify_analyzers_fails_on_each_bad_digest(tmp_path: Path, bad: str | None) -> None:
    cache = tmp_path / "cache"
    cache.mkdir()
    pins = []
    for name, pin in [("osv-scanner", "OSV_SCANNER"), ("gitleaks.tar.gz", "GITLEAKS"), ("trivy.tar.gz", "TRIVY")]:
        content = name.encode()
        pins.append(f"{pin}_SHA256={hashlib.sha256(content).hexdigest()}")
        (cache / name).write_bytes(b"stale" if bad == name else content)
    make = shutil.which("make")
    assert make and shutil.which("sha256sum"), "Linux build tooling is required"
    result = subprocess.run([make, "verify-analyzers", f"ANALYZER_DL={cache}", *pins], cwd=ROOT,
                            capture_output=True, text=True, check=False)
    assert (result.returncode == 0) == (bad is None), result.stdout + result.stderr
    if bad:
        assert f"{bad}: FAILED" in result.stdout
