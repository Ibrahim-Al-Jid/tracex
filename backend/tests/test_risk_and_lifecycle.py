"""R1.2 C5 (rest): exploit signals (KEV, EPSS), owner override, cross-run finding states.

Policy, signal and lifecycle logic is tested as plain functions. The end-to-end cases run the real pipeline with the real
osv-scanner and the pinned snapshot (they skip without the tool, and fail in CI where it is installed).
"""
from __future__ import annotations

import importlib.util
import json
import shutil
import uuid

import pytest
from alembic import command
from pydantic import SecretStr
from sqlalchemy import create_engine, text
from tests.conftest import alembic_config
from tests.helpers import KeyedClient
from tests.test_dependency_scan import needs_tools
from tests.test_foundation_units import NOW
from tests.test_pipeline_e2e import TOOL_ROOT, _setup, _zip_dir

from tracex.api.app import create_app
from tracex.core.limits import load_limits, repo_root
from tracex.infrastructure.jobs import leases
from tracex.infrastructure.storage.objects import LocalObjectStore
from tracex.intelligence.tools.registry import load_registry
from tracex.modules.findings.lifecycle import Last, decide_missing, state_of
from tracex.modules.identity import sessions
from tracex.modules.reviews.pipeline import Attempt, process_job
from tracex.modules.risk import overrides, signals
from tracex.deterministic.adjudicate.risk import POLICY_VERSION, Override, assess
from tracex.modules.risk.signals import Signal
from tracex.security.session_policy import COOKIE_NAME, csrf_for, hash_token

REPO = repo_root()
WK = {"default_severity": "medium"}
KEV = Signal(kev=True, epss=0.9, cves=("CVE-1",), source="CISA KEV test, EPSS test")


def _sig(epss: float | None, kev: bool = False) -> Signal:
    return Signal(kev=kev, epss=epss, cves=("CVE-1",), source="test")


# ---- policy -----------------------------------------------------------------------------------------------------

def test_policy_version_is_3():
    assert POLICY_VERSION == "risk-policy-3"


def test_no_signal_changes_nothing():
    base = assess(WK, "validated", 1)
    assert (base.priority, base.severity) == ("P2", "medium")
    assert assess(WK, "validated", 1, None, None) == base


def test_kev_raises_to_p0_and_says_why():
    r = assess(WK, "validated", 1, KEV)
    assert r.priority == "P0" and "CISA KEV" in r.rationale and "raised from P2 to P0" in r.rationale
    assert r.severity == "medium"  # severity comes from the weakness record only


@pytest.mark.parametrize("epss,expected", [(0.05, "P2"), (0.1, "P2"), (0.49, "P2"), (0.5, "P1"), (0.99, "P1")])
def test_epss_bands_only_raise(epss, expected):
    assert assess(WK, "validated", 1, _sig(epss)).priority == expected


def test_a_signal_never_lowers_a_priority():
    crit = assess({"default_severity": "critical"}, "validated", 1, _sig(0.2))
    assert crit.priority == "P0" and "does not change P0" in crit.rationale


def test_triage_is_raised_by_a_signal_but_unknown_stays_triage():
    assert assess(WK, "needs_review", 1).priority == "triage"
    assert assess(WK, "needs_review", 1, _sig(0.6)).priority == "P1"
    assert assess({}, "validated", 1).priority == "triage"
    assert assess({}, "validated", 1, _sig(None)).priority == "triage"  # no EPSS value is unknown, not zero


def test_rejected_findings_are_not_escalated():
    assert assess(WK, "rejected", 1, KEV).priority == "excluded"


def test_override_replaces_priority_and_keeps_both_in_the_rationale():
    r = assess(WK, "validated", 1, KEV, Override("P3", "accepted risk, internal tool"))
    assert r.priority == "P3" and r.severity == "medium"
    assert "raised from P2 to P0" in r.rationale and "owner override from P0 to P3: accepted risk, internal tool" in r.rationale


