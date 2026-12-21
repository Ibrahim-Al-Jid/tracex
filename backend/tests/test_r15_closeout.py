"""R1.5 close-out proofs: the tests the review round listed as missing (H8, M1, M6, L1 to L6, and the stop-request decision).

Every test here was proved by removing the behaviour it protects and watching it fail; the mutation sits in each
test's docstring and in docs/adr/031 and 032. The model is a scripted fake, no network, no key.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from sqlalchemy import text
from tests.conftest import TOOL_ROOT, run_attempt
from tests.test_api_flow import env, fixture_zip, zip_bytes  # noqa: F401
from tests.test_d5_specialists import _generate_for, _interp, _proposing, _proposing_per_file
from tests.test_foundation_units import NOW
from tests.test_status_contract import SEMGREP, _scan

from tracex.agents.runtime import RunModel
from tracex.core.limits import load_limits
from tracex.core.model_contracts import GATEWAY_ERROR_MESSAGES, OUTAGE_CODES
from tracex.core.stop import StopSignal
from tracex.deterministic.catalog import load_registry
from tracex.engine import run as pipeline
from tracex.engine.run import Attempt, process_job
from tracex.infrastructure.jobs import leases
from tracex.seam import SpecialistSeam

CANARY = "TXCANARY-model-echo-9271"


def _positive_with(extra_line: str = "") -> bytes:
    """The positive fixture with one extra trailing line, so line numbers the fixture's finding sits on do not move.

    One file, read by path: the express-session check's own app.js, which is what the old rules/configuration copy held.
    Its fixture folder also carries variable.js, and a second file would add a finding these tests do not count.
    """
    f = (Path(__file__).resolve().parents[2] / "catalog" / "checks" / "CAP-WK-001-express-session"
         / "fixtures" / "positive" / "app.js")
    files = {f.name: f.read_bytes()}
    if extra_line:
        files["app.js"] += (extra_line + "\n").encode()
    return zip_bytes(files)


def _run_zip(env, data, script, key, *, seam_kw=None, seen=None):  # noqa: F811
    eng, store, a, ha, pid, sid = _scan(env, data, key)
    with eng.begin() as c:
        job = leases.claim_next(c, "w1", NOW, 60)
    seam = SpecialistSeam(_generate_for(script, seen), RunModel("fake", "m"), share_code=True, **(seam_kw or {}))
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
def test_h8_model_authored_text_is_scrubbed_in_the_stored_report_status_and_export(env):  # noqa: F811
    """Mutation: ``runtime.scrub_output`` returns its argument unchanged -> the canary reaches report, status and export.

    The canary sits in the source the model is shown (a trailing comment). The request builder already redacts it on the
    way in, so the scripted model echoes it back anyway, as a model that remembers or invents it could: in a candidate
    claim and rationale, an interpretation and the reviewer's rationale and limitations, every kind of model-authored text.
    """
    seen: list = []

    def script(agent, body):
        refs = sorted(set(re.findall(r"E-[0-9a-f]{12}", body)))
        if agent == "AGT-003":
            return json.dumps({"verdict": "uncertain", "rationale": f"seen {CANARY} in the file",
                               "limitations": [f"note {CANARY}"]})
        return json.dumps({"disposition": "candidates",
                           "interpretations": [{"evidence_ref": refs[0], "text": f"interp {CANARY}"}],
                           "candidates": [{"weakness_id": "WK-001", "claim": f"claim {CANARY}", "evidence_refs": refs[:1],
                                           "locator": {"path": "app.js", "start_line": 4, "end_line": 4},
                                           "rationale": f"why {CANARY}"}]})

    eng, a, pid, sid, state = _run_zip(env, _positive_with(f"// {CANARY}"), script, "key-co-h8", seen=seen)
    assert state in ("completed", "partial")
    sent = "\n".join(m.content for req in seen for m in req.messages)
    assert "session(" in sent, "the source was shown to the model (share_code is on)"
    assert CANARY not in sent, "the request builder redacted the planted value on the way in; the echo below is the second layer"
    rep = a.get(f"/v1/projects/{pid}/scans/{sid}/report")
    st = a.get(f"/v1/projects/{pid}/scans/{sid}/status")
    ex = a.get(f"/v1/projects/{pid}/scans/{sid}/export")
    assert rep.status_code == st.status_code == ex.status_code == 200
    body = rep.json()
    assert any(f["origin"] == "agent" for f in body["findings"]) and any(f["agent_notes"] for f in body["findings"]), \
        "the model text was published, so the absence of the canary is the scrub and not an empty report"
    for name, resp in (("report", rep), ("status", st), ("export", ex)):
        assert CANARY not in resp.text, name
    with eng.connect() as c:
        stored = c.execute(text("SELECT payload_ref FROM reports")).scalar_one()
        rows = c.execute(text("SELECT row_to_json(o)::text FROM observations o WHERE kind='agent_candidate'")).scalars().all()
        decisions = c.execute(text("SELECT rationale FROM validation_decisions")).scalars().all()
    assert CANARY not in stored and rows and not [r for r in rows if CANARY in r]
    assert not [d for d in decisions if CANARY in d]


# ---------- sandbox-backed pipeline tests ----------

from collections import Counter  # noqa: E402

from tests.test_d6_recovery import NEEDS_TOOLS, Crash, _reclaim  # noqa: E402
from tests.test_pipeline_e2e import _setup  # noqa: E402

#: A fixture whose only finding is WK-014 (httpOnly: false). That capability is still `implemented`, so
#: the finding stays `needs_review` and the reviewer paths below keep a candidate to work on.
HTTPONLY_FIXTURE = Path(__file__).parent / "fixtures" / "pipeline" / "httponly"

from tracex.core.model_contracts import GenerationResponse  # noqa: E402
from tracex.engine import checkpoints  # noqa: E402
from tracex.engine.stages import validation as validation_stage  # noqa: E402
from tracex.engine.stages.validation import validate  # noqa: E402


def _two_files(tmp_path: Path) -> Path:
    """Two copies of the WK-014 fixture under different paths: two rule clusters, so the reviewer has two units.

    WK-014's capability is still `implemented`, so its findings stay `needs_review` and the reviewer loop has work. Two
    copies of the WK-001 fixture used to do this, until CAP-WK-001 was promoted to `supported` and both of its findings
    started validating before the reviewer ran.
    """
    d = Path(__file__).resolve().parent / "fixtures" / "pipeline" / "httponly"
    out = tmp_path / "two"
    out.mkdir()
    (out / "app.js").write_bytes((d / "app.js").read_bytes())
    # The second copy is wrapped in a named function on purpose: identity is weakness plus enclosing symbol, so two
    # byte-identical files at the top level are one candidate, not two.
    (out / "other.js").write_text(
        "const express = require('express');\n"
        "const session = require('express-session');\n"
        "function otherApp() {\n"
        "  const app = express();\n"
        "  app.use(session({ secret: 'k', cookie: { secure: true, httpOnly: false } }));\n"
        "  return app;\n"
        "}\n"
        "module.exports = otherApp;\n")
    return out


def _seam(script, calls: Counter, *, raise_for=None, share_code=True, after_call=None):
    def make(_rid, _budget):
        async def gen(request, _rid2, _cancel):
            agent = request.metadata["agent"]
            calls[agent] += 1
            if raise_for == agent:
                raise RuntimeError("untyped failure from the model path")
            out = GenerationResponse(provider="fake", model="m", content=script(agent, request.messages[-1].content),
                                     status="completed", duration_seconds=0.0, charged_tokens=100, model_calls=1)
            if after_call is not None:
                after_call()
            return out
        return gen
    return SpecialistSeam(make, RunModel("fake", "m"), share_code=share_code)


def _run(eng, job, store, seam, stop=None):
    return process_job(run_attempt(eng, job, store, specialists=seam, stop=stop))


class _StopAfter(StopSignal):
    """A stop that lands after a chosen number of model dispatches.

    Production delivers a stop as a row, and the worker's heartbeat turns that row into this signal; the stages read
    ``stopped`` before each specialist task and before each reviewer unit. These tests used to patch the per-poll row
    read the stages no longer make, so the stop was invisible and the run completed instead. Counting dispatches is
    what the old helper's number meant: one dispatch per check, in the order the loop makes them.
    """

    def __init__(self, allowed: int) -> None:
        super().__init__()
        self._allowed = allowed
        self._dispatched = 0
        if allowed <= 0:
            self.stop()

    def dispatched(self) -> None:
        """Called after each model call the seam makes: the stop lands before the next check."""
        self._dispatched += 1
        if self._dispatched >= self._allowed:
            self.stop()


def _stop_after(allowed: int) -> _StopAfter:
    """The stop, from the (allowed+1)th check on."""
    return _StopAfter(allowed)


def _agent_rows(eng):
    with eng.connect() as c:
        return c.execute(text("SELECT agent_id, unit_id, state, reason FROM agent_runs ORDER BY agent_id, unit_id, attempt")).all()


def _count(eng, table):
    with eng.connect() as c:
        return c.execute(text(f"SELECT count(*) FROM {table}")).scalar_one()  # noqa: S608 - fixed table names


@NEEDS_TOOLS
def test_l4_the_reviewer_row_is_cancelled_not_completed_when_a_stop_breaks_before_any_call(fresh_db_url, tmp_path, monkeypatch):
    """Mutation: in analysis._review, ``state, reason = "cancelled", None`` -> ``"failed", "internal_error"``
    (or "completed"): the reviewer's row no longer says cancelled."""
    eng, w, store, job = _setup(fresh_db_url, tmp_path, HTTPONLY_FIXTURE)
    calls: Counter = Counter()
    stop = _stop_after(1)  # the specialist task runs; the reviewer's first unit sees the stop
    # A candidate the model raised: since TX-042 a rule-origin one never reaches the reviewer, so an abstaining world
    # would leave the loop at the empty-todo return instead of inside it.
    assert _run(eng, job, store, _seam(_proposing("uncertain", weakness="WK-014"), calls, after_call=stop.dispatched),
                stop=stop) == "cancelled"
    assert calls["AGT-001"] == 1 and calls["AGT-003"] == 0, "the stop broke the loop before any reviewer call"
    reviewer = [r for r in _agent_rows(eng) if r.agent_id == "AGT-003"]
    assert [(r.state, r.reason) for r in reviewer] == [("cancelled", None)]
    assert _count(eng, "reports") == 0


