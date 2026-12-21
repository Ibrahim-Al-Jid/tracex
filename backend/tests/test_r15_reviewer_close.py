"""R1.5 close-out: the reviewer's partial and budget outcomes, per-candidate resume and the attempt_* split, end to end.

Each test names the mutation it kills. The model is a scripted fake, no network and no key."""
from __future__ import annotations

import contextlib
import json
from collections import Counter
from pathlib import Path

from sqlalchemy import text
from tests.conftest import TOOL_ROOT
from tests.test_api_flow import env, zip_bytes  # noqa: F401
from tests.test_d5_specialists import _proposing_per_file
from tests.test_d6_recovery import NEEDS_TOOLS, Crash
from tests.test_d6_recovery import _reclaim as _claim_later
from tests.test_foundation_units import NOW
from tests.test_pipeline_e2e import _setup
from tests.test_r15_closeout import _two_files
from tests.test_status_contract import SEMGREP, _scan

from tracex.agents.runtime import RunModel
from tracex.core.limits import load_limits
from tracex.core.model_contracts import GATEWAY_ERROR_MESSAGES, GatewayError, GenerationResponse
from tracex.deterministic.catalog import load_registry
from tracex.engine import run as pipeline
from tracex.engine.run import Attempt, process_job
from tracex.infrastructure.jobs import leases
from tracex.seam import SpecialistSeam

#: A WK-014 fixture (httpOnly: false). Its capability is still `implemented`, so its finding stays
#: `needs_review` and the reviewer has candidates; a WK-001 one would now be validated and skipped.
POSITIVE = Path(__file__).resolve().parent / "fixtures" / "pipeline" / "httponly" / "app.js"
UNCERTAIN = json.dumps({"verdict": "uncertain", "rationale": "cannot tell from the shown lines"})


def _two_zip() -> bytes:
    """Two candidates: identity is weakness plus enclosing symbol, so the second file is wrapped in a named function
    rather than copied byte for byte, which would be one candidate."""
    other = ("const express = require('express');\n"
             "const session = require('express-session');\n"
             "function otherApp() {\n"
             "  const app = express();\n"
             "  app.use(session({ secret: 'k', cookie: { secure: true, httpOnly: false } }));\n"
             "  return app;\n"
             "}\n"
             "module.exports = otherApp;\n")
    return zip_bytes({"app.js": POSITIVE.read_bytes(), "other.js": other})


def _reviewer_seam(calls: Counter, *, fail_second: str | None = None, crash_second: bool = False, cancel_first: bool = False,
                   **seam_kw):
    """AGT-001 proposes one candidate per file. The reviewer sees its candidates in a fixed order: the first task id it
    meets is candidate 1.

    ``fail_second`` answers every call for the second candidate with that text (a repair attempt included); ``crash_second``
    raises Crash on its first call; ``cancel_first`` answers candidate 1 with a cancelled response that was billed."""
    order: list[str] = []

    def make(_rid, _budget):
        async def gen(request, _rid2, _cancel):
            agent, task = request.metadata["agent"], request.metadata["task"]
            if agent != "AGT-003":
                # One candidate per file, so the reviewer has the two units this file is about. Since TX-042 it is only
                # asked about candidates the model raised, so a specialist that abstained would leave it nothing to do.
                return GenerationResponse(provider="fake", model="m",
                                          content=_proposing_per_file("uncertain")(agent, request.messages[-1].content),
                                          status="completed", duration_seconds=0.0, charged_tokens=100, model_calls=1)
            if task not in order:
                order.append(task)
            calls[task] += 1
            calls["AGT-003"] += 1
            first = task == order[0]
            if cancel_first and first:
                return GenerationResponse(provider="fake", model="m", status="cancelled", duration_seconds=0.0,
                                          error=GatewayError(code="cancelled", message=GATEWAY_ERROR_MESSAGES["cancelled"][0],
                                                             retryable=False), charged_tokens=100, model_calls=1)
            if crash_second and not first and calls["crashed"] == 0:
                calls["crashed"] += 1
                raise Crash()
            content = fail_second if (fail_second is not None and not first) else UNCERTAIN
            return GenerationResponse(provider="fake", model="m", content=content, status="completed", duration_seconds=0.0,
                                      charged_tokens=100, model_calls=1)
        return gen
    return SpecialistSeam(make, RunModel("fake", "m"), share_code=True, **seam_kw), order


def _reclaim(eng):
    """Claim the job a crashed first run left behind. When there is none the first run did not crash where the test
    needs it to (it finished, or a tool failed), so say what state the job and run were left in instead of failing later
    on ``None.job_id``."""
    claimed = _claim_later(eng)
    if claimed is None:
        with eng.connect() as c:
            jobs = c.execute(text("SELECT state, attempt FROM jobs")).all()
            runs = c.execute(text("SELECT state FROM review_runs")).all()
        raise AssertionError(f"nothing to reclaim: jobs={[tuple(r) for r in jobs]} runs={[tuple(r) for r in runs]}")
    return claimed