def test_override_rejects_unknown_priority():
    with pytest.raises(ValueError):
        assess(WK, "validated", 1, None, Override("urgent", "because"))


# ---- signals ----------------------------------------------------------------------------------------------------

def _file(tmp_path, entries):
    p = tmp_path / "SIGNALS.json"
    p.write_text(json.dumps({"kev_catalog_version": "v1", "epss_date": "2026-01-01", "entries": entries}))
    return p


def test_lookup_takes_the_strongest_signal_over_aliases(tmp_path):
    p = _file(tmp_path, {"CVE-1": {"kev": False, "epss": 0.2}, "CVE-2": {"kev": False, "epss": 0.7}, "CVE-3": {"kev": True}})
    assert signals.lookup(["GHSA-x", "CVE-1", "CVE-2"], p) == Signal(False, 0.7, ("CVE-2",), "CISA KEV v1, EPSS 2026-01-01")
    s = signals.lookup(["CVE-1", "CVE-3"], p)
    assert s is not None and s.kev and s.cves == ("CVE-3",)


def test_lookup_without_a_known_cve_is_unknown(tmp_path):
    p = _file(tmp_path, {"CVE-1": {"kev": False, "epss": 0.2}})
    assert signals.lookup(["GHSA-only", "CVE-404"], p) is None and signals.lookup([], p) is None


def _script():
    spec = importlib.util.spec_from_file_location("exploit_signals", REPO / "scripts" / "exploit_signals.py")
    mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


def test_pinned_signals_cover_exactly_the_snapshot_cves_and_detect_tampering(tmp_path, monkeypatch):
    mod = _script()
    assert mod.verify() == []
    doc = json.loads(mod.OUT.read_text())
    first = sorted(doc["entries"])[0]
    doc["entries"][first]["kev"] = not doc["entries"][first]["kev"]
    tampered = tmp_path / "SIGNALS.json"
    tampered.write_text(json.dumps(doc))
    monkeypatch.setattr(mod, "OUT", tampered)
    assert any("digest" in e for e in mod.verify())
    del doc["entries"][first]
    doc["entries_sha256"] = mod.entries_digest(doc["entries"])
    tampered.write_text(json.dumps(doc))
    assert any("exactly the CVEs" in e for e in mod.verify())


def test_real_lodash_advisory_has_an_epss_signal():
    s = signals.lookup(["GHSA-35jh-r3h4-6jhm", "CVE-2021-23337"])
    assert s is not None and s.epss is not None and 0.0 < s.epss <= 1.0 and not s.kev


# ---- lifecycle (pure) --------------------------------------------------------------------------------------------

def _last(state="observed", path="package-lock.json", wk="WK-002"):
    return Last("f1", "fp", wk, state, "needs_review", path)


def test_state_of():
    assert state_of({}, "a") == "new"
    assert state_of({"a": _last()}, "a") == "persisting"
    assert state_of({"a": _last("not_observed")}, "a") == "reopened"


def test_missing_finding_is_not_observed_only_when_the_run_could_have_seen_it():
    assert decide_missing(_last(), {"package-lock.json"}, {"WK-002"}) == ("not_observed", None)
    verdict, why = decide_missing(_last(), {"other.json"}, {"WK-002"})
    assert verdict == "not_comparable" and "not read" in why
    verdict, why = decide_missing(_last(), {"package-lock.json"}, {"WK-001"})
    assert verdict == "not_comparable" and "WK-002" in why
    assert decide_missing(_last(path=None), set(), {"WK-002"})[0] == "not_comparable"


# ---- end to end -------------------------------------------------------------------------------------------------

POSITIVE = REPO / "engine/checks/CAP-WK-002-npm-lockfile/fixtures/positive"


def _variant(tmp_path, name, version=None, lockfile=True):
    d = tmp_path / name
    shutil.copytree(POSITIVE, d)
    if not lockfile:
        (d / "package-lock.json").unlink()
    elif version:
        for f in ("package-lock.json", "package.json"):
            (d / f).write_text((d / f).read_text().replace("4.17.20", version))
    return d