@NEEDS_TOOLS
def test_stop_after_some_reviews_cancels_the_run_and_never_reports_the_reviewer_as_executed(fresh_db_url, tmp_path, monkeypatch):
    """The stop-request decision (ADR-032): a stop that breaks the reviewer loop after some reviews ends the run
    cancelled with no report, keeps the committed reviews, closes the reviewer row cancelled, and the reviewer's own
    coverage record says it did not finish: state failed, reason cancelled, 1 of 2 reviewed. It is never "executed".

    Mutation: delete the ``if cancelled: cov_state, cov_reason = "failed", R_CANCELLED`` override in analysis._review:
    the record then says executed / partial_review, and this test fails on it."""
    eng, w, store, job = _setup(fresh_db_url, tmp_path, _two_files(tmp_path))
    calls: Counter = Counter()
    captured: list = []
    real_validate = validate

    def spy(*a, **k):
        out = real_validate(*a, **k)
        captured.append(out)
        return out

    monkeypatch.setattr(validation_stage, "validate", spy)
    stop = _stop_after(2)  # specialist task, then the first reviewer unit; the second reviewer unit is stopped
    # One candidate per file: since TX-042 only a candidate the model raised reaches the reviewer, so an abstaining world
    # would give the loop nothing to stop inside.
    assert _run(eng, job, store, _seam(_proposing_per_file("uncertain"), calls, after_call=stop.dispatched),
                stop=stop) == "cancelled"
    assert calls["AGT-003"] == 1, "one review ran before the stop"
    assert _count(eng, "reports") == 0
    reviewer = [r for r in _agent_rows(eng) if r.agent_id == "AGT-003"]
    assert [(r.state, r.reason) for r in reviewer] == [("cancelled", None)]
    with eng.connect() as c:
        units = c.execute(text("SELECT stage_id FROM run_checkpoints WHERE stage_id LIKE 'd5:review:%'")).scalars().all()
        open_stages = c.execute(text("SELECT count(*) FROM stage_runs WHERE state IN ('queued','running')")).scalar_one()
    assert len(units) == 1, "the review that finished stays committed"
    assert open_stages == 0
    (analysis,) = captured
    rec = next(a for a in analysis.agents if a.agent_id == "AGT-003")
    assert (rec.coverage, rec.coverage_reason, rec.eligible, rec.reviewed) == ("failed", "cancelled", 2, 1)


