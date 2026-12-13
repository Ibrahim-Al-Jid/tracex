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


def test_the_manifest_reads_the_analyzer_versions_from_their_records(monkeypatch):
    """The manifest used to scrape the workflow, so it read a copy of the pins and not the pins.

    The records are the source every installer reads now, and the manifest has to read the same one: a record whose
    version moved has to move the manifest's, or the two disagree and nothing notices until someone opens the workflow
    looking for a number that is no longer written there.
    """
    record = json.loads((vm.TOOL_RECORDS / "gitleaks.json").read_text(encoding="utf-8"))
    assert vm.ci_tool_pins()["gitleaks"] == record["version"]

    monkeypatch.setitem(vm.ci_tool_pins.__globals__, "TOOL_RECORDS", vm.TOOL_RECORDS)
    moved = dict(record, version="0.0.1")
    original = vm.TOOL_RECORDS / "gitleaks.json"
    text = original.read_text(encoding="utf-8")
    try:
        original.write_text(json.dumps(moved), encoding="utf-8")
        assert vm.ci_tool_pins()["gitleaks"] == "0.0.1"
    finally:
        original.write_text(text, encoding="utf-8")