def _next_run(eng, w, store, fixture):
    """Another run on the same asset with a new artifact version, claimed and ready for process_job."""
    data = _zip_dir(fixture)
    key = f"projects/{w['project_id']}/artifacts/{uuid.uuid4().hex}.zip"
    so = store.put(key, data)
    with eng.begin() as c:
        attempt = c.execute(text("SELECT max(attempt)+1 FROM review_runs WHERE review_id=:r"), {"r": w["review_id"]}).scalar_one()
        run = c.execute(text("INSERT INTO review_runs(project_id,review_id,attempt) VALUES (:p,:r,:a) RETURNING id"),
                        {"p": w["project_id"], "r": w["review_id"], "a": attempt}).scalar_one()
        c.execute(text("INSERT INTO run_scopes(project_id,run_id,asset_id) VALUES (:p,:r,:a)"),
                  {"p": w["project_id"], "r": run, "a": w["asset_id"]})
        c.execute(text("INSERT INTO jobs(project_id,run_id,idempotency_key) VALUES (:p,:r,:k)"),
                  {"p": w["project_id"], "r": run, "k": "job-" + uuid.uuid4().hex[:12]})
        art = c.execute(text("INSERT INTO artifacts(project_id,asset_id,kind,label) VALUES (:p,:a,'zip','x') RETURNING id"),
                        {"p": w["project_id"], "a": w["asset_id"]}).scalar_one()
        c.execute(text("INSERT INTO artifact_versions(project_id,artifact_id,object_key,object_version,digest,size_bytes) "
                       "VALUES (:p,:a,:k,:v,:d,:s)"),
                  {"p": w["project_id"], "a": art, "k": key, "v": so.version, "d": so.digest, "s": so.size})
        job = leases.claim_next(c, "w1", NOW, 60)
    return job


def _process(eng, store, job):
    assert process_job(Attempt(
                           engine=eng,
                           job=job,
                           store=store,
                           reg=load_registry(),
                           limits=load_limits(),
                           tool_root=TOOL_ROOT,
                           now=NOW,
                       )) == "completed"


def _report_of(eng, job):
    with eng.connect() as c:
        body = c.execute(text("SELECT payload_ref FROM reports WHERE run_id=:r"), {"r": job.run_id}).scalar_one()
    return json.loads(body[len("inline:"):])


@needs_tools
def test_signals_raise_the_priority_of_a_dependency_finding_with_a_stated_reason(fresh_db_url, tmp_path):
    eng, w, store, job = _setup(fresh_db_url, tmp_path, POSITIVE)
    _process(eng, store, job)
    findings = {f["locator"]["advisory_id"]: f for f in _report_of(eng, job)["findings"]}
    assert set(findings) == {"GHSA-29mw-wpgm-hmr9", "GHSA-35jh-r3h4-6jhm", "GHSA-r5fr-rjxr-66jc", "GHSA-xxjr-mmjv-4gpg"}
    with eng.connect() as c:
        why = {r.fingerprint: r.rationale for r in c.execute(text(
            "SELECT f.fingerprint, a.rationale FROM risk_assessments a JOIN finding_occurrences o ON o.id=a.occurrence_id "
            "JOIN findings f ON f.id=o.finding_id"))}
        assert {a.policy_version for a in c.execute(text("SELECT policy_version FROM risk_assessments"))} == {"risk-policy-3"}
    raised = [f for f in findings.values() if f["priority"] != "triage"]
    assert raised, "lodash GHSA-35jh has an EPSS above 0.1 in the pinned data"
    assert all("EPSS" in why[f["fingerprint"]] and "raised from triage" in why[f["fingerprint"]] for f in raised)
    unsignalled = [f for f in findings.values() if f["priority"] == "triage"]
    assert all("raised" not in why[f["fingerprint"]] for f in unsignalled)  # no signal above a threshold: stays triage


