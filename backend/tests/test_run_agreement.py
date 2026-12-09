"""Agreement at the level of a run: one snapshot, twice, seam off and seam on (plan phase 1, gate 5).

The seam is tested per component: the evidence gate refuses a locator that does not resolve, the validation policy
applies the predicates, the budget binds across attempts. What nothing asserted is the property the hybrid rests on,
at the level a reviewer cares about: turn the agent side on and the deterministic answer must not change. Every
deterministic finding is identical, nothing is promoted to validated by an agent's opinion, and nothing that ran is
lost.

Two runs of the same snapshot in the same database, each in its own project and run, so the comparison is of the
pipeline and not of the storage: one with no seam, one with a seam whose model answers plausibly and marks every
candidate it is shown as a candidate. The findings, their validation states, the coverage and the risk assessment are
read back from the database the run wrote, not from what the pipeline returned.
"""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import uuid
import zipfile
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import Engine, create_engine, text
from tests.conftest import _swap_db, alembic_config
from tests.helpers import make_world
from tests.tool_requirements import tool_reason

from tracex.core.limits import load_limits, repo_root
from tracex.infrastructure.jobs import leases
from tracex.infrastructure.storage.objects import LocalObjectStore
from tracex.intelligence.agents.runtime import GenerationResponse, RunModel
from tracex.intelligence.orchestration.contracts import SpecialistSeam
from tracex.intelligence.tools.registry import load_registry
from tracex.modules.reviews.pipeline import Attempt, process_job

NOW = datetime(2026, 1, 1, tzinfo=UTC)
#: The same variable the other tool-backed tests read, so a root that moved fails this test instead of tripping the
#: skip gate below: a wrong path and a missing install must not look the same.
TOOL_ROOT = Path(os.environ.get("TRACEX_ANALYZER_TOOL_ROOT", "/tmp/sg"))
pytestmark = pytest.mark.skipif(
    not (TOOL_ROOT / "bin" / "semgrep").exists() or shutil.which("bwrap") is None,
    reason=tool_reason("semgrep", bubblewrap=True),
)

#: A snapshot that produces deterministic findings on both sides of the seam: the session cookie check is supported, so
#: its finding can reach validated, and the two secret checks run over every file. A snapshot with no findings would
#: make the comparison pass by being empty.
SNAPSHOT = repo_root() / "engine" / "checks" / "CAP-WK-001-express-session" / "fixtures" / "positive"


def _zip_dir(directory: Path) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        files = [f for f in sorted(directory.rglob("*")) if f.is_file()]
        assert files, f"nothing to zip under {directory}"
        for path in files:
            archive.write(path, path.relative_to(directory).as_posix())
    return buf.getvalue()


def _new_database(admin_url: str) -> str:
    """An empty database of its own, so one run's report cannot be read as another's."""
    name = "tx_" + uuid.uuid4().hex[:12]
    with create_engine(admin_url, isolation_level="AUTOCOMMIT").connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    return _swap_db(admin_url, name)


def _scan(database_url: str, tmp_path: Path, name: str) -> tuple[Engine, dict]:
    """One project, one asset, one artifact, one claimed job, on the snapshot above."""
    command.upgrade(alembic_config(database_url), "head")
    engine = create_engine(database_url)
    world = make_world(engine, with_job=True)
    store = LocalObjectStore(tmp_path / name)
    key = f"projects/{world['project_id']}/artifacts/a.zip"
    stored = store.put(key, _zip_dir(SNAPSHOT))
    with engine.begin() as conn:
        artifact = conn.execute(
            text("INSERT INTO artifacts(project_id,asset_id,kind,label) VALUES (:p,:a,'zip','x') RETURNING id"),
            {"p": world["project_id"], "a": world["asset_id"]},
        ).scalar_one()
        conn.execute(
            text(
                "INSERT INTO artifact_versions(project_id,artifact_id,object_key,object_version,digest,size_bytes) "
                "VALUES (:p,:a,:k,:v,:d,:s)"
            ),
            {
                "p": world["project_id"],
                "a": artifact,
                "k": key,
                "v": stored.version,
                "d": stored.digest,
                "s": stored.size,
            },
        )
        world["job"] = leases.claim_next(conn, "w1", NOW, 60)
    world["store"] = store
    return engine, world


def _answers(agent: str, body: str) -> str:
    """What a plausible model says: one candidate of its own, and the reviewer cannot tell.

    The specialist proposes a second reading of the session line, citing the rule observation's evidence and claiming
    the line that evidence sits on, which is what makes the policy place an agent-only claim at E1, needs_review. It has
    to be a candidate the seam actually adds to the report: with a shape that produces none, the comparison below passes
    by comparing two runs the agent never contributed a finding to, and a promotion on the seam path goes unseen.
    """
    if agent == "AGT-003":
        return json.dumps({"verdict": "uncertain", "rationale": "cannot tell from the shown lines"})
    refs = sorted(set(re.findall(r"E-[0-9a-f]{12}", body)))
    return json.dumps(
        {
            "disposition": "candidates",
            "candidates": [
                {
                    "weakness_id": "WK-001",
                    "claim": "another session option",
                    "evidence_refs": refs[:1],
                    "locator": {"path": "app.js", "start_line": 4, "end_line": 4},
                    "rationale": "a similar setting on the same line",
                }
            ],
        }
    )


