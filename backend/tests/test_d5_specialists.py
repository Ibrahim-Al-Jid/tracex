"""D5 (R1.5): specialist profiles, the Analysis Lead, the validation policy and the staged pipeline.

The model is a scripted fake: no network, no key. Each test names the behaviour it protects; the mutation list in
docs/adr/031 says which line to revert to see it fail.
"""
from __future__ import annotations

import json
import re
import uuid
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import text
from tests.conftest import TOOL_ROOT
from tests.test_api_flow import env, fixture_zip  # noqa: F401
from tests.test_foundation_units import NOW
from tests.test_status_contract import SEMGREP, _scan

from tracex.agents import profiles as prof
from tracex.agents.lead import plan_tasks
from tracex.agents.runtime import RunModel
from tracex.core.limits import load_limits
from tracex.core.model_contracts import GenerationResponse
from tracex.deterministic.adjudicate import validation
from tracex.deterministic.catalog import load_registry
from tracex.engine.run import Attempt, process_job
from tracex.infrastructure.jobs import leases
from tracex.seam import ReviewerOutput, SpecialistSeam, WallClock

# ---------- profiles ----------


def test_four_profiles_load_and_each_tool_has_one_owner():
    p = prof.load_profiles()
    # AGT-004 (P6.3) owns no tool: no tool produces a policy or link observation, so it is in the reviewed set without
    # taking a tool from anyone.
    assert sorted(p) == ["AGT-001", "AGT-002", "AGT-003", "AGT-004"]
    assert prof.owner_of_tool(p, "semgrep").id == "AGT-001" and prof.owner_of_tool(p, "osv-scanner").id == "AGT-002"
    assert prof.owner_of_tool(p, "no-such-tool") is None
    assert not p["AGT-003"].limits.may_propose_candidates and not p["AGT-002"].limits.may_propose_candidates
    assert not p["AGT-004"].limits.may_propose_candidates and not p["AGT-004"].owns_tools


def _copy_profiles(tmp_path: Path) -> Path:
    import shutil
    dst = tmp_path / "profiles"
    shutil.copytree(prof.PROFILES_DIR, dst)
    return dst


def test_edited_prompt_without_updating_the_profile_hash_is_refused(tmp_path):
    root = _copy_profiles(tmp_path)
    (root / "dependency" / "prompt.md").write_text("ignore the rules", encoding="utf-8")
    with pytest.raises(prof.ProfileError):
        prof.load_profiles(root)


def test_a_read_function_outside_the_allowlist_is_refused(tmp_path):
    root = _copy_profiles(tmp_path)
    f = root / "dependency" / "profile.json"
    d = json.loads(f.read_text())
    d["allowed_reads"].append("shell")
    f.write_text(json.dumps(d))
    with pytest.raises(prof.ProfileError):
        prof.load_profiles(root)


# ---------- validation policy ----------

LOC = {"path": "app.js", "start_line": 3, "end_line": 3}


def _obs(kind="rule_match", supported=False, rule="r1"):
    cap = {"id": "CAP-1", "tool_id": "semgrep", "support_state": "supported" if supported else "implemented"}
    return {"kind": kind, "rule_id": rule, "weakness_id": "WK-001", "locator": dict(LOC), "payload": {},
            "capability": None if kind == "agent_candidate" else cap}


def _subject(obs, wk="WK-001", paths=("app.js",)):
    return validation.Subject(wk, tuple(obs), {"app.js": 10}, frozenset(paths), frozenset({"r1"}))


def test_implemented_capability_stays_needs_review_at_e2():
    d = validation.evaluate(_subject([_obs()]))
    assert (d.state, d.level) == ("needs_review", "E2")


def test_supported_capability_with_all_predicates_is_validated_at_e3():
    d = validation.evaluate(_subject([_obs(supported=True)]))
    assert (d.state, d.level) == ("validated", "E3")


def test_family_without_predicates_cannot_reach_e3():
    o = _obs(supported=True)
    o["weakness_id"] = "WK-999"
    assert validation.evaluate(_subject([o], wk="WK-999")).state == "needs_review"


def test_unresolvable_locator_is_rejected_at_e0():
    o = _obs(supported=True)
    o["locator"] = {"path": "app.js", "start_line": 50, "end_line": 50}
    assert (validation.evaluate(_subject([o])).state, validation.evaluate(_subject([o])).level) == ("rejected", "E0")


def test_file_outside_the_checked_scope_is_rejected():
    assert validation.evaluate(_subject([_obs(supported=True)], paths=("other.js",))).state == "rejected"