def _run(eng, job, store, seam):
    return process_job(Attempt(
                           engine=eng,
                           job=job,
                           store=store,
                           reg=load_registry(),
                           limits=load_limits(),
                           tool_root=TOOL_ROOT,
                           now=NOW,
                           specialists=seam,
                       ))


def _reviewer_rows(eng):
    with eng.connect() as c:
        return c.execute(text("SELECT attempt, state, reason, usage FROM agent_runs WHERE agent_id='AGT-003' "
                              "ORDER BY attempt")).all()


# --- per-candidate resume (NEW 1) and the attempt_* split (NEW 2) ------------------------------------------------

@NEEDS_TOOLS
def test_a_reviewer_crash_on_the_second_candidate_reloads_the_first_and_charges_it_once(fresh_db_url, tmp_path):
    """Kills `loaded = _load_committed(engine, job, unit)` -> `loaded = None` in analysis._review (candidate 1 would be
    dispatched again, 2 calls), and writing attempt_calls from used_calls instead of fresh_calls (the resumed row would
    claim 2 attempt calls, so a later restore would count the reloaded review twice)."""
    eng, w, store, job = _setup(fresh_db_url, tmp_path, _two_files(tmp_path))
    calls: Counter = Counter()
    seam, order = _reviewer_seam(calls, crash_second=True)
    try:
        _run(eng, job, store, seam)
    except Crash:
        pass
    else:
        raise AssertionError("the worker was meant to die inside the second review")
    first, second = order
    assert calls[first] == 1 and calls[second] == 1
    fp1 = first.rsplit(":", 1)[1]
    with eng.connect() as c:
        committed = c.execute(text("SELECT stage_id FROM run_checkpoints WHERE stage_id LIKE 'd5:review:%'")).scalars().all()
    assert committed == [f"d5:review:{fp1}"], "only the finished review is committed"

    assert _run(eng, _reclaim(eng), store, seam) == "completed"
    assert calls[first] == 1, "candidate 1 was reloaded from its checkpoint, not dispatched again"
    assert calls[second] == 2, "candidate 2 was dispatched once by the dead attempt and once by the resumed one"
    with eng.connect() as c:
        committed = c.execute(text("SELECT count(*) FROM run_checkpoints WHERE stage_id LIKE 'd5:review:%'")).scalar_one()
        reviewed = c.execute(text("SELECT count(DISTINCT candidate_id) FROM validation_decisions "
                                  "WHERE method='conditional_reviewer'")).scalar_one()
    assert committed == 2 and reviewed == 2, "both candidates end with a reviewer decision"
    rows = _reviewer_rows(eng)
    assert [r.attempt for r in rows] == [1, 2] and rows[1].state == "completed"
    usage = dict(rows[1].usage)
    assert usage["model_calls"] == 2, "status shows every review the row rests on: the reloaded one and the fresh one"
    assert usage["attempt_calls"] == 1 and usage["attempt_tokens"] == 100, "only the fresh review was dispatched by this attempt"
    assert usage["charged_tokens"] == 200


@NEEDS_TOOLS
def test_a_restart_after_a_resumed_reviewer_does_not_count_its_reloaded_review_twice(fresh_db_url, tmp_path):
    """The restore reads attempt_calls. The resumed reviewer row holds model_calls 2 (one reloaded review, one fresh) but
    attempt_calls 1; flooring on model_calls would restore one call too many and could stop a review early.

    This fake model has no usage sink, so the model_usage rows a real gateway writes are absent and the agent rows'
    own usage is the whole account: the specialist's 1 call plus the resumed reviewer's 1 fresh call."""
    eng, w, store, job = _setup(fresh_db_url, tmp_path, _two_files(tmp_path))
    calls: Counter = Counter()
    seam, _order = _reviewer_seam(calls, crash_second=True)
    with contextlib.suppress(Crash):
        _run(eng, job, store, seam)
    assert _run(eng, _reclaim(eng), store, seam) == "completed"
    with eng.connect() as c:
        usages = c.execute(text("SELECT usage FROM agent_runs WHERE agent_id='AGT-003' AND state='completed'")).scalars().all()
    (usage,) = usages
    assert (usage["model_calls"], usage["attempt_calls"]) == (2, 1), "the precondition: a reloaded review makes the two differ"
    restored = pipeline._restored_budget(eng, job, load_limits()).usage
    assert (restored.calls, restored.charged_tokens) == (2, 200), restored


@NEEDS_TOOLS
def test_a_billed_cancelled_review_is_still_counted_in_the_attempt_usage_a_restart_restores(fresh_db_url, tmp_path):
    """Kills dropping the `fresh_calls += ...` / `fresh_tokens += ...` lines in the cancelled branch of analysis._review:
    a call that was billed and then cancelled would restore as no spend."""
    eng, w, store, job = _setup(fresh_db_url, tmp_path, _two_files(tmp_path))
    calls: Counter = Counter()
    seam, _order = _reviewer_seam(calls, cancel_first=True)
    assert _run(eng, job, store, seam) == "cancelled"
    (row,) = _reviewer_rows(eng)
    assert row.state == "cancelled"
    assert dict(row.usage)["attempt_calls"] == 1 and dict(row.usage)["attempt_tokens"] == 100
    # the specialist's one call plus the cancelled review's one
    assert pipeline._restored_budget(eng, job, load_limits()).usage.calls == 2


