"""The declarations a run carries into dispatch: a policy version, and a link between two artifact versions (P6.3).

The policy specialist assesses a statement - a statement from the project's own access policy, or a declared link
between two of its artifacts - and until this producer there was no such statement in the run at all: the Analysis Lead
can only route what it is given, and it was given tool observations. These tests prove the input exists and what it
carries: one entry per declaration, with the version and the digest a report can point back to, both endpoints and both
digests for a link, and nothing at all for a review whose scope declares nothing.

They also prove the limit of the change. The entries reach the dispatch and nothing else: no finding, no check, no agent
row, no model call. Routing them to AGT-004 and recording what it says is the wiring on top of this, in the Analysis
Lead and the specialist stage, and a test here that claimed a specialist had read a policy would be claiming work that
has not been done.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import SecretStr
from sqlalchemy import text
from tests.conftest import TOOL_ROOT
from tests.helpers import make_world
from tests.test_api_flow import NOW, env, setup_project, zip_bytes  # noqa: F401  (the shared PostgreSQL-backed fixture)
from tests.helpers import stub_side
from tracex.seam import agent_side

from tracex.agents.context import _fact as declaration_fact
from tracex.agents.context import build_context
from tracex.agents.profiles import load_profiles
from tracex.agents.runtime import RunModel
from tracex.agents.tasks import AgentTask, EvidenceItem
from tracex.core.limits import load_limits
from tracex.core.model_contracts import GenerationResponse
from tracex.core.settings import Settings
from tracex.deterministic.catalog import load_registry
from tracex.deterministic.dispatch.runner import ToolResult
from tracex.engine.run import Attempt, process_job
from tracex.engine.stages import specialist as specialist_stage
from tracex.engine.stages import static as static_stage
from tracex.infrastructure.jobs import leases
from tracex.modules.reviews import declared_observations as declared
from tracex.seam import SpecialistSeam
from tracex.worker.main import run_once

POLICY_LABEL = "security-policy.md"
POLICY_DIGEST = "a" * 64
LINK_LEFT_DIGEST = "b" * 64
LINK_RIGHT_DIGEST = "c" * 64


class _Limiter:
    """The scan rate limiter, which these tests are not about."""

    def check(self, action: str, key: str) -> None:
        return None


def _settings() -> Settings:
    return Settings(session_secret=SecretStr("s" * 40), analyzer_tool_root=TOOL_ROOT)


def _quiet_tool(*_args: object, **_kwargs: object) -> ToolResult:
    """An analyzer that read the tree and found nothing, so a run needs no installed tool."""
    return ToolResult("semgrep", "0.0.0-test", "ok", 1, 1, 0, scanned_paths=["app.py"])


def _policy_asset(c: Any, project_id: Any) -> Any:
    """The asset a policy hangs off, which no review scans: it holds a declaration, not code."""
    return c.execute(
        text("INSERT INTO assets(project_id,kind,identifier) VALUES (:p,'policy','security-policy') RETURNING id"),
        {"p": project_id}).scalar_one()


def _version(c: Any, *, project_id: Any, artifact_id: Any, digest: str, object_version: str = "v1") -> Any:
    return c.execute(
        text("INSERT INTO artifact_versions(project_id,artifact_id,object_key,object_version,digest,size_bytes) "
             "VALUES (:p,:a,:o,:o,:d,10) RETURNING id"),
        {"p": project_id, "a": artifact_id, "o": object_version, "d": digest}).scalar_one()


def _artifact(c: Any, *, project_id: Any, asset_id: Any, kind: str, label: str) -> Any:
    return c.execute(
        text("INSERT INTO artifacts(project_id,asset_id,kind,label) VALUES (:p,:a,:k,:l) RETURNING id"),
        {"p": project_id, "a": asset_id, "k": kind, "l": label}).scalar_one()


def _declare_policy(c: Any, *, project_id: Any, scope_id: Any, run_id: Any, digest: str = POLICY_DIGEST,
                    label: str = POLICY_LABEL) -> Any:
    """One declared policy on the run's scope, as the review service records it. Returns its version id."""
    artifact = _artifact(c, project_id=project_id, asset_id=_policy_asset(c, project_id), kind="policy", label=label)
    version = _version(c, project_id=project_id, artifact_id=artifact, digest=digest)
    c.execute(text("INSERT INTO scope_artifacts(project_id,run_id,scope_id,artifact_version_id,role) "
                   "VALUES (:p,:r,:s,:v,'declared')"),
              {"p": project_id, "r": run_id, "s": scope_id, "v": version})
    return version