@needs_tools
def test_kev_listing_makes_a_dependency_finding_p0(fresh_db_url, tmp_path, monkeypatch):
    mod = _script()
    doc = json.loads(mod.OUT.read_text())
    doc["entries"]["CVE-2021-23337"]["kev"] = True  # test data: pretend the lodash command injection is listed
    p = tmp_path / "SIGNALS.json"
    p.write_text(json.dumps(doc))
    monkeypatch.setattr(signals, "DEFAULT_PATH", p)
    eng, w, store, job = _setup(fresh_db_url, tmp_path / "r", POSITIVE)
    _process(eng, store, job)
    f = next(f for f in _report_of(eng, job)["findings"] if f["locator"]["advisory_id"] == "GHSA-35jh-r3h4-6jhm")
    assert f["priority"] == "P0" and f["validation_state"] == "needs_review" and f["confidence"] == "low"


@needs_tools
def test_owner_override_applies_to_the_next_run_and_can_be_removed(fresh_db_url, tmp_path):
    eng, w, store, job1 = _setup(fresh_db_url, tmp_path, POSITIVE)
    _process(eng, store, job1)
    target = next(f for f in _report_of(eng, job1)["findings"] if f["locator"]["advisory_id"] == "GHSA-xxjr-mmjv-4gpg")
    with eng.begin() as c:
        overrides.set_override(c, w["project_id"], uuid.UUID(target["finding_id"]), "P3", "dev-only helper, accepted", w["account_id"])
    job2 = _next_run(eng, w, store, POSITIVE)
    _process(eng, store, job2)
    again = {f["finding_id"]: f for f in _report_of(eng, job2)["findings"]}
    assert again[target["finding_id"]]["priority"] == "P3"
    assert all(f["priority"] != "P3" for fid, f in again.items() if fid != target["finding_id"])  # only that finding
    with eng.connect() as c:
        why = c.execute(text("SELECT a.rationale FROM risk_assessments a JOIN finding_occurrences o ON o.id=a.occurrence_id "
                             "WHERE o.run_id=:r AND o.finding_id=:f"), {"r": job2.run_id, "f": target["finding_id"]}).scalar_one()
        assert "owner override from triage to P3: dev-only helper, accepted" in why
        # the first run's stored assessment was not edited
        first = c.execute(text("SELECT a.priority FROM risk_assessments a JOIN finding_occurrences o ON o.id=a.occurrence_id "
                               "WHERE o.run_id=:r AND o.finding_id=:f"), {"r": job1.run_id, "f": target["finding_id"]}).scalar_one()
        assert first == "triage"
    with eng.begin() as c:
        overrides.set_override(c, w["project_id"], uuid.UUID(target["finding_id"]), None, "no longer needed", w["account_id"])
    job3 = _next_run(eng, w, store, POSITIVE)
    _process(eng, store, job3)
    assert {f["finding_id"]: f["priority"] for f in _report_of(eng, job3)["findings"]}[target["finding_id"]] == "triage"


