"""The committed OpenAPI contract must match the application. Regenerate with scripts/export_openapi.py."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

SPEC = importlib.util.spec_from_file_location("export_openapi", Path(__file__).parents[1] / "scripts" / "export_openapi.py")
mod = importlib.util.module_from_spec(SPEC)  # type: ignore[arg-type]
SPEC.loader.exec_module(mod)  # type: ignore[union-attr]


def test_contract_is_current():
    assert mod.TARGET.read_text() == mod.render()


def test_contract_documents_the_security_relevant_routes():
    spec = json.loads(mod.TARGET.read_text())
    for path in ("/api/auth/login", "/api/auth/callback", "/api/model-connections", "/api/projects/{project_id}/scans/{scan_id}/export"):
        assert path in spec["paths"]
    assert "secret_ref" not in json.dumps(spec)