def _generate_for():
    def make(_run_id, _budget=None):
        async def generate(request, _run, _cancelled):
            content = _answers(request.metadata["agent"], request.messages[-1].content)
            return GenerationResponse(
                provider="fake",
                model="m",
                content=content,
                status="completed",
                duration_seconds=0.0,
                charged_tokens=100,
                model_calls=1,
            )

        return generate

    return make


def _seam() -> SpecialistSeam:
    return SpecialistSeam(_generate_for(), RunModel("fake", "m"), share_code=True)


def _observations(engine: Engine, world: dict) -> dict:
    """What the run wrote, read back from the database rather than from the pipeline's return value."""
    with engine.connect() as conn:
        report = json.loads(conn.execute(text("SELECT payload_ref FROM reports")).scalar_one()[len("inline:") :])
        # The locator is compared as canonical JSON: it is the whole location the finding claims, path and line, and
        # comparing the rendered form keeps the test from depending on which of its keys the report carries today.
        findings = sorted(
            (
                f.get("origin", "rule"),
                f["weakness_id"],
                json.dumps(f.get("locator") or {}, sort_keys=True),
                f["validation_state"],
                f["severity"],
            )
            for f in report["findings"]
        )
        coverage = {row.check_id: row.state for row in conn.execute(text("SELECT check_id, state FROM coverage_records"))}
        # One assessment per finding, so the comparison is the whole set in a stable order.
        risk = sorted(tuple(row) for row in conn.execute(text("SELECT severity, priority, confidence FROM risk_assessments")))
    return {
        "state": world["state"],
        "findings": findings,
        "coverage": coverage,
        "risk": risk,
        "report_findings": len(report["findings"]),
    }


def _run(database_url: str, tmp_path: Path, name: str, seam: SpecialistSeam | None) -> dict:
    engine, world = _scan(database_url, tmp_path, name)
    world["state"] = process_job(
        Attempt(
            engine=engine,
            job=world["job"],
            store=world["store"],
            reg=load_registry(),
            limits=load_limits(),
            tool_root=TOOL_ROOT,
            now=NOW,
            specialists=seam,
        )
    )
    return _observations(engine, world)


def test_the_agent_side_changes_no_deterministic_answer(pg_admin_url, tmp_path):
    """The gate: with the seam on, the same snapshot gives the same findings, the same states and the same coverage.

    The two runs are in two databases on purpose. Each reads its report back with the query that answers "the report
    of this scan", so sharing one database would compare a row against itself instead of one run against the other.
    """
    off = _run(_new_database(pg_admin_url), tmp_path, "seam-off", None)
    on = _run(_new_database(pg_admin_url), tmp_path, "seam-on", _seam())

    assert off["state"] == on["state"] == "completed"
    assert off["report_findings"] > 0, "a snapshot with no findings would make this comparison pass by being empty"
    # The deterministic findings only: the agent side adds a finding of its own, which is the seam doing its work
    # rather than a change to what the checks found.
    assert [f for f in on["findings"] if f[0] == "rule"] == [f for f in off["findings"] if f[0] == "rule"]
    # And the seam really contributed, so the comparison above cannot pass over a report the agent never touched.
    # These two assertions are what stop this test going vacuous again: delete the agent-only candidate from
    # `_answers` above and they fail, rather than the comparison quietly comparing two runs the seam never reached.
    agent_on = [f for f in on["findings"] if f[0] == "agent"]
    assert agent_on, "the seam added no finding of its own"
    assert {f[3] for f in agent_on} == {"needs_review"}, agent_on
    assert not any(f[0] == "agent" for f in off["findings"]), off["findings"]
    # The deterministic coverage only: the agent side records its own rows under an `agent:` prefix, and those are the
    # seam doing its work rather than a change to what the checks did.
    deterministic = {check: state for check, state in on["coverage"].items() if not check.startswith("agent:")}
    assert deterministic == off["coverage"]
    # And the seam was really on: two runs that both had no seam would agree trivially.
    assert not any(check.startswith("agent:") for check in off["coverage"]), off["coverage"]
    assert any(check.startswith("agent:") for check in on["coverage"]), "the seam-on run recorded no agent coverage"
    # Every assessment the seam-off run made is still made, and the only additions are the seam's own: one per finding
    # it contributed. A count comparison, because the risk rows carry no origin of their own.
    assert Counter(off["risk"]) <= Counter(on["risk"])
    assert sum((Counter(on["risk"]) - Counter(off["risk"])).values()) == len(agent_on)


def test_an_agent_opinion_promotes_nothing(pg_admin_url, tmp_path):
    """The other half of the property: a seam that calls every candidate a candidate still leaves the states alone."""
    on = _run(_new_database(pg_admin_url), tmp_path, "seam-on", _seam())
    states = {finding[3] for finding in on["findings"]}
    assert states, on["findings"]
    assert {finding[3] for finding in on["findings"] if finding[0] == "agent"} == {"needs_review"}, on["findings"]
    # The agent side cannot move a finding to validated: only a supported capability can, and the answer does not.
    assert states <= {"validated", "needs_review", "rejected"}, states
    assert "rejected" not in states, on["findings"]