def _declare_contract(c: Any, *, project_id: Any, asset_id: Any, scope_id: Any, run_id: Any) -> Any:
    """One declared contract on the scope: a declaration the policy specialist is not about."""
    artifact = _artifact(c, project_id=project_id, asset_id=asset_id, kind="openapi", label="contract.json")
    version = _version(c, project_id=project_id, artifact_id=artifact, digest="e" * 64)
    c.execute(text("INSERT INTO scope_artifacts(project_id,run_id,scope_id,artifact_version_id,role) "
                   "VALUES (:p,:r,:s,:v,'declared')"),
              {"p": project_id, "r": run_id, "s": scope_id, "v": version})
    return version


def _link(c: Any, *, project_id: Any, left: Any, right: Any, state: str = "unverified",
          reason: str | None = "no verification has been run for this pair") -> None:
    c.execute(
        text("INSERT INTO artifact_links(project_id,left_artifact_version_id,right_artifact_version_id,left_digest,"
             "right_digest,state,relation,reason) VALUES (:p,:l,:r,:ld,:rd,:st,'references',:re)"),
        {"p": project_id, "l": left, "r": right, "ld": LINK_LEFT_DIGEST, "rd": LINK_RIGHT_DIGEST, "st": state,
         "re": reason})


def _entries(engine: Any, world: dict[str, Any]) -> list[dict[str, Any]]:
    with engine.connect() as c:
        return declared.dispatch_entries(c, project_id=world["project_id"], scope_id=world["scope_id"])


# ---------- the producer ----------


def test_a_declared_policy_becomes_one_observation_carrying_its_version_and_digest(engine) -> None:  # type: ignore[no-untyped-def]
    """The statement the specialist is about: which version, which digest, and a reference that names that version."""
    world = make_world(engine, with_artifact_version=True)
    with engine.begin() as c:
        version = _declare_policy(c, project_id=world["project_id"], scope_id=world["scope_id"], run_id=world["run_id"])
    entries = _entries(engine, world)
    assert len(entries) == 1
    entry = entries[0]
    assert (entry["kind"], entry["rule_id"]) == (declared.DECLARED_POLICY, declared.RULE_POLICY)
    assert entry["ref"] == f"declared-policy:{version}" == declared.policy_ref(version)
    assert entry["payload"]["artifact_version_id"] == str(version)
    assert entry["payload"]["digest"] == POLICY_DIGEST and entry["payload"]["label"] == POLICY_LABEL
    assert entry["payload"]["size_bytes"] == 10 and entry["payload"]["kind"] == "policy"


def test_a_declaration_is_not_a_finding_and_carries_no_capability(engine) -> None:  # type: ignore[no-untyped-def]
    """No weakness, no capability and no locator: nothing may count a declaration as something the code does."""
    world = make_world(engine, with_artifact_version=True)
    with engine.begin() as c:
        _declare_policy(c, project_id=world["project_id"], scope_id=world["scope_id"], run_id=world["run_id"])
    entry = _entries(engine, world)[0]
    assert entry["weakness_id"] is None and entry["capability"] is None and entry["tool_id"] is None
    assert entry["locator"] == {} and entry["tool_run"] is None and entry["observation_id"] is None


def test_a_scope_that_declares_nothing_carries_no_entry(engine) -> None:  # type: ignore[no-untyped-def]
    """A review with nothing declared carries nothing: no entry is invented to fill the dispatch."""
    world = make_world(engine, with_artifact_version=True)
    assert _entries(engine, world) == []