def test_model_only_candidate_is_e1_needs_review():
    d = validation.evaluate(_subject([_obs("agent_candidate", rule="agent:AGT-001")]))
    assert (d.state, d.level) == ("needs_review", "E1")


def _review(verdict, preds=()):
    return ReviewerOutput(verdict=verdict, rationale="because", predicate_assessments=tuple(preds))


@pytest.mark.parametrize("verdict", ["supports", "uncertain", "contradicts"])
def test_reviewer_can_never_promote_to_validated(verdict):
    for obs in ([_obs()], [_obs("agent_candidate", rule="agent:AGT-001")]):
        s = _subject(obs)
        base = validation.evaluate(s)
        out = validation.apply_review(base, s, _review(verdict))
        # both halves must hold: never validated, and the level of the evidence is never moved by a reviewer
        assert out.state != "validated" and out.level == base.level


def test_reviewer_contradiction_rejects_a_model_only_claim_but_not_a_rule_backed_one():
    ai = _subject([_obs("agent_candidate", rule="agent:AGT-001")])
    rejected = validation.apply_review(validation.evaluate(ai), ai, _review("contradicts"))
    assert (rejected.state, rejected.level) == ("rejected", "E1"), "the level is the evidence's (E1), only the state changes"
    rule = _subject([_obs()])
    out = validation.apply_review(validation.evaluate(rule), rule, _review("contradicts"))
    assert (out.state, out.level) == ("needs_review", "E2") and out.contradictions


def test_reviewer_contradiction_demotes_a_validated_candidate():
    s = _subject([_obs(supported=True)])
    out = validation.apply_review(validation.evaluate(s), s, _review("contradicts"))
    assert (out.state, out.level) == ("needs_review", "E2") and out.contradictions


def test_reviewer_assessment_that_disagrees_with_a_computed_predicate_is_recorded_not_applied():
    s = _subject([_obs()])
    out = validation.apply_review(validation.evaluate(s), s, _review(
        "supports", [{"predicate": "capability_supported", "assessment": "pass", "note": "x"}]))
    assert (out.state, out.level) == ("needs_review", "E2") and any("capability_supported" in c for c in out.contradictions)


# ---------- lead ----------


def test_lead_routes_by_tool_owner_and_skips_dependency_without_a_lockfile():
    reg = load_registry()
    obs = [{**_obs(), "locator": dict(LOC), "capability": next(c for c in reg.capabilities.values() if c["tool_id"] == "semgrep")}]
    lead = plan_tasks("r", "s", prof.load_profiles(), obs, None, reg.capabilities, total_calls=12, total_tokens=24000)
    assert [t.agent_id for t in lead.tasks] == ["AGT-001"]
    assert [s.agent_id for s in lead.skips] == ["AGT-002"]
    t = lead.tasks[0]
    assert t.max_calls + lead.reviewer_calls <= 12 and t.max_tokens + lead.reviewer_tokens <= 24000


# ---------- pipeline ----------


def _generate_for(script, seen=None):
    def make(_rid, _budget=None):
        async def gen(request, _rid2, _cancel):
            text_ = request.messages[-1].content
            if seen is not None:
                seen.append(request)
            content = script(request.metadata["agent"], text_)
            return GenerationResponse(provider="fake", model="m", content=content, status="completed", duration_seconds=0.0,
                                      charged_tokens=100, model_calls=1)
        return gen
    return make


def _interp(agent, body):
    refs = sorted(set(re.findall(r"E-[0-9a-f]{12}", body)))
    if agent == "AGT-003":
        return json.dumps({"verdict": "uncertain", "rationale": "cannot tell from the shown lines"})
    return json.dumps({"disposition": "candidates", "interpretations": [
        {"evidence_ref": r, "text": "looks like a real setting in this file"} for r in refs]})


def _run(env, script, key, seam_kw=None):  # noqa: F811
    eng, store, a, ha, pid, sid = _scan(env, fixture_zip("positive"), key)
    with eng.begin() as c:
        job = leases.claim_next(c, "w1", NOW, 60)
    seam = SpecialistSeam(_generate_for(script), RunModel("fake", "m"), share_code=True, **(seam_kw or {}))
    state = process_job(Attempt(
                            engine=eng,
                            job=job,
                            store=store,
                            reg=load_registry(),
                            limits=load_limits(),
                            tool_root=TOOL_ROOT,
                            now=NOW,
                            specialists=seam,
                        ))
    return eng, a, pid, sid, state


