"""One failed task's row, read back through the status view a caller actually gets.

What this test claims, and all it claims: one real specialist stage, two tasks in one run, the real persistence writing
both agent rows under a real claimed lease, one task failing with the internal reason and the other completing, and the
two rows read back through ``reviews/service.py``'s status view, which is what the status route serves. The failed row's
message is the approved task sentence, exactly.

What it does not claim: that any result of the other task survived the run. Findings and their occurrences are written
only at publication, by ``findings/service.py``'s upsert called from ``engine/stages/publish.py``, and this stage writes
none; the status view carries no findings at all. Proving a result survives needs the published path, which needs a tool
observation for a model claim to cite, so it belongs in a test that runs the whole pipeline rather than here.

"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from types import SimpleNamespace

from sqlalchemy import Engine, text
from tests.test_foundation_units import NOW
from tests.helpers import stub_side

from helpers import make_world
from tracex.agents import profiles as prof
from tracex.agents.context import BuiltContext
from tracex.agents.models.budget import ReviewBudget
from tracex.agents.runtime import AgentTask, RunModel
from tracex.agents.tasks import EvidenceItem, evidence_ref
from tracex.core.limits import load_limits
from tracex.core.model_contracts import GenerationResponse
from tracex.engine.stages import specialist as analysis
from tracex.infrastructure.jobs import leases
from tracex.infrastructure.secrets.store import UnclassifiedStoreFault
from tracex.modules.reviews import service
from tracex.modules.reviews import stages as stage_rows
from tracex.seam import SpecialistSeam

LIMITS = load_limits()
PROFILES = prof.load_profiles()
FIXED = "This task couldn't complete because of an internal error."


def _item() -> EvidenceItem:
    loc = {"path": "app.js", "start_line": 1, "end_line": 1}
    return EvidenceItem(evidence_ref("WK-001", "r", loc), "rule_match", "r", "WK-001", "CAP-1", loc, {})


def _task(task_id: str, agent_id: str) -> AgentTask:
    return AgentTask(task_id, agent_id, (_item(),), (), 4, 4000)


def _response() -> GenerationResponse:
    return GenerationResponse(provider="fake", model="m", content=json.dumps({"disposition": "abstain"}),
                              status="completed", duration_seconds=0.0, model_calls=1, charged_tokens=10)


def _run(engine: Engine, monkeypatch):
    world = make_world(engine, with_job=True)
    tasks = [_task("t1", "AGT-001"), _task("t2", "AGT-002")]
    with engine.begin() as c:
        stage_rows.ensure(c, world["project_id"], world["run_id"])
        c.execute(text("INSERT INTO coverage_records(project_id,run_id,scope_id,check_id,target,state) "
                       "VALUES (:p,:r,:s,'CAP-1','app.js','executed')"),
                  {"p": world["project_id"], "r": world["run_id"], "s": world["scope_id"]})
        job = leases.claim_next(c, "w1", NOW, 60)

    lead = SimpleNamespace(tasks=tasks, skips=[], reviewer_calls=2, reviewer_tokens=2000,
                            declared_tasks=(), not_assessed=())
    stub_side(monkeypatch, plan_tasks=lambda *a, **k: lead)
    stub_side(monkeypatch, build_context=lambda *a, **k: BuiltContext("CTX", (), (), (), False))

    def generate_for(_run_id, _budget):  # noqa: ANN001, ANN202
        async def generate(request, _request_id, _cancelled=None):  # noqa: ANN001, ANN202
            if request.metadata.get("task") == "t1":
                raise UnclassifiedStoreFault("the credential read failed in a way nothing classified")
            return _response()
        return generate

    seam = SpecialistSeam(generate_for, RunModel("fake", "m"), share_code=True, share_code_source=lambda: True)
    analysis.run_specialists(
        engine, job, seam, ReviewBudget(12, 24000), LIMITS, reg=SimpleNamespace(capabilities={}, weaknesses={}),
        plan=None, snap_root=Path("."), files={}, index=None, known_obs=[], now=dt.datetime.now(dt.UTC), stop=None,
        profiles={task.agent_id: PROFILES[task.agent_id] for task in tasks},
    )

    with engine.connect() as c:
        scan = service.find_scan(c, world["project_id"], str(world["review_id"]))
        return service.status(c, project_id=world["project_id"], scan=scan, audit_denied=None, actor_id=world["account_id"])


def test_a_failed_task_s_row_reads_correctly_and_the_other_task_s_row_is_there(engine: Engine, monkeypatch) -> None:
    """Two persisted agent rows, and the failed one carries the approved sentence. Nothing more is asserted."""
    view = _run(engine, monkeypatch)
    agents = {row["agent_id"]: row for row in view.agents}

    assert set(agents) == {"AGT-001", "AGT-002"}, agents
    assert agents["AGT-002"]["state"] == "completed"  # the other task finished, in the same run
    assert agents["AGT-001"]["state"] == "failed"
    assert agents["AGT-001"]["reason_code"] == "internal_error"
    assert agents["AGT-001"]["message"] == FIXED