@needs_tools
def test_finding_lifecycle_across_runs(fresh_db_url, tmp_path):
    eng, w, store, job1 = _setup(fresh_db_url, tmp_path, POSITIVE)
    _process(eng, store, job1)
    r1 = _report_of(eng, job1)
    assert {f["lifecycle"] for f in r1["findings"]} == {"new"}
    assert r1["comparison"]["previous_run_id"] is None and r1["comparison"]["new"] == 4

    job2 = _next_run(eng, w, store, POSITIVE)  # nothing changed
    _process(eng, store, job2)
    r2 = _report_of(eng, job2)
    assert {f["lifecycle"] for f in r2["findings"]} == {"persisting"}
    assert r2["comparison"]["persisting"] == 4 and r2["comparison"]["previous_run_id"] == str(job1.run_id)

    job3 = _next_run(eng, w, store, _variant(tmp_path, "nolock", lockfile=False))  # lockfile gone: cannot say anything
    _process(eng, store, job3)
    r3 = _report_of(eng, job3)
    assert r3["findings"] == [] and r3["comparison"]["not_observed"] == []
    assert len(r3["comparison"]["not_comparable"]) == 4 and "not read" in r3["comparison"]["not_comparable"][0]["reason"]
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM finding_occurrences WHERE run_id=:r"), {"r": job3.run_id}).scalar_one() == 0

    job4 = _next_run(eng, w, store, _variant(tmp_path, "patched", "4.18.1"))  # read, checked, and clean
    _process(eng, store, job4)
    r4 = _report_of(eng, job4)
    assert r4["findings"] == [] and len(r4["comparison"]["not_observed"]) == 4 and r4["comparison"]["not_comparable"] == []
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM finding_occurrences WHERE run_id=:r AND observation_state='not_observed'"),
                         {"r": job4.run_id}).scalar_one() == 4

    job5 = _next_run(eng, w, store, _variant(tmp_path, "again"))  # vulnerable again
    _process(eng, store, job5)
    r5 = _report_of(eng, job5)
    assert {f["lifecycle"] for f in r5["findings"]} == {"reopened"} and r5["comparison"]["reopened"] == 4
    # the same four findings throughout: identity did not change
    assert {f["fingerprint"] for f in r1["findings"]} == {f["fingerprint"] for f in r5["findings"]}

    job6 = _next_run(eng, w, store, _variant(tmp_path, "again2"))
    _process(eng, store, job6)
    assert {f["lifecycle"] for f in _report_of(eng, job6)["findings"]} == {"persisting"}


@needs_tools
def test_other_assets_do_not_share_history(fresh_db_url, tmp_path):
    eng, w, store, job1 = _setup(fresh_db_url, tmp_path, POSITIVE)
    _process(eng, store, job1)
    with eng.begin() as c:
        other_asset = c.execute(text("INSERT INTO assets(project_id,kind,identifier) VALUES (:p,'source','repo2') RETURNING id"),
                                {"p": w["project_id"]}).scalar_one()
    w2 = {**w, "asset_id": other_asset}
    job2 = _next_run(eng, w2, store, POSITIVE)
    _process(eng, store, job2)
    r2 = _report_of(eng, job2)
    assert {f["lifecycle"] for f in r2["findings"]} == {"new"} and r2["comparison"]["previous_run_id"] is None


# ---- API --------------------------------------------------------------------------------------------------------

ORIGIN = "https://localhost"
SECRET = "o" * 40


@pytest.fixture()
def api(fresh_db_url, tmp_path):
    command.upgrade(alembic_config(fresh_db_url), "head")
    eng = create_engine(fresh_db_url)
    app = create_app(eng, __import__("tracex.core.settings", fromlist=["Settings"]).Settings(
        session_secret=SecretStr(SECRET), allowed_origins=[ORIGIN], secret_store_dir=tmp_path / "sec",
        object_store_dir=tmp_path / "obj"), load_limits(), clock=lambda: NOW, store=LocalObjectStore(tmp_path / "obj"))

    def login(subject):
        with eng.begin() as c:
            acc = c.execute(text("INSERT INTO accounts(email) VALUES (:s || '@x.test') RETURNING id"), {"s": subject}).scalar_one()
            token = sessions.create_session(c, acc, NOW, 86400)
        client = KeyedClient(app, base_url=ORIGIN)
        client.cookies.set(COOKIE_NAME, token)
        return client, {"Origin": ORIGIN, "X-CSRF-Token": csrf_for(SECRET.encode(), hash_token(token))}, acc

    yield eng, login
    eng.dispose()


def _finding(eng, project_id):
    with eng.begin() as c:
        return c.execute(text("INSERT INTO findings(project_id,fingerprint_version,fingerprint,weakness_id) "
                              "VALUES (:p,2,:f,'WK-002') RETURNING id"), {"p": project_id, "f": uuid.uuid4().hex}).scalar_one()