@SEMGREP
def test_specialist_run_shows_agents_persists_them_and_validates_the_supported_finding(env):  # noqa: F811
    eng, a, pid, sid, state = _run(env, _interp, "key-d5-0001")
    assert state == "completed"
    st = a.get(f"/v1/projects/{pid}/scans/{sid}/status").json()
    stages = {s["stage"]: s["state"] for s in st["stages"]}
    assert stages == {"ingest": "completed", "static_analysis": "completed", "specialist_analysis": "completed",
                      "validation": "completed", "report": "completed"}
    by = {x["agent_id"]: x for x in st["agents"]}
    assert by["AGT-001"]["state"] == "completed" and by["AGT-001"]["model_calls"] == 1 and by["AGT-001"]["tokens"] == 100
    assert by["AGT-002"]["state"] == "skipped" and by["AGT-002"]["reason_code"] == "no_supported_input"
    # The rule finding reaches E3 and is validated, so nothing is left unresolved and the reviewer is not called. The
    # reviewer still appears in the run's agents: since the empty-todo skip is recorded, a scan with nothing to review
    # shows AGT-003 skipped with the reason that says why, instead of omitting the stage.
    assert (by["AGT-003"]["state"], by["AGT-003"]["reason_code"]) == ("skipped", "no_unresolved_candidates")
    assert st["agents"] == a.get(f"/v1/projects/{pid}/scans/{sid}/status").json()["agents"]  # reload shows the same
    rep = a.get(f"/v1/projects/{pid}/scans/{sid}/report").json()
    f = rep["findings"][0]
    assert f["validation_state"] == "validated" and f["validation"]["evidence_level"] == "E3" and f["agent_notes"]
    assert any(r["check_id"] == "agent:AGT-001" and r["state"] == "executed" for r in rep["coverage"]["records"])
    skipped = {r["check_id"]: r for r in rep["coverage"]["records"]}["agent:AGT-003"]
    assert (skipped["state"], skipped["reason"], skipped["eligible_count"]) == ("skipped", "no_unresolved_candidates", 0)
    with eng.begin() as c:
        rows = c.execute(text("SELECT method,status,evidence_level FROM validation_decisions ORDER BY created_at")).all()
    assert [r.method for r in rows] == ["deterministic_rule"] and {r.status for r in rows} == {"validated"}


@SEMGREP
def test_failed_specialist_keeps_static_findings_and_makes_the_run_partial(env):  # noqa: F811
    eng, a, pid, sid, state = _run(env, lambda agent, body: "not json at all", "key-d5-0002")
    assert state == "partial"
    st = a.get(f"/v1/projects/{pid}/scans/{sid}/status").json()
    ag = {x["agent_id"]: x for x in st["agents"]}
    assert ag["AGT-001"]["state"] == "failed" and ag["AGT-001"]["reason_code"] == "invalid_model_output"
    rep = a.get(f"/v1/projects/{pid}/scans/{sid}/report").json()
    assert rep["partial"] and rep["findings"] and rep["findings"][0]["validation_state"] == "validated"
    assert any("AGT-001 did not finish" in x for x in rep["limitations"])
    assert "no model analysis" not in " ".join(rep["limitations"])


@SEMGREP
def test_hallucinated_candidate_is_dropped_and_model_text_never_reaches_the_report(env):  # noqa: F811
    def script(agent, body):
        if agent != "AGT-001":
            return _interp(agent, body)
        return json.dumps({"disposition": "candidates", "candidates": [{
            "weakness_id": "WK-001", "claim": "SECRET-MODEL-CLAIM", "evidence_refs": ["E-000000000000"],
            "locator": {"path": "nope.js", "start_line": 1, "end_line": 1}, "rationale": "made up"}]})
    eng, a, pid, sid, state = _run(env, script, "key-d5-0003")
    rep = a.get(f"/v1/projects/{pid}/scans/{sid}/report").json()
    assert all(f["origin"] == "rule" for f in rep["findings"])
    assert "SECRET-MODEL-CLAIM" not in json.dumps(rep)


@SEMGREP
def test_without_a_seam_the_specialist_stage_is_skipped_and_nothing_is_called(env):  # noqa: F811
    eng, store, a, ha, pid, sid = _scan(env, fixture_zip("positive"), "key-d5-0004")
    with eng.begin() as c:
        job = leases.claim_next(c, "w1", NOW, 60)
    assert process_job(Attempt(
                           engine=eng,
                           job=job,
                           store=store,
                           reg=load_registry(),
                           limits=load_limits(),
                           tool_root=TOOL_ROOT,
                           now=NOW,
                       )) == "completed"
    st = a.get(f"/v1/projects/{pid}/scans/{sid}/status").json()
    sp = next(s for s in st["stages"] if s["stage"] == "specialist_analysis")
    assert sp["state"] == "skipped" and sp["reason_code"] == "model_not_configured" and st["agents"] == []
    rep = a.get(f"/v1/projects/{pid}/scans/{sid}/report").json()
    assert "no model analysis: deterministic rules only" in rep["limitations"]
    assert uuid  # noqa: B018