@NEEDS_TOOLS
def test_m1_validation_is_running_while_the_reviewer_runs_and_a_resumed_attempt_leaves_no_stage_open(fresh_db_url, tmp_path):
    """Mutation (first half): in process_job drop ``_stage(c, job, "validation", "running", now)``: the
    stage is queued while the policy and reviewer run. Mutation (second half): drop the ``_close_open_stages`` call
    in the failure path / the terminal ``_stage(c, job, "validation", "completed", now)`` in _publish."""
    eng, w, store, job = _setup(fresh_db_url, tmp_path, HTTPONLY_FIXTURE)
    seen: list[dict] = []
    calls: Counter = Counter()
    crash = {"left": 1}
    proposal = _proposing("uncertain", weakness="WK-014")  # a candidate the model raised, so the reviewer runs

    def make(_rid, _budget):
        async def gen(request, _rid2, _cancel):
            agent = request.metadata["agent"]
            calls[agent] += 1
            if agent == "AGT-003":
                with eng.connect() as c:
                    seen.append(dict(c.execute(text("SELECT stage_id, state FROM stage_runs")).all()))
                if crash["left"]:
                    crash["left"] -= 1
                    raise Crash()
            return GenerationResponse(provider="fake", model="m", content=proposal(agent, request.messages[-1].content),
                                      status="completed", duration_seconds=0.0, charged_tokens=100, model_calls=1)
        return gen
    seam = SpecialistSeam(make, RunModel("fake", "m"), share_code=True)
    with pytest.raises(Crash):
        _run(eng, job, store, seam)
    first = seen[0]
    assert first["validation"] == "running" and first["specialist_analysis"] == "completed", first
    assert first["static_analysis"] == "completed" and first["ingest"] == "completed"
    assert first["report"] != "completed", first
    assert _run(eng, _reclaim(eng), store, seam) == "completed"
    with eng.connect() as c:
        states = dict(c.execute(text("SELECT stage_id, state FROM stage_runs")).all())
    assert set(states.values()) == {"completed"}, states
    assert calls["AGT-001"] == 1, "the resumed attempt reloaded the specialist"
    # The crash and the single call the resumed attempt re-issued for the same candidate: the reviewer is charged for
    # one review, not two, and the candidate it died on is the one it then judged.
    assert calls["AGT-003"] == 2, calls
    with eng.connect() as c:
        rep = json.loads(c.execute(text("SELECT payload_ref FROM reports")).scalar_one().removeprefix("inline:"))
    cov = {r["check_id"]: r for r in rep["coverage"]["records"]}["agent:AGT-003"]
    assert (cov["eligible_count"], cov["reviewed_count"]) == (1, 1), cov