def test_a_link_carries_both_endpoints_and_the_digest_declared_for_each(engine) -> None:  # type: ignore[no-untyped-def]
    """The pair is the statement: both versions and both digests, so the two sides can be checked against the rows."""
    world = make_world(engine, with_artifact_version=True)
    with engine.begin() as c:
        policy = _declare_policy(c, project_id=world["project_id"], scope_id=world["scope_id"], run_id=world["run_id"])
        contract = _declare_contract(c, project_id=world["project_id"], asset_id=world["asset_id"],
                                     scope_id=world["scope_id"], run_id=world["run_id"])
        _link(c, project_id=world["project_id"], left=policy, right=contract)
    entries = _entries(engine, world)
    links = [e for e in entries if e["kind"] == declared.DECLARED_LINK]
    assert len(links) == 1
    link = links[0]
    assert link["ref"] == f"declared-link:{policy}:{contract}" == declared.link_ref(policy, contract)
    assert link["payload"]["left"] == {"artifact_version_id": str(policy), "digest": LINK_LEFT_DIGEST,
                                       "label": POLICY_LABEL, "kind": "policy"}
    assert link["payload"]["right"] == {"artifact_version_id": str(contract), "digest": LINK_RIGHT_DIGEST,
                                        "label": "contract.json", "kind": "openapi"}
    assert (link["payload"]["relation"], link["payload"]["state"]) == ("references", "unverified")


def test_a_contract_is_not_carried_as_a_statement_of_its_own(engine) -> None:  # type: ignore[no-untyped-def]
    """P6.3 assesses a policy statement or a link: a contract's bytes are not read by this phase at all."""
    world = make_world(engine, with_artifact_version=True)
    with engine.begin() as c:
        _declare_contract(c, project_id=world["project_id"], asset_id=world["asset_id"], scope_id=world["scope_id"],
                          run_id=world["run_id"])
    assert _entries(engine, world) == []


def test_a_link_with_a_side_outside_the_scope_is_not_carried(engine) -> None:  # type: ignore[no-untyped-def]
    """A statement about an artifact this review did not analyse is not this review's to assess (ADR-057)."""
    world = make_world(engine, with_artifact_version=True)
    with engine.begin() as c:
        policy = _declare_policy(c, project_id=world["project_id"], scope_id=world["scope_id"], run_id=world["run_id"])
        elsewhere = _version(c, project_id=world["project_id"],
                             artifact_id=_artifact(c, project_id=world["project_id"], asset_id=world["asset_id"],
                                                   kind="openapi", label="other.json"), digest="f" * 64)
        _link(c, project_id=world["project_id"], left=policy, right=elsewhere)
    assert [e["kind"] for e in _entries(engine, world)] == [declared.DECLARED_POLICY]


def test_the_same_declaration_carries_the_same_reference_in_a_later_review(engine) -> None:  # type: ignore[no-untyped-def]
    """Stable across runs: the reference is built from the version's own id, so a report can point back at it."""
    world = make_world(engine, with_artifact_version=True, with_second_run=True)
    with engine.begin() as c:
        version = _declare_policy(c, project_id=world["project_id"], scope_id=world["scope_id"], run_id=world["run_id"])
        second_scope = c.execute(
            text("INSERT INTO run_scopes(project_id,run_id,asset_id) VALUES (:p,:r,:a) RETURNING id"),
            {"p": world["project_id"], "r": world["run2_id"], "a": world["asset_id"]}).scalar_one()
        # The same version on the second review's scope: one declaration, two reviews of it.
        c.execute(text("INSERT INTO scope_artifacts(project_id,run_id,scope_id,artifact_version_id,role) "
                       "VALUES (:p,:r,:s,:v,'declared')"),
                  {"p": world["project_id"], "r": world["run2_id"], "s": second_scope, "v": version})
    with engine.connect() as c:
        later = declared.dispatch_entries(c, project_id=world["project_id"], scope_id=second_scope)
    assert [entry["ref"] for entry in _entries(engine, world)] == [entry["ref"] for entry in later]
    assert later[0]["ref"] == f"declared-policy:{version}"


# ---------- the dispatch ----------


def _scan(env, key: str) -> tuple[Any, Any, Any, Any]:  # noqa: F811
    eng, store, login = env
    client, headers = login("a")
    pid, aid, _intent, _final = setup_project(client, headers, zip_bytes({"app.py": b"x = 1\n"}))
    created = client.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid},
                          headers={**headers, "Idempotency-Key": key})
    assert created.status_code == 202, created.text
    return eng, store, client, (pid, aid, created.json()["scan_id"])