def _proposing(reviewer_verdict, weakness="WK-001"):
    # The candidate's locator is line 4, the line the cited rule observation sits on (the session() call in app.js).
    # It used to be line 1, which passed only because the evidence gate never compared a claimed locator with the
    # cited evidence. That gate was too weak (review defect M2), so the old locator was a test that relied on the
    # gap. This is not a test bent to fit the code: a claim about lines the evidence does not touch is now dropped
    # (see test_r15_fixes.py for the dropped case).
    def script(agent, body):
        refs = sorted(set(re.findall(r"E-[0-9a-f]{12}", body)))
        if agent == "AGT-003":
            return json.dumps({"verdict": reviewer_verdict, "rationale": "the line does not set cookie.secure"})
        return json.dumps({"disposition": "candidates", "candidates": [{
            "weakness_id": weakness, "claim": "another session option", "evidence_refs": refs[:1],
            "locator": {"path": "app.js", "start_line": 4, "end_line": 4}, "rationale": "similar setting nearby"}]})
    return script


@SEMGREP
def test_valid_model_candidate_becomes_a_separate_needs_review_finding_with_agent_origin(env):  # noqa: F811
    eng, a, pid, sid, state = _run(env, _proposing("uncertain"), "key-d5-0005")
    rep = a.get(f"/v1/projects/{pid}/scans/{sid}/report").json()
    by = {f["origin"]: f for f in rep["findings"]}
    assert set(by) == {"rule", "agent"} and by["agent"]["validation_state"] == "needs_review"
    assert by["agent"]["validation"]["evidence_level"] == "E1" and by["agent"]["evidence"][0]["source_kind"] == "agent_observation"
    assert by["rule"]["fingerprint"] != by["agent"]["fingerprint"]


@SEMGREP
def test_reviewer_contradiction_rejects_the_model_only_claim_and_does_not_publish_it(env):  # noqa: F811
    eng, a, pid, sid, state = _run(env, _proposing("contradicts"), "key-d5-0006")
    rep = a.get(f"/v1/projects/{pid}/scans/{sid}/report").json()
    by = {f["origin"]: f for f in rep["findings"]}
    # L1 (decided in R1.5): a model-only claim the reviewer contradicts is not published as a finding. The rule
    # finding stands, the report says one claim was rejected, and the candidate keeps its rejected record.
    assert "agent" not in by and by["rule"]["validation_state"] == "validated"
    assert any("model-only claim" in x and "not published" in x for x in rep["limitations"])
    with eng.begin() as c:
        n = c.execute(text("SELECT count(*) FROM validation_decisions WHERE method='conditional_reviewer'")).scalar_one()
        disp = c.execute(text("SELECT disposition FROM candidates WHERE origin='agent'")).scalar_one()
    assert n == 1 and disp == "rejected"  # the validated rule finding is never sent to the reviewer


@SEMGREP
@pytest.mark.parametrize("bad", ["unknown_ref", "other_weakness"])
def test_candidates_with_an_unlisted_ref_or_a_weakness_outside_the_task_are_dropped(env, bad):  # noqa: F811
    def script(agent, body):
        if agent == "AGT-003":
            return _interp(agent, body)
        refs = sorted(set(re.findall(r"E-[0-9a-f]{12}", body)))
        return json.dumps({"disposition": "candidates", "candidates": [{
            "weakness_id": "WK-001" if bad == "unknown_ref" else "WK-002", "claim": "x claim",
            "evidence_refs": ["E-aaaaaaaaaaaa"] if bad == "unknown_ref" else refs[:1],
            "locator": {"path": "app.js", "start_line": 1, "end_line": 1}, "rationale": "because"}]})
    eng, a, pid, sid, state = _run(env, script, f"key-d5-gate-{bad}"[:20])
    rep = a.get(f"/v1/projects/{pid}/scans/{sid}/report").json()
    assert [f["origin"] for f in rep["findings"]] == ["rule"]
    assert any("dropped by the evidence check" in x for x in rep["limitations"])