@NEEDS_TOOLS
def test_l3_an_untyped_exception_from_the_model_path_fails_the_run_keeps_static_results_and_publishes_no_report(
        fresh_db_url, tmp_path):
    """Mutation: in runtime._run_task wrap the ``await generate(...)`` call in ``try/except Exception`` that returns a
    failed outcome: the run then completes partial with a report, and this test fails."""
    eng, w, store, job = _setup(fresh_db_url, tmp_path, "positive")
    calls: Counter = Counter()
    state = _run(eng, job, store, _seam(_interp, calls, raise_for="AGT-001"))
    assert state == "failed:internal_error", state
    assert _count(eng, "reports") == 0
    assert _count(eng, "observations") >= 1, "the committed static results stay"
    with eng.connect() as c:
        cp = c.execute(text("SELECT count(*) FROM run_checkpoints WHERE stage_id='static_analysis'")).scalar_one()
        states = dict(c.execute(text("SELECT stage_id, state FROM stage_runs")).all())
        run = c.execute(text("SELECT state FROM review_runs")).scalar_one()
    assert cp == 1 and run == "failed"
    assert states["static_analysis"] == "completed" and states["specialist_analysis"] == "failed", states
    assert not {s for s, v in states.items() if v in ("queued", "running")}, states


@NEEDS_TOOLS
def test_l2_reviewer_not_available_is_emitted_when_every_specialist_ended_because_the_model_was_unreachable(
        fresh_db_url, tmp_path):
    """Mutation: in analysis.validate pass ``False`` instead of ``spec.specialist_unavailable`` to ``_review``: the
    reviewer then tries the unreachable model itself and its row is failed, not skipped with reviewer_not_available."""
    from tests.helpers import gateway_response

    eng, w, store, job = _setup(fresh_db_url, tmp_path, HTTPONLY_FIXTURE)

    def make(_rid, _budget):
        async def gen(request, _rid2, _cancel):
            return gateway_response(code="unavailable", outage=True)
        return gen
    seam = SpecialistSeam(make, RunModel("fake", "m"), share_code=True)
    state = _run(eng, job, store, seam)
    assert state == "partial", state
    rows = {(r.agent_id): (r.state, r.reason) for r in _agent_rows(eng)}
    assert rows["AGT-001"] == ("failed", "model_unavailable")
    assert rows["AGT-003"] == ("skipped", "reviewer_not_available")
    with eng.connect() as c:
        rep = json.loads(c.execute(text("SELECT payload_ref FROM reports")).scalar_one().removeprefix("inline:"))
    cov = {r["check_id"]: r for r in rep["coverage"]["records"]}
    assert (cov["agent:AGT-003"]["state"], cov["agent:AGT-003"]["reason"]) == ("skipped", "reviewer_not_available")
    assert cov["agent:AGT-003"]["eligible_count"] == 0 and cov["agent:AGT-003"]["reviewed_count"] == 0
    assert ("AGT-003 did not run: the model could not be reached, so the rule-origin findings keep their "
            "deterministic decisions") in rep["limitations"], rep["limitations"]
    assert rep["findings"], "the deterministic finding stands"
    # The specialist that hit the outage is named in the report's own fallbacks block, with the fixed words for the
    # reason and the degraded flag a reader needs. This is the surviving path's non-empty fallbacks assertion: the one
    # that covered it lived in the model-unit tests, and every other assertion in the suite checks an empty list.
    fallbacks = rep["fallbacks"]
    assert [f["unit"] for f in fallbacks] == ["agent:AGT-001"], fallbacks
    entry = fallbacks[0]
    assert entry["reason"] == "unavailable" and entry["degraded"] is True, entry
    assert entry["message"] == GATEWAY_ERROR_MESSAGES["unavailable"][0], entry
    assert entry["reason"] in OUTAGE_CODES and entry["model_calls"] >= 1 and entry["charged_tokens"] >= 0, entry
    # And the stored report says it in the place a reader of the document meets it, not only in the field the screens
    # read. This is the assertion that fails if the publish stage stops adding the line: the helper's own tests build the
    # body themselves, so they cannot see the wiring.
    assert any("model judgment unavailable (unavailable)" in x and "agent:AGT-001" in x for x in rep["limitations"]), \
        rep["limitations"]


