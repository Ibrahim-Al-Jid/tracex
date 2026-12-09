"""Coverage for detectable frameworks outside the registered capability scope."""
from __future__ import annotations

import json
from pathlib import Path

from tracex.intelligence.tools.registry import load_registry, record_path
from tracex.modules.ingestion.snapshot import SnapshotFile
from tracex.modules.reviews.coverage import compute_coverage, detected_frameworks

CAP = json.loads(record_path(Path(__file__).parents[2], "CAP-WK-001-express-session").read_text())
FILES = [SnapshotFile("app.js", "0" * 64, 1, "javascript")]


def test_the_registered_capability_claims_express_and_nothing_else() -> None:
    assert [f.lower() for f in CAP["frameworks"]] == ["express"]


def test_the_reason_names_registered_frameworks() -> None:
    caps = load_registry().capabilities
    records = {r.check_id: r for r in compute_coverage(caps, FILES, {"app.js"}, modules={"koa", "next"})}
    assert "framework:koa" not in records
    reason = records["framework:nextjs"].reason or ""
    assert all(name in reason for name in ("Next.js", "Express", "Fastify", "Koa", "NestJS", "Flask", "Django"))


def test_express_alone_adds_no_unsupported_record() -> None:
    records = compute_coverage({CAP["id"]: CAP}, FILES, {"app.js"}, modules={"express", "express-session", "lodash"})
    assert [r.check_id for r in records] == [CAP["id"]]
    assert records[0].state == "executed"


def test_other_frameworks_are_recorded_unsupported_with_a_reason() -> None:
    modules = {"fastify", "@fastify/cookie", "koa", "@koa/router", "@nestjs/core", "express", "left-pad"}
    records = compute_coverage({CAP["id"]: CAP}, FILES, {"app.js"}, modules=modules)
    by_id = {r.check_id: r for r in records}
    assert set(by_id) == {CAP["id"], "framework:fastify", "framework:koa", "framework:nestjs"}
    for check in ("framework:fastify", "framework:koa", "framework:nestjs"):
        rec = by_id[check]
        assert rec.state == "unsupported" and rec.eligible == rec.reviewed == 0
        assert "only Express is analysed" in (rec.reason or "")
    assert by_id[CAP["id"]].state == "executed"  # Express itself is still covered


def test_detection_matches_package_names_not_substrings() -> None:
    assert detected_frameworks({"koa-router-like", "nextjs-helper", "fastify-plugin-thing"}) == set()
    assert detected_frameworks({"@hapi/hapi", "next/server", "@koa/cors"}) == {"hapi", "Next.js", "Koa"}


def test_no_modules_means_no_framework_records() -> None:
    assert [r.check_id for r in compute_coverage({CAP["id"]: CAP}, FILES, {"app.js"})] == [CAP["id"]]


# --- through the real pipeline ---------------------------------------------------------------------------------

import shutil  # noqa: E402

import pytest  # noqa: E402
from sqlalchemy import text  # noqa: E402
from tests.test_pipeline_e2e import NOW, TOOL_ROOT, _setup  # noqa: E402
from tests.tool_requirements import tool_reason  # noqa: E402

from tracex.core.limits import load_limits  # noqa: E402
from tracex.modules.reviews.pipeline import Attempt, process_job  # noqa: E402

needs_tools = pytest.mark.skipif(not (TOOL_ROOT / "bin" / "semgrep").exists() or shutil.which("bwrap") is None,
                                 reason=tool_reason("semgrep", bubblewrap=True))


@needs_tools
def test_a_nextjs_project_gets_an_unsupported_record_and_a_partial_report(fresh_db_url, tmp_path) -> None:
    src = tmp_path / "proj"
    src.mkdir()
    (src / "app.js").write_text("const next = require('next')\nnext({ dev: false })\n")
    eng, _, store, job = _setup(fresh_db_url, tmp_path, str(src))
    assert process_job(Attempt(
                           engine=eng,
                           job=job,
                           store=store,
                           reg=load_registry(),
                           limits=load_limits(),
                           tool_root=TOOL_ROOT,
                           now=NOW,
                       )) == "partial"
    with eng.connect() as c:
        row = c.execute(text("SELECT state, reason FROM coverage_records WHERE check_id='framework:nextjs'")).one()
        report = json.loads(c.execute(text("SELECT payload_ref FROM reports")).scalar_one()[len("inline:"):])
    assert row.state == "unsupported" and "Next.js is not supported" in row.reason
    assert report["partial"] is True
    assert any("framework:nextjs" in item for item in report["limitations"])