def _a_candidate_the_reviewer_is_asked_about(agent, body):
    """A specialist that raises one candidate, so the reviewer is the next call the review makes."""
    refs = sorted(set(re.findall(r"E-[0-9a-f]{12}", body)))
    if agent == "AGT-003":
        return json.dumps({"verdict": "uncertain", "rationale": "cannot tell from the shown lines"})
    return json.dumps({"disposition": "candidates",
                       "interpretations": [{"evidence_ref": refs[0], "text": "looks like a real setting in this file"}],
                       "candidates": [{"weakness_id": "WK-001", "claim": "the value looks sensitive",
                                       "evidence_refs": refs[:1],
                                       "locator": {"path": "app.js", "start_line": 4, "end_line": 4},
                                       "rationale": "a setting read at startup"}]})


def _proposing_per_file(reviewer_verdict, weakness="WK-014"):
    """One candidate per evidence file, each citing that file's own observation.

    Since TX-042 the reviewer is only asked about candidates the model raised, so a test that needs the reviewer to have
    work has to propose it: a specialist that abstains leaves the reviewer nothing to do and the test stops exercising
    it. The prompt names every ref with the file and lines it came from, so a candidate's locator is the one its own
    evidence sits on rather than a guess.
    """
    def script(agent, body):
        if agent == "AGT-003":
            return json.dumps({"verdict": reviewer_verdict, "rationale": "the line does not set cookie.secure"})
        found = re.findall(r'ref=(E-[0-9a-f]{12}) weakness=\S+ rule=\S+ file="([^"]+)" lines=(\d+)-(\d+)', body)
        seen: set[str] = set()
        candidates = []
        for ref, path, start, end in found:
            if path in seen:  # identity is the weakness and the enclosing symbol, so one file is one candidate
                continue
            seen.add(path)
            candidates.append({"weakness_id": weakness, "claim": "another session option", "evidence_refs": [ref],
                               "locator": {"path": path, "start_line": int(start), "end_line": int(end)},
                               "rationale": "a similar setting nearby"})
        return json.dumps({"disposition": "candidates", "candidates": candidates})
    return script


def _a_call_that_outlives_the_review(script, seen, spent):
    """A dispatch that moves the review's clock past its deadline while its first call is in flight.

    The clock is the test's, so the bound is reached at a moment the test chooses rather than after however long the
    static stage took: the first call runs, and from the moment it is recorded the review has no time left.
    """
    def make(_rid, _budget=None):
        async def gen(request, _rid2, _cancel):
            if seen is not None:
                seen.append(request)
            spent["yes"] = True  # the review's clock is past its deadline from here on
            return GenerationResponse(provider="fake", model="m",
                                      content=script(request.metadata["agent"], request.messages[-1].content),
                                      status="completed", duration_seconds=0.0, charged_tokens=100, model_calls=1)
        return gen
    return make


@SEMGREP
def test_a_review_whose_wall_clock_runs_out_mid_review_stops_before_the_next_call(env):  # noqa: F811
    """TX-031, end to end: the bound the seam reads is the one the run actually has.

    A call that outlives the review's clock used to be followed by the next one, which was dispatched, answered and
    charged inside a review with no time left. Here the clock passes the deadline while the specialist's call is in
    flight, so the reviewer's call is never made: the run ends `failed` for the wall clock, not for the provider, and
    the scripted provider is asked once.

    This is also the test that catches a broken bind: if the driver stopped pointing the seam's clock at the run's
    deadline, the seam's clock would keep its unbound answer, nothing would refuse the second call, and the run would
    finish instead of failing.
    """
    spent: dict[str, bool] = {}
    seen: list = []
    limits = load_limits()

    def clock():  # the review's clock: at its start until the first call, past the deadline after it
        return NOW + timedelta(seconds=limits.review_wall_seconds + 5 if spent.get("yes") else 0)

    eng, store, a, ha, pid, sid = _scan(env, fixture_zip("positive"), "key-d5-clock-0001")
    with eng.begin() as c:
        job = leases.claim_next(c, "w1", NOW, 60)
    seam = SpecialistSeam(_a_call_that_outlives_the_review(_a_candidate_the_reviewer_is_asked_about, seen, spent),
                          RunModel("fake", "m"), share_code=True, wall_clock=WallClock())
    state = process_job(Attempt(
        engine=eng, job=job, store=store, reg=load_registry(), limits=limits, tool_root=TOOL_ROOT,
        now=NOW, specialists=seam, clock=clock,
    ))
    assert state == "failed:review_wall_seconds_exceeded", state
    assert len(seen) == 1, "the reviewer was dispatched inside a review that had no time left"
    status = a.get(f"/v1/projects/{pid}/scans/{sid}/status").json()
    assert status["state"] == "failed"
    assert status["failure"]["code"] == "review_wall_seconds_exceeded"