def _scripted_seam(seen: list[Any]) -> SpecialistSeam:
    """A seam that answers every dispatch validly, and records what it was asked.

    It answers rather than refuses on purpose. Today nothing routes a declaration to a specialist, so these tests make
    no call at all; once the routing exists, the same tests must keep holding, and a seam that failed on being called
    would turn the routing landing into a failure in the tests of the input rather than a change in what they assert.
    """
    def dispatch(_rid: Any, _budget: Any) -> Any:
        async def generate(request: Any, _rid2: Any, _cancel: Any) -> Any:
            seen.append(request)
            agent = str(request.metadata.get("agent", ""))
            content = (json.dumps({"verdict": "uncertain", "rationale": "the shown evidence does not settle it"})
                       if agent in ("AGT-003", "AGT-004")
                       else json.dumps({"disposition": "candidates", "interpretations": []}))
            return GenerationResponse(provider="fake", model="m", content=content, status="completed",
                                      duration_seconds=0.0, charged_tokens=100, model_calls=1)
        return generate
    return SpecialistSeam(dispatch, RunModel("fake", "m"), share_code=True)


def _work(eng: Any, store: Any, seam: SpecialistSeam, monkeypatch: Any, dispatched: list[list[Any]]) -> str:
    """Run the claimed job and record the observation list the Analysis Lead was handed."""
    with eng.begin() as c:
        job = leases.claim_next(c, "w1", NOW, 60)
    real = agent_side().plan_tasks

    def capture(*args: Any, **kwargs: Any) -> Any:
        dispatched.append(list(args[3]))
        return real(*args, **kwargs)

    stub_side(monkeypatch, plan_tasks=capture)
    return process_job(Attempt(engine=eng, job=job, store=store, reg=load_registry(), limits=load_limits(),
                              tool_root=TOOL_ROOT, now=NOW, specialists=seam))


def _declared_on_the_scope(eng: Any, scan_id: Any, *, link: bool) -> dict[str, Any]:
    """Record a policy on the review's scope, and a link from it to the source when ``link`` is asked for."""
    with eng.begin() as c:
        row = c.execute(
            text("SELECT rr.id AS run_id, s.id AS scope_id, s.project_id, sa.artifact_version_id AS av_id "
                 "FROM review_runs rr JOIN run_scopes s ON s.run_id=rr.id AND s.project_id=rr.project_id "
                 "JOIN scope_artifacts sa ON sa.scope_id=s.id AND sa.role='source' WHERE rr.review_id=:r"),
            {"r": scan_id}).one()
        version = _declare_policy(c, project_id=row.project_id, scope_id=row.scope_id, run_id=row.run_id)
        if link:
            _link(c, project_id=row.project_id, left=version, right=row.av_id)
    return {"policy": version, "source": row.av_id, "scope_id": row.scope_id, "run_id": row.run_id}


def _project_of(c: Any, scope_id: Any) -> Any:
    return c.execute(text("SELECT project_id FROM run_scopes WHERE id=:s"), {"s": scope_id}).scalar_one()


def test_a_declared_policy_reaches_the_dispatch_input_of_a_real_run(env, monkeypatch) -> None:  # noqa: F811
    """The whole point: a run whose scope declares a policy hands that policy to the lead, before dispatch."""
    monkeypatch.setattr(static_stage, "run_registered_tool", _quiet_tool)
    eng, store, client, (pid, aid, scan_id) = _scan(env, "declared-dispatch-0001")
    ids = _declared_on_the_scope(eng, scan_id, link=False)
    dispatched: list[list[Any]] = []
    assert _work(eng, store, _scripted_seam([]), monkeypatch, dispatched) in ("completed", "partial")
    assert len(dispatched) == 1
    policies = [obs for obs in dispatched[0] if obs["kind"] == declared.DECLARED_POLICY]
    assert len(policies) == 1
    assert policies[0]["ref"] == f"declared-policy:{ids['policy']}"
    assert policies[0]["payload"]["artifact_version_id"] == str(ids["policy"])
    assert policies[0]["payload"]["digest"] == POLICY_DIGEST
    report = client.get(f"/v1/projects/{pid}/scans/{scan_id}/report")
    assert report.status_code == 200, report.text


