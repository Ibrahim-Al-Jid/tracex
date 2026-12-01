"""Version/licence manifest drift checks."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("version_manifest", ROOT / "scripts" / "version_manifest.py")
vm = importlib.util.module_from_spec(SPEC)  # type: ignore[arg-type]
SPEC.loader.exec_module(vm)  # type: ignore[union-attr]


def test_committed_manifest_is_consistent():
    assert vm.check() == []


def test_lock_drift_is_detected(tmp_path, monkeypatch):
    lock = tmp_path / "requirements.lock"
    lock.write_text(vm.LOCK.read_text().replace("httpx==", "httpx==9."))
    monkeypatch.setattr(vm, "LOCK", lock)
    assert any("requirements.lock" in e for e in vm.check())


def test_disallowed_licence_is_detected(tmp_path, monkeypatch):
    data = json.loads(vm.MANIFEST.read_text())
    data["python"]["httpx"]["license"] = "GPL-3.0-only"
    m = tmp_path / "m.json"
    m.write_text(json.dumps(data))
    monkeypatch.setattr(vm, "MANIFEST", m)
    assert any("httpx" in e and "not allowed" in e for e in vm.check())


def test_stale_exception_is_detected(tmp_path, monkeypatch):
    pol = json.loads(vm.POLICY.read_text())
    pol["reviewed_exceptions"]["python:not-a-dependency"] = "x"
    p = tmp_path / "p.json"
    p.write_text(json.dumps(pol))
    monkeypatch.setattr(vm, "POLICY", p)
    assert any("no longer matches" in e for e in vm.check())