@NEEDS_TOOLS
def test_m6_specialist_coverage_records_what_was_eligible_and_what_was_shown_end_to_end(fresh_db_url, tmp_path):
    """Mutation: in runtime.run_task stamp ``shown=len(task.items)`` instead of ``len(ctx.included_refs)``: with code
    sharing off the model is shown nothing, and coverage still claims it saw everything."""
    eng, w, store, job = _setup(fresh_db_url, tmp_path, "positive")
    calls: Counter = Counter()
    assert _run(eng, job, store, _seam(_interp, calls, share_code=False)) == "partial"
    with eng.connect() as c:
        rep = json.loads(c.execute(text("SELECT payload_ref FROM reports")).scalar_one().removeprefix("inline:"))
    cov = {r["check_id"]: r for r in rep["coverage"]["records"]}["agent:AGT-001"]
    assert (cov["state"], cov["reason"], cov["eligible_count"], cov["reviewed_count"]) == ("failed", "source_not_shown", 1, 0)


def _ctx(included, omissions=()):
    from tracex.agents.context import BuiltContext, Omission

    return BuiltContext("ctx", (), tuple(included), tuple(Omission(p, r) for p, r in omissions), bool(omissions))


def _items(n):
    from tracex.agents.lead import evidence_item

    return tuple(evidence_item({"kind": "rule_match", "rule_id": f"r{i}", "weakness_id": "WK-001",
                                "locator": {"path": f"f{i}.js", "start_line": 1, "end_line": 1}, "payload": {},
                                "capability": {"id": "CAP-1"}}) for i in range(n))


def test_m6_spans_omitted_or_truncated_are_recorded_and_the_agent_record_says_partial_source_shown():
    """Mutation (a): run_task stamps ``omissions=()``: the omission list is lost. Mutation (b): analysis._agent_record
    drops the ``elif outcome.shown < outcome.eligible`` branch: a partly shown task reads as fully executed."""
    import asyncio

    from tracex.agents.profiles import load_profiles
    from tracex.agents.runtime import run_task
    from tracex.agents.tasks import AgentTask
    from tracex.engine.stages.specialist import _agent_record

    prof = load_profiles()["AGT-001"]
    items = _items(3)
    task = AgentTask("t1", "AGT-001", items, (), 1, 1000)
    ctx = _ctx([items[0].ref], [("f1.js", "context_budget"), ("f2.js", "file_over_size_cap"), ("f2.js", "file_over_size_cap")])

    async def gen(request, _rid, _cancel):
        return GenerationResponse(provider="fake", model="m", content=json.dumps({"disposition": "abstain"}),
                                  status="completed", duration_seconds=0.0, charged_tokens=10, model_calls=1)

    out = asyncio.run(run_task(prof, task, ctx, "", RunModel("fake", "m"), gen, asyncio.Event()))
    assert (out.state, out.eligible, out.shown) == ("completed", 3, 1)
    assert out.omissions == (("f1.js", "context_budget"), ("f2.js", "file_over_size_cap")), "sorted, de-duplicated"
    rec = _agent_record("AGT-001", out)
    assert (rec.coverage, rec.coverage_reason, rec.eligible, rec.reviewed) == ("executed", "partial_source_shown", 3, 1)
    assert rec.omissions == [("f1.js", "context_budget"), ("f2.js", "file_over_size_cap")]
    whole = asyncio.run(run_task(prof, task, _ctx([i.ref for i in items]), "", RunModel("fake", "m"), gen, asyncio.Event()))
    full = _agent_record("AGT-001", whole)
    assert (full.coverage, full.coverage_reason, full.reviewed) == ("executed", None, 3)


@NEEDS_TOOLS
def test_l1_a_model_only_claim_validation_rejects_is_recorded_but_never_becomes_a_finding(fresh_db_url, tmp_path):
    """L1 (decided in R1.5): the tests that used to assert a rejected model-only claim was published (a finding with
    state rejected) now assert the opposite; test_d5_specialists.py::test_reviewer_contradiction_rejects_... is the
    report-level one. This is the storage-level one.

    Mutation: in _publish remove the ``continue`` after ``rejected_claims += 1``: a finding, occurrence and
    risk row for the rejected claim appear and the report lists it."""
    eng, w, store, job = _setup(fresh_db_url, tmp_path, "positive")
    calls: Counter = Counter()
    assert _run(eng, job, store, _seam(_proposing("contradicts"), calls)) in ("completed", "partial")
    with eng.connect() as c:
        cand = c.execute(text("SELECT disposition FROM candidates WHERE origin='agent'")).scalars().all()
        decisions = c.execute(text("SELECT d.method, d.status FROM validation_decisions d JOIN candidates k ON k.id=d.candidate_id "
                                   "WHERE k.origin='agent' ORDER BY d.created_at")).all()
        findings = c.execute(text("SELECT count(*) FROM finding_occurrences")).scalar_one()
        risks = c.execute(text("SELECT count(*) FROM risk_assessments")).scalar_one()
        rep = json.loads(c.execute(text("SELECT payload_ref FROM reports")).scalar_one().removeprefix("inline:"))
    assert cand == ["rejected"]
    assert [tuple(d) for d in decisions] == [("deterministic_policy", "needs_review"), ("conditional_reviewer", "rejected")]
    assert findings == 1 and risks == 1, "only the rule finding has an occurrence and a risk assessment"
    assert [f["origin"] for f in rep["findings"]] == ["rule"]
    assert any("1 model-only claim(s) were rejected" in x for x in rep["limitations"])


