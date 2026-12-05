"""Multi-tenant isolation under concurrent load (the SEC-001 gap the invariant map names).

Every existing isolation test is one tenant against one database, one request at a time. This one runs two tenants at
once from eight threads, each creating and reading projects while the other tenant does the same, and checks three
things: no tenant ever sees the other's project through the API, the other's id is always 404 (never 200 and never a
different error that would tell the caller the project exists), and every row that landed carries the account that
created it.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest
from alembic import command
from pydantic import SecretStr
from sqlalchemy import create_engine, text
from tests.conftest import alembic_config
from tests.helpers import KeyedClient
from tests.test_foundation_units import NOW

from tracex.api.app import create_app
from tracex.core.limits import load_limits
from tracex.core.settings import Settings
from tracex.infrastructure.jobs import leases  # noqa: F401
from tracex.modules.identity import sessions
from tracex.security.session_policy import COOKIE_NAME, csrf_for, hash_token

ORIGIN = "https://localhost"
SECRET = "x" * 40
THREADS = 8
ROUNDS = 6


@pytest.fixture()
def env(fresh_db_url, tmp_path):
    command.upgrade(alembic_config(fresh_db_url), "head")
    eng = create_engine(fresh_db_url, pool_size=THREADS + 2, max_overflow=THREADS)
    settings = Settings(session_secret=SecretStr(SECRET), allowed_origins=[ORIGIN],
                        secret_store_dir=tmp_path / "sec", object_store_dir=tmp_path / "obj")
    app = create_app(eng, settings, load_limits(), clock=lambda: NOW)

    def tenant(subject: str):
        with eng.begin() as c:
            acc = c.execute(text("INSERT INTO accounts(email) VALUES (:s || '@x.test') RETURNING id"),
                            {"s": subject}).scalar_one()
            tok = sessions.create_session(c, acc, NOW, 3600)
        hdr = {"Origin": ORIGIN, "X-CSRF-Token": csrf_for(SECRET.encode(), hash_token(tok))}
        return {"account_id": acc, "token": tok, "headers": hdr}

    def client(t: dict) -> KeyedClient:
        cl = KeyedClient(app, base_url=ORIGIN)
        cl.cookies.set(COOKIE_NAME, t["token"])
        return cl

    yield eng, app, [tenant("a"), tenant("b")], client
    eng.dispose()


def test_two_tenants_writing_and_reading_in_parallel_never_cross(env):
    eng, app, (a, b), client = env
    tenants = [a, b]
    owned = []
    for i, t in enumerate(tenants):
        r = client(t).post("/v1/projects", json={"name": f"owned-{i}"}, headers=t["headers"])
        assert r.status_code == 201, r.text
        owned.append(r.json()["id"])

    def one(i: int, idx: int) -> None:
        t = tenants[idx]
        cl = client(t)
        r = cl.post("/v1/projects", json={"name": f"t{idx}-{i}"}, headers=t["headers"])
        assert r.status_code == 201, r.text
        mine = r.json()["id"]

        # the other tenant's project is indistinguishable from a project that does not exist
        r = cl.get(f"/v1/projects/{owned[1 - idx]}")
        assert r.status_code == 404, r.text
        assert r.json().get("code") == "not_found" if "code" in r.json() else True
        assert f"owned-{1 - idx}" not in r.text

        # and the caller's own project still reads
        assert cl.get(f"/v1/projects/{owned[idx]}").status_code == 200
        assert cl.get(f"/v1/projects/{mine}").status_code == 200

        r = cl.get("/v1/projects")
        assert r.status_code == 200
        names = [p["name"] for p in r.json()["items"]]
        assert f"owned-{1 - idx}" not in names
        assert not any(n.startswith(f"t{1 - idx}-") for n in names)
        assert f"owned-{idx}" in names

    jobs = [(i, i % 2) for i in range(THREADS * ROUNDS)]
    with ThreadPoolExecutor(max_workers=THREADS) as pool:
        for f in [pool.submit(one, i, idx) for i, idx in jobs]:
            f.result()  # any assertion inside a worker fails the test

    with eng.connect() as c:
        rows = c.execute(text("SELECT p.name, p.account_id FROM projects p")).all()
    by_name = {name: acc for name, acc in rows}
    for i in range(THREADS * ROUNDS):
        assert by_name[f"t{i % 2}-{i}"] == tenants[i % 2]["account_id"]
    for i in range(2):
        assert by_name[f"owned-{i}"] == tenants[i]["account_id"]
    # nothing was created twice and nothing was attributed to the wrong account
    assert len(rows) == 2 + THREADS * ROUNDS
    with eng.connect() as c:
        counts = dict(c.execute(text("SELECT account_id, count(*) FROM projects GROUP BY account_id")).all())
    assert counts[tenants[0]["account_id"]] == 1 + sum(1 for i in range(THREADS * ROUNDS) if i % 2 == 0)
    assert counts[tenants[1]["account_id"]] == 1 + sum(1 for i in range(THREADS * ROUNDS) if i % 2 == 1)


def test_a_parallel_cross_account_read_never_answers_with_the_other_tenants_row(env):
    """The same question asked only as denials, many times at once: the answer is 404 every time, never 200."""
    eng, app, (a, b), client = env
    pid = client(a).post("/v1/projects", json={"name": "only-a"}, headers=a["headers"]).json()["id"]

    def read(_i: int) -> int:
        return client(b).get(f"/v1/projects/{pid}").status_code

    with ThreadPoolExecutor(max_workers=THREADS) as pool:
        codes = list(pool.map(read, range(THREADS * ROUNDS)))
    assert set(codes) == {404}
