"""Exposure escalation (ADR-036, risk-policy-3): the declaration, the policy, and what the pipeline records.

Blueprint 05 escalates one band for a validated finding on a confirmed exposed critical asset. Nothing in a repository
proves internet reachability, so code cannot confirm exposure: the asset owner declares it, the policy reads the
declaration, and the assessment keeps what it read. These tests run the real app, the real policy and the real pipeline
against PostgreSQL. Nothing here is mocked, and the policy tests assert the boundaries rather than the happy path alone.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from alembic import command
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine, text
from tests.conftest import alembic_config
from tests.test_api_flow import NOW, ORIGIN, SECRET
from tests.test_pipeline_e2e import TOOL_ROOT, _setup

from tracex.api.app import create_app
from tracex.core.limits import load_limits
from tracex.core.settings import Settings
from tracex.infrastructure.storage.objects import LocalObjectStore
from tracex.intelligence.tools.registry import load_registry
from tracex.modules.identity import sessions
from tracex.modules.reviews.pipeline import Attempt, process_job
from tracex.deterministic.adjudicate.risk import Override, assess
from tracex.security.session_policy import COOKIE_NAME, csrf_for, hash_token

WK = {"default_severity": "medium"}  # a medium weakness: P2 when validated
EXPOSED_CRITICAL = {"exposure": "internet", "criticality": "critical"}

#: A WK-014 fixture: its capability is still `implemented`, so the finding stays `needs_review`.
NEEDS_REVIEW_FIXTURE = Path(__file__).parent / "fixtures" / "pipeline" / "httponly"


# ---- the policy rule --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("base,expected", [("P3", "P2"), ("P2", "P1"), ("P1", "P0"), ("P0", "P0")])
def test_a_validated_finding_on_an_exposed_critical_asset_moves_one_band(base, expected):
    severity = {"P3": "low", "P2": "medium", "P1": "high", "P0": "critical"}[base]
    risk = assess({"default_severity": severity}, "validated", 1, **EXPOSED_CRITICAL)
    assert risk.priority == expected
    assert "escalated one band" in risk.rationale
    assert f"from {base}" in risk.rationale
    assert risk.severity == severity  # the severity the weakness record gave is preserved, never rewritten


@pytest.mark.parametrize("declaration", [
    {"exposure": "unknown", "criticality": "critical"},
    {"exposure": "internet", "criticality": "unknown"},
    {"exposure": "internal", "criticality": "critical"},
    {"exposure": "internet", "criticality": "high"},
    {"exposure": "internal", "criticality": "high"},
    {},
])
def test_anything_short_of_declared_internet_and_critical_changes_nothing(declaration):
    base = assess(WK, "validated", 1)
    assert assess(WK, "validated", 1, **declaration).priority == base.priority == "P2"


def test_unknown_exposure_says_so_instead_of_claiming_reachability():
    risk = assess(WK, "validated", 1)
    assert "exposure unknown" in risk.rationale and "not declared" in risk.rationale


def test_only_a_validated_finding_is_escalated():
    for state in ("needs_review", "candidate"):
        risk = assess(WK, state, 1, **EXPOSED_CRITICAL)
        assert risk.priority == "triage"
        assert "needs a validated finding" in risk.rationale
    assert assess(WK, "rejected", 1, **EXPOSED_CRITICAL).priority == "excluded"


def test_the_declaration_never_lowers_a_priority():
    """A declared internal asset is not a reason to go down: unknown reachability is not a downgrade either."""
    assert assess({"default_severity": "critical"}, "validated", 1, exposure="internal",
                  criticality="low").priority == "P0"


def test_kev_after_escalation_does_not_double_count_and_override_still_wins():
    from tracex.modules.risk.signals import Signal

    kev = Signal(kev=True, epss=None, cves=("CVE-1",), source="CISA KEV test")
    escalated = assess({"default_severity": "high"}, "validated", 1, kev, **EXPOSED_CRITICAL)
    assert escalated.priority == "P0" and escalated.rationale.count("escalated") == 1
    overridden = assess({"default_severity": "high"}, "validated", 1, None, Override("P3", "accepted risk"),
                        **EXPOSED_CRITICAL)
    assert overridden.priority == "P3" and "owner override from P0 to P3" in overridden.rationale


# ---- the declaration through the API ---------------------------------------------------------------------------

@pytest.fixture()
def api(fresh_db_url, tmp_path):  # type: ignore[no-untyped-def]
    command.upgrade(alembic_config(fresh_db_url), "head")
    eng = create_engine(fresh_db_url)
    store = LocalObjectStore(tmp_path / "obj")
    app = create_app(eng, Settings(session_secret=SecretStr(SECRET), allowed_origins=[ORIGIN],
                                  secret_store_dir=tmp_path / "sec"), load_limits(), clock=lambda: NOW, store=store)

    def login(subject: str) -> tuple[TestClient, dict[str, str]]:
        with eng.begin() as c:
            acc = c.execute(text("INSERT INTO accounts(email) VALUES (:s || '@x.test') RETURNING id"),
                            {"s": subject}).scalar_one()
            tok = sessions.create_session(c, acc, NOW, 3600)
        client = TestClient(app, base_url=ORIGIN)
        client.cookies.set(COOKIE_NAME, tok)
        return client, {"Origin": ORIGIN, "X-CSRF-Token": csrf_for(SECRET.encode(), hash_token(tok))}

    yield eng, login
    eng.dispose()


def _project_with_asset(client: TestClient, headers: dict[str, str]) -> tuple[str, str]:
    proj = client.post("/v1/projects", json={"name": "exposure"}, headers={**headers, "Idempotency-Key": "exposure-proj-1"})
    assert proj.status_code == 201, proj.text
    pid = proj.json()["id"]
    asset = client.post(f"/v1/projects/{pid}/assets", json={"identifier": "api"}, headers=headers)
    assert asset.status_code == 201, asset.text
    return pid, asset.json()["id"]


def test_an_asset_starts_undeclared_and_the_owner_declares_it(api):  # type: ignore[no-untyped-def]
    eng, login = api
    client, headers = login("owner")
    pid, aid = _project_with_asset(client, headers)
    listed = client.get(f"/v1/projects/{pid}/assets", headers=headers).json()["items"][0]
    assert (listed["exposure"], listed["criticality"]) == ("unknown", "unknown")  # nothing is claimed before the owner says so
    patch = client.patch(f"/v1/projects/{pid}/assets/{aid}", json=EXPOSED_CRITICAL,
                         headers={**headers, "Idempotency-Key": "declare-1"})
    assert patch.status_code == 200, patch.text
    assert patch.json() == {"id": aid, "identifier": "api", "kind": "source", "exposure": "internet",
                            "criticality": "critical"}
    with eng.connect() as c:
        row = c.execute(text("SELECT exposure, criticality FROM assets WHERE id=:a"), {"a": aid}).one()
        assert tuple(row) == ("internet", "critical")
        events = c.execute(text("SELECT count(*) FROM audit_events WHERE event_type='asset.declaration'")).scalar_one()
        assert events == 1


def test_a_repeated_declaration_replays_and_is_not_audited_twice(api):  # type: ignore[no-untyped-def]
    eng, login = api
    client, headers = login("owner")
    pid, aid = _project_with_asset(client, headers)
    first = client.patch(f"/v1/projects/{pid}/assets/{aid}", json={"exposure": "internal"},
                         headers={**headers, "Idempotency-Key": "declare-1"})
    again = client.patch(f"/v1/projects/{pid}/assets/{aid}", json={"exposure": "internal"},
                         headers={**headers, "Idempotency-Key": "declare-1"})
    assert first.status_code == again.status_code == 200 and first.json() == again.json()
    assert first.json()["exposure"] == "internal" and first.json()["criticality"] == "unknown"  # only what was sent moved
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM audit_events WHERE event_type='asset.declaration'")).scalar_one() == 1


@pytest.mark.parametrize("body", [{"exposure": "public"}, {"criticality": "urgent"}, {"exposure": "external"}])
def test_a_value_outside_the_enum_is_refused(api, body):  # type: ignore[no-untyped-def]
    _eng, login = api
    client, headers = login("owner")
    pid, aid = _project_with_asset(client, headers)
    r = client.patch(f"/v1/projects/{pid}/assets/{aid}", json=body, headers={**headers, "Idempotency-Key": "bad-value-1"})
    assert r.status_code == 422, r.text


def test_an_empty_declaration_is_refused(api):  # type: ignore[no-untyped-def]
    _eng, login = api
    client, headers = login("owner")
    pid, aid = _project_with_asset(client, headers)
    r = client.patch(f"/v1/projects/{pid}/assets/{aid}", json={}, headers={**headers, "Idempotency-Key": "empty-body-1"})
    assert r.status_code == 422, r.text


def test_another_account_cannot_declare_an_asset_it_does_not_own(api):  # type: ignore[no-untyped-def]
    _eng, login = api
    owner, owner_headers = login("owner")
    pid, aid = _project_with_asset(owner, owner_headers)
    other, other_headers = login("other")
    denied = other.patch(f"/v1/projects/{pid}/assets/{aid}", json=EXPOSED_CRITICAL,
                         headers={**other_headers, "Idempotency-Key": "declare-other-1"})
    missing = owner.patch(f"/v1/projects/{pid}/assets/{'0' * 8}-0000-0000-0000-{'0' * 12}",
                          json=EXPOSED_CRITICAL, headers={**owner_headers, "Idempotency-Key": "declare-missing-1"})
    assert denied.status_code == missing.status_code == 404
    # the same answer an object that never existed gets; only the per-request id differs
    strip = lambda r: {k: v for k, v in r.json().items() if k != "request_id"}  # noqa: E731
    assert strip(denied) == strip(missing)


# ---- what the pipeline does with it ----------------------------------------------------------------------------

def test_a_run_records_the_declaration_it_read_and_does_not_escalate_needs_review(fresh_db_url, tmp_path):
    """The declaration reaches the assessment, and a needs_review finding is not escalated by it (Blueprint 05)."""
    eng, w, store, job = _setup(fresh_db_url, tmp_path, NEEDS_REVIEW_FIXTURE)
    with eng.begin() as c:
        c.execute(text("UPDATE assets SET exposure='internet', criticality='critical' WHERE id=:a"),
                  {"a": w["asset_id"]})
    assert process_job(Attempt(
                           engine=eng,
                           job=job,
                           store=store,
                           reg=load_registry(),
                           limits=load_limits(),
                           tool_root=TOOL_ROOT,
                           now=NOW,
                       )) == "completed"
    with eng.connect() as c:
        rows = c.execute(text("SELECT policy_version, priority, exposure, asset_criticality, rationale "
                              "FROM risk_assessments")).all()
        report = json.loads(c.execute(text("SELECT payload_ref FROM reports")).scalar_one()[len("inline:"):])
    assert rows and {r.policy_version for r in rows} == {"risk-policy-3"}
    assert all((r.exposure, r.asset_criticality) == ("internet", "critical") for r in rows)
    assert all(r.priority == "triage" and "needs a validated finding" in r.rationale for r in rows)
    finding = report["findings"][0]
    assert (finding["exposure"], finding["asset_criticality"], finding["priority"]) == ("internet", "critical", "triage")
    assert any("declared exposure" in x for x in report["limitations"])


def test_an_undeclared_asset_records_unknown_and_claims_nothing(fresh_db_url, tmp_path):
    eng, _w, store, job = _setup(fresh_db_url, tmp_path, NEEDS_REVIEW_FIXTURE)
    assert process_job(Attempt(
                           engine=eng,
                           job=job,
                           store=store,
                           reg=load_registry(),
                           limits=load_limits(),
                           tool_root=TOOL_ROOT,
                           now=NOW,
                       )) == "completed"
    with eng.connect() as c:
        rows = c.execute(text("SELECT exposure, asset_criticality, rationale FROM risk_assessments")).all()
    assert rows and all((r.exposure, r.asset_criticality) == ("unknown", "unknown") for r in rows)
    # a needs_review finding is not escalated whatever the asset says, so the rationale names that gate first
    assert all("needs a validated finding" in r.rationale for r in rows)


def test_a_validated_finding_is_escalated_by_the_declared_exposure(fresh_db_url, tmp_path):
    """The other side of the same gate: once the capability behind a finding is `supported` and the finding is
    `validated`, the asset's declared exposure and criticality do escalate it, which is what the declaration is for."""
    eng, w, store, job = _setup(fresh_db_url, tmp_path, "positive")
    with eng.begin() as c:
        c.execute(text("UPDATE assets SET exposure='internet', criticality='critical' WHERE id=:a"),
                  {"a": w["asset_id"]})
    assert process_job(Attempt(
                           engine=eng,
                           job=job,
                           store=store,
                           reg=load_registry(),
                           limits=load_limits(),
                           tool_root=TOOL_ROOT,
                           now=NOW,
                       )) == "completed"
    with eng.connect() as c:
        rows = c.execute(text("SELECT priority, rationale FROM risk_assessments")).all()
    assert rows
    assert all(r.priority != "triage" for r in rows), rows
    assert any("declared" in r.rationale for r in rows)