# ---------- L5: budget shares, carry-over, dedupe ----------


def _semgrep_obs(path="a.js", rule="r1"):
    return {"kind": "rule_match", "rule_id": rule, "weakness_id": "WK-001",
            "locator": {"path": path, "start_line": 1, "end_line": 1}, "payload": {},
            "capability": {"id": "CAP-1", "tool_id": "semgrep"}}


def test_l5_the_reviewer_reserve_is_a_third_of_the_budget_and_specialists_split_the_rest():
    """Mutation: in lead.split_budget use ``total_calls // 2`` for the reviewer's calls (or tokens): the reserve is
    no longer a third and the specialists' share changes with it."""
    from tracex.agents.lead import plan_tasks, split_budget
    from tracex.agents.profiles import load_profiles

    assert split_budget(12, 24000, 1) == (8, 16000, 4, 8000)
    assert split_budget(12, 24000, 2) == (4, 8000, 4, 8000)
    plan = plan_tasks("run", "source", load_profiles(), [_semgrep_obs()], None, {}, total_calls=12, total_tokens=24000)
    (task,) = plan.tasks
    assert (task.max_calls, task.max_tokens, plan.reviewer_calls, plan.reviewer_tokens) == (8, 16000, 4, 8000)


def test_l5_the_same_observation_is_handed_over_once():
    """Mutation: remove ``items = list({i.ref: i for i in items}.values())`` in lead.plan_tasks."""
    from tracex.agents.lead import plan_tasks
    from tracex.agents.profiles import load_profiles

    obs = [_semgrep_obs(), _semgrep_obs(), _semgrep_obs(path="b.js")]
    plan = plan_tasks("run", "source", load_profiles(), obs, None, {}, total_calls=12, total_tokens=24000)
    assert sorted(i.path for i in plan.tasks[0].items) == ["a.js", "b.js"]


def test_l5_unused_share_carries_to_the_next_task_then_to_the_reviewer_and_an_overshoot_comes_out_of_the_reserve():
    """Mutation: BudgetShares.record stops adding to ``spent_*`` (nothing carries) or reviewer_pool clips at zero."""
    from tracex.agents.lead import BudgetShares

    s = BudgetShares(pool_calls=8, pool_tokens=16000, tasks_left=2, reviewer_calls=4, reviewer_tokens=8000)
    assert s.next_share() == (4, 8000)
    s.record(1, 100)  # the first task used almost nothing
    assert s.next_share() == (7, 15900), "what it did not use goes to the one task left"
    s.record(1, 100)
    assert s.reviewer_pool() == (4 + 8 - 2, 8000 + 16000 - 200), "and what is still unspent goes to the reviewer"
    over = BudgetShares(pool_calls=8, pool_tokens=16000, tasks_left=1, reviewer_calls=4, reviewer_tokens=8000)
    over.record(10, 17000)  # overshot its own pool
    assert over.reviewer_pool() == (2, 7000), "the overshoot is taken from the reviewer's reserve"


@NEEDS_TOOLS
def test_l5_a_stop_before_the_first_specialist_task_cancels_with_no_call_and_no_row(fresh_db_url, tmp_path, monkeypatch):
    """A stop already set when the attempt begins ends the run before the first specialist task, with no call and no
    row. Two checks can answer it: the static stage's cancel check, asked before each tool, and the specialist loop's
    own check before each task. Either one alone cancels the run, so this test only fails when both are removed."""
    eng, w, store, job = _setup(fresh_db_url, tmp_path, "positive")
    calls: Counter = Counter()
    stop = _stop_after(0)
    assert _run(eng, job, store, _seam(_proposing_per_file("uncertain"), calls), stop=stop) == "cancelled"
    assert sum(calls.values()) == 0
    assert not [r for r in _agent_rows(eng) if r.agent_id == "AGT-001" and r.state != "skipped"]
    assert _count(eng, "reports") == 0


# ---------- L6: fences and cancel checks on the commit paths ----------

from tracex.infrastructure.jobs import leases as _leases  # noqa: E402


def _wrap(monkeypatch, name, before, module=None):
    """Replace one step of the pipeline for the duration of a test.

    The step is looked up on the module that owns it now: the static-analysis commit lives in ``reviews.checkpoints``
    since the pipeline was decomposed, and a mutation test has to follow the behaviour rather than an old name.
    """
    target = module or pipeline
    real = getattr(target, name)

    def wrapped(*a, **k):
        before()
        return real(*a, **k)

    monkeypatch.setattr(target, name, wrapped)


def _cancel_run(eng):
    def go():
        with eng.begin() as c:
            c.execute(text("UPDATE review_runs SET state='cancelled', ended_at=now()"))
    return go