# --- partial and budget outcomes (K1, K2) and the status/coverage agreement ---------------------------------------

def _api_run(env, data, seam_factory, key):  # noqa: F811
    eng, store, a, ha, pid, sid = _scan(env, data, key)
    with eng.begin() as c:
        job = leases.claim_next(c, "w1", NOW, 60)
    seam = seam_factory()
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
    st = a.get(f"/v1/projects/{pid}/scans/{sid}/status").json()
    rep = a.get(f"/v1/projects/{pid}/scans/{sid}/report").json()
    reviewer = next(x for x in st["agents"] if x["agent_id"] == "AGT-003")
    cov = next(r for r in rep["coverage"]["records"] if r["check_id"] == "agent:AGT-003")
    return state, st, rep, reviewer, cov


@SEMGREP
def test_a_reviewer_stopped_by_the_call_budget_after_one_of_two_is_partial_and_says_so_everywhere(env):  # noqa: F811
    """Kills `bool(unreviewed)` -> `False` (run not partial), `limits_text` always empty (no limitation), and the
    reviewer row saying completed/Done. while coverage says budget_limited."""
    calls: Counter = Counter()
    state, st, rep, reviewer, cov = _api_run(env, _two_zip(), lambda: _reviewer_seam(calls, request_calls=2)[0], "key-rc-0000002")
    assert state == "partial" and st["partial"] is True and st["state"] == "partial"
    assert "AGT-003: 1 of 2 candidate(s) were not reviewed (budget_exhausted); the deterministic decisions stand" in rep["limitations"]
    assert (cov["state"], cov["reason"], cov["eligible_count"], cov["reviewed_count"]) == ("budget_limited", "budget_exhausted", 2, 1)
    assert (reviewer["state"], reviewer["reason_code"]) == ("completed", "budget_exhausted")
    assert reviewer["reason_code"] == cov["reason"], "status and coverage carry one reason"
    assert reviewer["message"] == "The model budget for this review ran out before this step finished."


@SEMGREP
def test_a_reviewer_that_got_no_call_at_all_reports_zero_of_two(env):  # noqa: F811
    """request_calls=1 is spent by the specialist's own call, so the reviewer reviews none: 0 of 2, failed."""
    calls: Counter = Counter()
    state, st, rep, reviewer, cov = _api_run(env, _two_zip(), lambda: _reviewer_seam(calls, request_calls=1)[0], "key-rc-0000001")
    assert state == "partial" and st["partial"] is True
    assert "AGT-003: 2 of 2 candidate(s) were not reviewed (budget_exhausted); the deterministic decisions stand" in rep["limitations"]
    assert (cov["state"], cov["reason"], cov["eligible_count"], cov["reviewed_count"]) == ("budget_limited", "budget_exhausted", 2, 0)
    assert (reviewer["state"], reviewer["reason_code"]) == ("failed", "budget_exhausted")


@SEMGREP
def test_invalid_json_for_the_second_candidate_gives_one_reason_in_status_coverage_and_limitations(env):  # noqa: F811
    """The status entry and the coverage record of a 1-of-2 review carry the same reason code. `executed` is kept as the
    coverage word: the reviewer ran and finished, and the counts (2 eligible, 1 reviewed) plus the reason say it was partial."""
    calls: Counter = Counter()
    state, st, rep, reviewer, cov = _api_run(env, _two_zip(), lambda: _reviewer_seam(calls, fail_second="not json")[0],
                                             "key-rc-0000003")
    assert state == "partial" and st["partial"] is True
    assert (cov["state"], cov["reason"], cov["eligible_count"], cov["reviewed_count"]) == ("executed", "partial_review", 2, 1)
    assert (reviewer["state"], reviewer["reason_code"]) == ("completed", "partial_review")
    assert reviewer["message"] == "The reviewer judged only some of the unresolved findings before it stopped."
    assert "AGT-003: 1 of 2 candidate(s) were not reviewed (invalid_model_output); the deterministic decisions stand" in rep["limitations"]


@SEMGREP
def test_a_fully_reviewed_run_shows_the_reviewer_done_with_no_reason(env):  # noqa: F811
    calls: Counter = Counter()
    state, st, rep, reviewer, cov = _api_run(env, _two_zip(), lambda: _reviewer_seam(calls)[0], "key-rc-0000004")
    assert (reviewer["state"], reviewer["reason_code"], reviewer["message"]) == ("completed", None, "Done.")
    assert (cov["state"], cov["reason"], cov["eligible_count"], cov["reviewed_count"]) == ("executed", None, 2, 2)
    assert not [x for x in rep["limitations"] if "were not reviewed" in x]