def test_a_declared_link_reaches_the_dispatch_input_with_both_endpoints(env, monkeypatch) -> None:  # noqa: F811
    """A link is a statement too: the lead is handed the pair, each side with the digest declared for it."""
    monkeypatch.setattr(static_stage, "run_registered_tool", _quiet_tool)
    eng, store, _client, (pid, aid, scan_id) = _scan(env, "declared-dispatch-0002")
    ids = _declared_on_the_scope(eng, scan_id, link=True)
    dispatched: list[list[Any]] = []
    assert _work(eng, store, _scripted_seam([]), monkeypatch, dispatched) in ("completed", "partial")
    links = [obs for obs in dispatched[0] if obs["kind"] == declared.DECLARED_LINK]
    assert len(links) == 1
    payload = links[0]["payload"]
    assert links[0]["ref"] == f"declared-link:{ids['policy']}:{ids['source']}"
    assert (payload["left"]["artifact_version_id"], payload["left"]["digest"]) == (str(ids["policy"]),
                                                                                  LINK_LEFT_DIGEST)
    assert (payload["right"]["artifact_version_id"], payload["right"]["digest"]) == (str(ids["source"]),
                                                                                   LINK_RIGHT_DIGEST)


def test_a_run_with_nothing_declared_carries_no_declared_entry(env, monkeypatch) -> None:  # noqa: F811
    """Nothing is invented: a scope with no declaration hands the lead no declared entry at all."""
    monkeypatch.setattr(static_stage, "run_registered_tool", _quiet_tool)
    eng, store, _client, _ids = _scan(env, "declared-dispatch-0003")
    dispatched: list[list[Any]] = []
    assert _work(eng, store, _scripted_seam([]), monkeypatch, dispatched) in ("completed", "partial")
    assert dispatched and all(not str(obs["kind"]).startswith("declared_") for obs in dispatched[0])


def _claims_and_records(eng: Any, scan_id: Any, report: dict[str, Any]) -> tuple[list[str], bool, bool]:
    """What the report claims AGT-004 did, and what the run recorded for it.

    A claim is a coverage row saying the specialist did something other than skip; the record is the run's own rows -
    the agent row for the task, and the committed checkpoint the stage writes for a unit whose outcome it finished.
    """
    with eng.connect() as c:
        run_id = c.execute(text("SELECT id FROM review_runs WHERE review_id=:r"), {"r": scan_id}).scalar_one()
        rows = c.execute(text("SELECT state FROM agent_runs WHERE run_id=:r AND agent_id='AGT-004'"),
                         {"r": run_id}).all()
        units = c.execute(text("SELECT stage_id FROM run_checkpoints WHERE run_id=:r AND stage_id LIKE :u"),
                          {"r": run_id, "u": "%AGT-004%"}).all()
    claimed = [rec["check_id"] for rec in report["coverage"]["records"]
               if rec["check_id"] == "agent:AGT-004" and rec["state"] != "skipped"]
    ran = any(row.state != "skipped" for row in rows)
    return claimed, ran, bool(units)


def test_the_report_claims_no_policy_assessment_the_run_did_not_record(env, monkeypatch) -> None:  # noqa: F811
    """Nothing may say a specialist interpreted the declaration unless the run recorded that it did.

    The two sides are bound together in both directions. A coverage row that says AGT-004 ran is a claim, and it needs
    the run's own rows behind it - the agent row and the committed checkpoint for the unit - or the report is telling a
    reader about an assessment that was never recorded. The other way round, a run that did review the declaration may
    not be invisible in the report either. Today both sides are empty, which is the honest state: the input exists and
    nothing has been routed to it yet.
    """
    monkeypatch.setattr(static_stage, "run_registered_tool", _quiet_tool)
    eng, store, client, (pid, aid, scan_id) = _scan(env, "declared-dispatch-0004")
    ids = _declared_on_the_scope(eng, scan_id, link=False)
    prompts: list[Any] = []
    assert _work(eng, store, _scripted_seam(prompts), monkeypatch, []) in ("completed", "partial")
    report = client.get(f"/v1/projects/{pid}/scans/{scan_id}/report").json()
    claims, ran, recorded = _claims_and_records(eng, scan_id, report)
    assert not claims or (ran and recorded), "the report says AGT-004 assessed the declaration; the run recorded no such decision"
    assert not ran or bool(claims), "AGT-004 ran and the report does not say so"
    # The declaration is in the report's declared section, which is #398's read, and it is not a finding: nothing the
    # code does, and no line of it, is being claimed on its behalf.
    assert [item["digest"] for item in report["declared"]["items"]] == [POLICY_DIGEST]
    assert report["findings"] == []
    assert f"declared-policy:{ids['policy']}" not in str(report["coverage"])