@NEEDS_TOOLS
def test_l6_a_cancel_that_lands_before_publication_wins_and_no_report_is_written(fresh_db_url, tmp_path, monkeypatch):
    """Mutation: remove ``_check_not_cancelled(c, job)  # last check before publication`` from _publish."""
    eng, w, store, job = _setup(fresh_db_url, tmp_path, "positive")
    _wrap(monkeypatch, "_publish", _cancel_run(eng))
    assert _run(eng, job, store, _seam(_interp, Counter())) == "cancelled"
    assert _count(eng, "reports") == 0 and _count(eng, "finding_occurrences") == 0


@NEEDS_TOOLS
def test_l6_a_stale_worker_cannot_publish(fresh_db_url, tmp_path, monkeypatch):
    """Mutation: remove ``leases.require_current(c, job)`` from the head of _publish."""
    eng, w, store, job = _setup(fresh_db_url, tmp_path, "positive")
    taken: list = []
    _wrap(monkeypatch, "_publish", lambda: taken.append(_reclaim(eng)))
    with pytest.raises(_leases.StaleLease):
        _run(eng, job, store, _seam(_interp, Counter()))
    assert taken and taken[0] is not None, "a newer generation owns the job"
    assert _count(eng, "reports") == 0 and _count(eng, "finding_occurrences") == 0


@NEEDS_TOOLS
def test_l6_a_cancel_before_the_static_analysis_commit_wins_and_commits_nothing(fresh_db_url, tmp_path, monkeypatch):
    """Mutation: remove the cancel check from the head of ``checkpoints.commit``."""
    eng, w, store, job = _setup(fresh_db_url, tmp_path, "positive")
    _wrap(monkeypatch, "commit", _cancel_run(eng), checkpoints)
    assert _run(eng, job, store, _seam(_interp, Counter())) == "cancelled"
    assert _count(eng, "tool_runs") == 0 and _count(eng, "observations") == 0 and _count(eng, "run_checkpoints") == 0


@NEEDS_TOOLS
def test_l6_a_stale_worker_cannot_commit_static_analysis(fresh_db_url, tmp_path, monkeypatch):
    """Mutation: remove ``leases.require_current(c, job)`` from the head of ``checkpoints.commit``."""
    eng, w, store, job = _setup(fresh_db_url, tmp_path, "positive")
    _wrap(monkeypatch, "commit", lambda: _reclaim(eng), checkpoints)
    with pytest.raises(_leases.StaleLease):
        _run(eng, job, store, _seam(_interp, Counter()))
    assert _count(eng, "tool_runs") == 0 and _count(eng, "observations") == 0 and _count(eng, "run_checkpoints") == 0


@NEEDS_TOOLS
def test_l5_a_failed_specialist_alone_makes_the_run_partial_and_keeps_the_static_finding(fresh_db_url, tmp_path):
    """The reviewer answers fine here, so only the specialist's failure can make the run partial (the older test also
    had a failing reviewer and could not tell the two apart).

    Mutation: in analysis.run_specialists replace ``partial = True`` under ``if outcome.state == "failed":`` with ``pass``.

    The reviewer is skipped, not completed: since TX-042 a rule-origin candidate is decided by policy alone, so with the
    specialist failed there is nothing a reviewer call could move and it is not asked."""
    eng, w, store, job = _setup(fresh_db_url, tmp_path, HTTPONLY_FIXTURE)

    def script(agent, body):
        return "not json" if agent == "AGT-001" else json.dumps({"verdict": "uncertain", "rationale": "cannot tell"})

    assert _run(eng, job, store, _seam(script, Counter())) == "partial"
    rows = {r.agent_id: (r.state, r.reason) for r in _agent_rows(eng)}
    assert rows["AGT-001"] == ("failed", "invalid_model_output")
    assert rows["AGT-003"] == ("skipped", "no_unresolved_candidates"), "no candidate the model raised, so no reviewer call"
    with eng.connect() as c:
        rep = json.loads(c.execute(text("SELECT payload_ref FROM reports")).scalar_one().removeprefix("inline:"))
    assert rep["partial"] and [f["origin"] for f in rep["findings"]] == ["rule"]


