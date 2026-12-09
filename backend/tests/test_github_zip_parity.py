"""P1-004: the same bytes through either door give the same final result (G1 parity, report level).

`test_github_intake.py` pins parity one level down: a GitHub archive and an upload of the same files normalise to the same
snapshot. This is the card's last item, one level up: after a real scan of each, the *report* has to agree, because
everything past the artifact is supposed to depend only on the bytes.

What is compared is the content the report derives from the artifact and the rules: the snapshot digest, the findings,
the coverage counts, the exclusions, the code index summary and whether the run was partial. What is not compared is what
identifies the run itself (its id, its scan id, when it was generated), because two scans are two runs by construction;
the test asserts those differ, so it cannot pass by comparing one run with itself.
"""
from __future__ import annotations

import json

import pytest
from pydantic import SecretStr
from sqlalchemy import text
from tests.helpers import KeyedClient
from tests.test_api_flow import ORIGIN, SECRET, TOOL_ROOT, env, needs_semgrep, setup_project, zip_bytes  # noqa: F401
from tests.test_foundation_units import NOW

from tracex.api.app import create_app
from tracex.core.limits import load_limits, repo_root
from tracex.core.settings import Settings
from tracex.infrastructure.jobs import leases
from tracex.intelligence.tools.registry import load_registry
from tracex.modules.github_intake.client import Repository, StubGitHubClient
from tracex.modules.identity import sessions
from tracex.modules.reviews.pipeline import Attempt, process_job
from tracex.security.session_policy import COOKIE_NAME, csrf_for, hash_token

SHA = "b" * 40
POSITIVE = repo_root() / "engine" / "checks" / "CAP-WK-001-express-session" / "fixtures" / "positive"
COMPARED = ("status", "snapshot_digest", "findings", "not_applicable", "exclusions", "partial", "code_index")


def _files() -> dict[str, bytes]:
    return {f.relative_to(POSITIVE).as_posix(): f.read_bytes() for f in POSITIVE.rglob("*") if f.is_file()}


def _wrapped(files: dict[str, bytes]) -> bytes:
    return zip_bytes({f"acme-web-{SHA[:7]}/{path}": body for path, body in files.items()})


# Row ids are minted per run, so two honest runs of the same bytes never share them. Everything that derives from the
# content (fingerprint, evidence digest, locator) stays compared.
PER_RUN_IDS = ("id", "finding_id", "occurrence_id")


def _without_run_ids(value):
    if isinstance(value, dict):
        return {k: _without_run_ids(v) for k, v in value.items() if k not in PER_RUN_IDS}
    if isinstance(value, list):
        return [_without_run_ids(v) for v in value]
    return value


def _comparable(body: dict) -> dict:
    out = {k: _without_run_ids(body[k]) for k in COMPARED if k in body}
    if "coverage" in body:  # the counts are derived from the artifact; the records carry per-check detail
        out["coverage_counts"] = body["coverage"].get("counts")
    return out


@pytest.fixture
def world(env, tmp_path):  # noqa: F811
    eng, store, _login = env
    files = _files()
    stub = StubGitHubClient({"111": [Repository(1, "acme/web", True, "main")]},
                            commits={("acme/web", "main"): SHA, ("acme/web", "HEAD"): SHA, ("acme/web", SHA): SHA},
                            archives={("acme/web", SHA): _wrapped(files)})
    app = create_app(eng, Settings(session_secret=SecretStr(SECRET), allowed_origins=[ORIGIN],
                                   secret_store_dir=tmp_path / "sec4"), load_limits(), clock=lambda: NOW, store=store,
                     github=stub)

    with eng.begin() as c:
        acc = c.execute(text("INSERT INTO accounts(email) VALUES ('parity@i.test') RETURNING id")).scalar_one()
        tok = sessions.create_session(c, acc, NOW, 3600)
    cl = KeyedClient(app, base_url=ORIGIN)
    cl.cookies.set(COOKIE_NAME, tok)
    return eng, store, cl, {"Origin": ORIGIN, "X-CSRF-Token": csrf_for(SECRET.encode(), hash_token(tok))}, files


def _scan_and_run(eng, store, client, headers, pid, aid) -> str:
    """Queue a scan on the asset, run it through the worker, return the report body."""
    sid = client.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid},
                      headers={**headers, "Idempotency-Key": f"parity-{pid}"}).json()["scan_id"]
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
    body = client.get(f"/v1/projects/{pid}/scans/{sid}/report")
    assert body.status_code == 200, body.text
    return body.text


@needs_semgrep
def test_a_github_scan_and_a_zip_scan_of_the_same_files_publish_the_same_result(world):  # noqa: F811
    eng, store, cl, h, files = world

    # through the GitHub door
    cid = cl.post("/v1/github/installations", json={"installation_id": "111"}, headers=h).json()["id"]
    pid_gh = cl.post("/v1/projects", json={"name": "gh"}, headers=h).json()["id"]
    aid_gh = cl.post(f"/v1/projects/{pid_gh}/assets", json={"identifier": "repo"}, headers=h).json()["id"]
    intake = cl.post(f"/v1/projects/{pid_gh}/github-intakes",
                     json={"asset_id": aid_gh, "github_connection_id": cid, "repository": "acme/web"},
                     headers={**h, "Idempotency-Key": "parity-intake-1"})
    assert intake.status_code == 201, intake.text
    github_report = json.loads(_scan_and_run(eng, store, cl, h, pid_gh, aid_gh))

    # through the upload door, same files
    pid_zip, aid_zip, _intent, finalized = setup_project(cl, h, zip_bytes(files))
    assert finalized.status_code == 201, finalized.text
    zip_report = json.loads(_scan_and_run(eng, store, cl, h, pid_zip, aid_zip))

    # two runs, not one compared with itself
    assert github_report["run_id"] != zip_report["run_id"]
    assert github_report["scan_id"] != zip_report["scan_id"]

    # and the same result
    assert _comparable(github_report) == _comparable(zip_report)
    assert github_report["snapshot_digest"] == zip_report["snapshot_digest"]
    assert github_report["findings"], "the positive fixture has to produce a finding, or parity proves nothing"
    assert [f["weakness_id"] for f in github_report["findings"]] == [f["weakness_id"] for f in zip_report["findings"]]