def test_owner_sets_changes_and_removes_an_override(api):
    eng, login = api
    client, h, acc = login("owner")
    pid = client.post("/v1/projects", json={"name": "p"}, headers=h).json()["id"]
    fid = _finding(eng, pid)
    url = f"/v1/projects/{pid}/findings/{fid}/override"
    r = client.put(url, json={"priority": "P3", "reason": "accepted risk"}, headers=h)
    assert r.status_code == 200 and r.json() == {"finding_id": str(fid), "priority": "P3", "reason": "accepted risk",
                                                 "applies_from": "next_scan"}
    assert client.put(url, json={"priority": "excluded", "reason": "not shipped"}, headers=h).status_code == 200
    assert client.put(url, json={"priority": None, "reason": "no longer needed"}, headers=h).status_code == 200
    with eng.connect() as c:
        rows = c.execute(text("SELECT priority, reason, actor_id FROM finding_overrides ORDER BY created_at, id")).all()
        assert [r.priority for r in rows] == ["P3", "excluded", None] and {r.actor_id for r in rows} == {acc}
        assert overrides.current(c, uuid.UUID(pid), fid) is None
        events = [e[0] for e in c.execute(text("SELECT event_type FROM audit_events WHERE event_type LIKE 'finding.override%' "
                                               "ORDER BY occurred_at, id"))]
    assert events == ["finding.override", "finding.override", "finding.override_removed"]


def test_override_needs_a_valid_priority_and_a_reason(api):
    eng, login = api
    client, h, _ = login("owner")
    pid = client.post("/v1/projects", json={"name": "p"}, headers=h).json()["id"]
    url = f"/v1/projects/{pid}/findings/{_finding(eng, pid)}/override"
    assert client.put(url, json={"priority": "urgent", "reason": "because"}, headers=h).status_code == 422
    assert client.put(url, json={"priority": "P1", "reason": "x"}, headers=h).status_code == 422
    assert client.put(url, json={"priority": "P1"}, headers=h).status_code == 422
    assert client.put(url, json={"priority": "P1", "reason": "   "}, headers=h).status_code == 422
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM finding_overrides")).scalar_one() == 0


def test_override_is_not_available_across_projects_or_accounts(api):
    eng, login = api
    a, ha, _ = login("a")
    b, hb, _ = login("b")
    pa = a.post("/v1/projects", json={"name": "a"}, headers=ha).json()["id"]
    pb = b.post("/v1/projects", json={"name": "b"}, headers=hb).json()["id"]
    fa = _finding(eng, pa)
    body = {"priority": "P0", "reason": "attacker wants this"}
    assert b.put(f"/v1/projects/{pa}/findings/{fa}/override", json=body, headers=hb).status_code == 404  # not their project
    assert b.put(f"/v1/projects/{pb}/findings/{fa}/override", json=body, headers=hb).status_code == 404  # finding of another project
    assert b.put(f"/v1/projects/{pb}/findings/not-an-id/override", json=body, headers=hb).status_code == 404
    assert a.put(f"/v1/projects/{pa}/findings/{fa}/override", json=body).status_code in (401, 403)  # no CSRF header
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM finding_overrides")).scalar_one() == 0


def test_override_replay_with_the_same_key_writes_once(api):
    eng, login = api
    client, h, _ = login("owner")
    pid = client.post("/v1/projects", json={"name": "p"}, headers=h).json()["id"]
    url = f"/v1/projects/{pid}/findings/{_finding(eng, pid)}/override"
    hk = {**h, "Idempotency-Key": "override-key-0001"}
    body = {"priority": "P2", "reason": "triaged"}
    assert client.put(url, json=body, headers=hk).status_code == 200
    assert client.put(url, json=body, headers=hk).status_code == 200
    assert client.put(url, json={"priority": "P1", "reason": "triaged"}, headers=hk).status_code == 409  # key reuse, new payload
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM finding_overrides")).scalar_one() == 1