@NEEDS_TOOLS
def test_a_real_stop_request_written_between_two_reviews_stops_the_second_review(fresh_db_url, tmp_path, monkeypatch):
    """The reviewer-loop twin of the real-stop specialist test: the row is written and the signal is set from it, so
    nothing is patched but the one hook that decides when the stop lands.

    A stop that lands inside a call is caught by the commit after it; the loop's own check is only reached by a stop
    that lands between two reviews, so the stop is written exactly there: when the loop looks up the second unit.
    Mutation: remove the ``if cancelled or (stop is not None and stop.stopped):`` check in validation's review loop:
    the second candidate is dispatched."""
    from tracex.engine.stages import validation as analysis  # noqa: PLC0415

    eng, w, store, job = _setup(fresh_db_url, tmp_path, _two_files(tmp_path))
    calls: Counter = Counter()
    real_load = analysis.load_committed
    looked_up: list[str] = []

    stop = StopSignal()

    def load_then_stop_before_the_second_review(engine, j, unit):
        if unit.startswith("d5:review:"):
            looked_up.append(unit)
            if len(looked_up) == 2:
                # The loop looks a unit up before it asks the stop question, so this is the one place a stop written
                # from inside the loop is seen by it. The row is the stop; the signal is what the heartbeat, or the
                # fallback watcher one tick later, sets from that row, and it is set here because the loop's next check
                # is a memory read that comes before the watcher's one second (core/stop.py states the bound).
                with engine.begin() as c:
                    c.execute(text("UPDATE review_runs SET state='cancelled', ended_at=now()"))
                stop.stop()
        return real_load(engine, j, unit)

    monkeypatch.setattr(analysis, "load_committed", load_then_stop_before_the_second_review)
    # One candidate per file, so there is a second review unit for the stop to land before: since TX-042 an abstaining
    # specialist leaves the todo empty and the loop never runs.
    assert _run(eng, job, store, _seam(_proposing_per_file("uncertain"), calls), stop=stop) == "cancelled"
    assert len(looked_up) == 2
    assert calls["AGT-003"] == 1, "the second review was not dispatched after the stop"
    assert _count(eng, "reports") == 0
    with eng.connect() as c:
        units = c.execute(text("SELECT count(*) FROM run_checkpoints WHERE stage_id LIKE 'd5:review:%'")).scalar_one()
        open_stages = c.execute(text("SELECT count(*) FROM stage_runs WHERE state IN ('queued','running')")).scalar_one()
    assert units == 1 and open_stages == 0
    assert not [r for r in _agent_rows(eng) if r.state in ("queued", "running")]


# ---------- the second route to rejection: the deterministic policy (E0), not the reviewer ----------

def _force_e0(monkeypatch, origin: str):
    """Make the policy answer rejected/E0 for every subject of one origin, as a locator that does not resolve would."""
    from tracex.deterministic.adjudicate import validation  # noqa: PLC0415

    real = validation.evaluate

    def evaluate(subject):
        d = real(subject)
        if subject.origin != origin:
            return d
        return validation.Decision("rejected", "E0", "deterministic_policy", d.predicates, (), "policy: forced E0 for the test")

    monkeypatch.setattr(validation, "evaluate", evaluate)


def _report(eng):
    with eng.connect() as c:
        return json.loads(c.execute(text("SELECT payload_ref FROM reports")).scalar_one().removeprefix("inline:"))


@NEEDS_TOOLS
def test_an_agent_claim_the_policy_rejects_at_e0_is_stored_but_never_published(fresh_db_url, tmp_path, monkeypatch):
    """Kills deleting the ``continue`` after ``rejected_claims += 1`` in _publish, and narrowing the condition to the
    reviewer's method: the E0 route (no reviewer call, method deterministic_policy) must hold the same line as the
    reviewer-contradiction route. Unmutated: candidate stored rejected, one occurrence, the report lists the rule finding only."""
    _force_e0(monkeypatch, "agent")
    eng, w, store, job = _setup(fresh_db_url, tmp_path, HTTPONLY_FIXTURE)
    calls: Counter = Counter()
    assert _run(eng, job, store, _seam(_proposing("supports", weakness="WK-014"), calls)) in ("completed", "partial")
    with eng.connect() as c:
        cands = c.execute(text("SELECT origin, disposition FROM candidates ORDER BY origin")).all()
        methods = c.execute(text("SELECT d.method, d.status, d.evidence_level FROM validation_decisions d JOIN candidates k ON "
                                 "k.id=d.candidate_id WHERE k.origin='agent'")).all()
        occ = c.execute(text("SELECT count(*) FROM finding_occurrences")).scalar_one()
    assert [(r.origin, r.disposition) for r in cands] == [("agent", "rejected"), ("rule", "needs_review")]
    assert [(m.method, m.status, m.evidence_level) for m in methods] == [("deterministic_policy", "rejected", "E0")]
    assert occ == 1
    assert calls["AGT-003"] == 0, "the only other finding is rule-origin, which the policy decides without the reviewer"
    rep = _report(eng)
    assert [f["origin"] for f in rep["findings"]] == ["rule"]
    assert any("1 model-only claim(s) were rejected" in x for x in rep["limitations"])


@NEEDS_TOOLS
def test_a_rule_backed_cluster_the_policy_rejects_at_e0_is_still_published_as_rejected(fresh_db_url, tmp_path, monkeypatch):
    """Pins today's behaviour for the other origin: only a model-only claim is withheld; a rule-backed finding the policy
    rejects stays in the report with validation_state rejected (the deterministic tool did observe it)."""
    _force_e0(monkeypatch, "rule")
    eng, w, store, job = _setup(fresh_db_url, tmp_path, "positive")
    assert _run(eng, job, store, _seam(_interp, Counter())) in ("completed", "partial")
    rep = _report(eng)
    assert [(f["origin"], f["validation_state"]) for f in rep["findings"]] == [("rule", "rejected")]
    assert not any("model-only claim" in x for x in rep["limitations"])