def test_a_run_with_no_model_configured_still_publishes_its_declared_section(env, monkeypatch) -> None:  # noqa: F811
    """No dispatch, no entry - and the report still carries the declaration, which is #398's path and not this one."""
    eng, store, client, (pid, aid, scan_id) = _scan(env, "declared-dispatch-0005")
    with eng.begin() as c:
        row = c.execute(
            text("SELECT rr.id AS run_id, s.id AS scope_id FROM review_runs rr "
                 "JOIN run_scopes s ON s.run_id=rr.id AND s.project_id=rr.project_id WHERE rr.review_id=:r"),
            {"r": scan_id}).one()
        _declare_policy(c, project_id=_project_of(c, row.scope_id), scope_id=row.scope_id, run_id=row.run_id)
    monkeypatch.setattr(static_stage, "run_registered_tool", _quiet_tool)
    run_once(eng, _settings(), load_limits(), store, "w1", lambda: NOW)
    report = client.get(f"/v1/projects/{pid}/scans/{scan_id}/report")
    assert report.status_code == 200, report.text
    assert [item["digest"] for item in report.json()["declared"]["items"]] == [POLICY_DIGEST]


# ---------- the fact line a model is shown ----------


def _declaration_item() -> EvidenceItem:
    """One declaration as the agent side sees it: no weakness, no capability and no locator, exactly as produced."""
    return EvidenceItem(ref="E-0123456789ab", kind=declared.DECLARED_POLICY, rule_id=declared.RULE_POLICY,
                        weakness_id=None, capability_id=None, locator={},
                        payload={"ref": "declared-policy:abc", "digest": POLICY_DIGEST})


def test_a_declaration_is_named_by_its_kind_and_reference_and_never_by_a_path() -> None:
    """No path, no lines, nothing opened: a fabricated path would say the statement was found in a file it was not."""
    line = declaration_fact(_declaration_item())
    assert "file=" not in line and "lines=" not in line
    assert "declared-policy:abc" in line and declared.DECLARED_POLICY in line


def test_a_declaration_reaches_the_policy_reviewer_as_a_fact_and_no_source_is_opened(tmp_path: Any) -> None:
    """The reviewer's read is evidence only, so the declaration is a fact line: no span, no file, and it is included."""
    profile = load_profiles()["AGT-004"]
    task = AgentTask("t:AGT-004:source", "AGT-004", (_declaration_item(),), (), 1, 1)
    built = build_context(profile, task, root=tmp_path, files={}, index=None, weaknesses={}, max_file_bytes=1024,
                          share_code=False)
    assert "declared-policy:abc" in built.text
    assert "SOURCE-" not in built.text and "OMISSIONS" not in built.text
    assert built.included_refs == ("E-0123456789ab",)


def test_the_runtime_budget_adds_the_policy_allowance_once_and_moves_no_other_share(env, monkeypatch) -> None:  # noqa: F811
    """Two pots, one ceiling: the allowance is added once, and the shares the other agents are planned against do not move.

    The run's budget row is what the gateway enforces, so it carries the review's model budget plus the policy
    allowance. The specialists' and the reviewer's shares are cut from the review's model budget alone, which is what
    keeps a policy task from spending their calls and them from spending its allowance.
    """
    monkeypatch.setattr(static_stage, "run_registered_tool", _quiet_tool)
    eng, store, _client, _ids = _scan(env, "declared-budget-0001")
    planned: list[tuple[int, int]] = []
    real = agent_side().plan_tasks

    def capture(*args: Any, **kwargs: Any) -> Any:
        planned.append((kwargs["total_calls"], kwargs["total_tokens"]))
        return real(*args, **kwargs)

    stub_side(monkeypatch, plan_tasks=capture)
    with eng.begin() as c:
        job = leases.claim_next(c, "w1", NOW, 60)
    assert process_job(Attempt(engine=eng, job=job, store=store, reg=load_registry(), limits=load_limits(),
                              tool_root=TOOL_ROOT, now=NOW, specialists=_scripted_seam([]))) in ("completed", "partial")
    limits = load_limits()
    assert planned == [(limits.model_calls_per_review, limits.total_tokens_per_review)]
    with eng.connect() as c:
        row = c.execute(text("SELECT call_limit, token_limit FROM review_budgets WHERE run_id=:r"),
                        {"r": job.run_id}).one()
    assert (row.call_limit, row.token_limit) == (
        limits.model_calls_per_review + limits.policy_review_calls_per_review,
        limits.total_tokens_per_review + limits.policy_review_tokens_per_review)
