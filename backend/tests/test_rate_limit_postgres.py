"""Rate limiter counters in PostgreSQL (ADR-016, "Rate limiter"): shared across processes, atomic, fail closed."""
from __future__ import annotations

import threading

import pytest
from alembic import command
from pydantic import SecretStr
from sqlalchemy import create_engine, text
from tests.conftest import alembic_config
from tests.helpers import KeyedClient

from tracex.api.app import create_app
from tracex.api.errors import status_for
from tracex.core.errors import QuotaExceeded, Unavailable
from tracex.core.limits import load_limits
from tracex.core.settings import Settings
from tracex.security.rate_limit import DEFAULT_RULES, KEY_MAX_LENGTH, PostgresRateLimiter, RateLimiter

ORIGIN = "https://localhost"


@pytest.fixture()
def engine(fresh_db_url):
    command.upgrade(alembic_config(fresh_db_url), "head")
    eng = create_engine(fresh_db_url, pool_size=20)
    yield eng
    eng.dispose()


def spend(limiter, action: str, key: str, times: int) -> int:
    """How many of ``times`` consecutive calls were admitted."""
    admitted = 0
    for _ in range(times):
        try:
            limiter.check(action, key)
            admitted += 1
        except QuotaExceeded:
            pass
    return admitted


def test_burst_then_refusal_then_refill(engine) -> None:
    t = [1000.0]
    rl = PostgresRateLimiter(engine, {"a": (2, 10.0)}, clock=lambda: t[0])
    rl.check("a", "k")
    rl.check("a", "k")
    with pytest.raises(QuotaExceeded) as exc:
        rl.check("a", "k")
    assert status_for(exc.value) == 429 and exc.value.retryable
    t[0] += 9.0
    with pytest.raises(QuotaExceeded):
        rl.check("a", "k")
    t[0] += 1.0  # ten seconds since the second spend: one whole token is back
    rl.check("a", "k")
    with pytest.raises(QuotaExceeded):
        rl.check("a", "k")


def test_a_refused_call_does_not_lose_the_refill_it_would_have_earned(engine) -> None:
    t = [0.0]
    rl = PostgresRateLimiter(engine, {"a": (1, 10.0)}, clock=lambda: t[0])
    rl.check("a", "k")
    t[0] = 5.0
    with pytest.raises(QuotaExceeded):
        rl.check("a", "k")
    t[0] = 10.0  # ten seconds after the spend, not after the refused call
    rl.check("a", "k")


def test_refill_is_capped_at_the_burst(engine) -> None:
    t = [0.0]
    rl = PostgresRateLimiter(engine, {"a": (3, 1.0)}, clock=lambda: t[0])
    rl.check("a", "k")
    t[0] = 10_000.0
    assert spend(rl, "a", "k", 10) == 3


def test_keys_and_actions_have_their_own_buckets(engine) -> None:
    rl = PostgresRateLimiter(engine, {"a": (1, 60.0), "b": (1, 60.0)}, clock=lambda: 0.0)
    rl.check("a", "one")
    rl.check("a", "two")
    rl.check("b", "one")
    with pytest.raises(QuotaExceeded):
        rl.check("a", "one")


def test_it_matches_the_in_process_reference_step_by_step(engine) -> None:
    t = [0.0]
    rules = {"a": (3, 2.5)}
    pg = PostgresRateLimiter(engine, rules, clock=lambda: t[0])
    ref = RateLimiter(rules, clock=lambda: t[0])
    for step in range(60):
        t[0] += (step % 7) * 0.9
        a, b = spend(pg, "a", "k", 1), spend(ref, "a", "k", 1)
        assert a == b, f"step {step} at t={t[0]}"


def test_two_processes_share_one_bucket(engine) -> None:
    """Two limiter objects on one database stand for two API workers or instances: the burst is spent once."""
    first = PostgresRateLimiter(engine, {"login": (3, 60.0)}, clock=lambda: 0.0)
    second = PostgresRateLimiter(create_engine(engine.url), {"login": (3, 60.0)}, clock=lambda: 0.0)
    assert spend(first, "login", "1.2.3.4", 2) == 2
    assert spend(second, "login", "1.2.3.4", 2) == 1  # one token was left, not three
    assert spend(first, "login", "1.2.3.4", 1) == 0
    # The in-process limiter shows why this matters: each object would have admitted the whole burst.
    solo = [RateLimiter({"login": (3, 60.0)}, clock=lambda: 0.0) for _ in range(2)]
    assert sum(spend(s, "login", "1.2.3.4", 3) for s in solo) == 6


def test_concurrent_callers_cannot_overspend(engine) -> None:
    limiters = [PostgresRateLimiter(engine, {"a": (5, 3600.0)}) for _ in range(4)]  # the database clock, as in production
    admitted: list[int] = []
    barrier = threading.Barrier(16)

    def worker(i: int) -> None:
        barrier.wait()
        admitted.append(spend(limiters[i % 4], "a", "hot", 5))

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(16)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    assert sum(admitted) == 5  # 80 attempts, 5 tokens, an hour to refill


def test_default_clock_is_the_database_clock(engine) -> None:
    rl = PostgresRateLimiter(engine, {"a": (2, 3600.0)})
    assert spend(rl, "a", "k", 5) == 2


def test_attempts_inside_a_failed_request_still_count(engine, tmp_path) -> None:
    """The login limiter runs in the request, which rolls back on a 401. The count must survive that."""
    def app():
        settings = Settings(session_secret=SecretStr("l" * 40), allowed_origins=[ORIGIN],
                            secret_store_dir=tmp_path / "sec", object_store_dir=tmp_path / "obj")
        return create_app(create_engine(engine.url), settings, load_limits())  # the default limiter: Postgres

    burst = DEFAULT_RULES["login"][0]
    one, two = KeyedClient(app(), base_url=ORIGIN), KeyedClient(app(), base_url=ORIGIN)  # two API instances
    codes = []
    for i in range(burst + 2):
        client = one if i % 2 == 0 else two
        r = client.post("/auth/login", json={"email": "nobody@x.test", "password": "wrong-password-123"},
                        headers={"Origin": ORIGIN})
        codes.append(r.status_code)
    assert codes[:burst] == [401] * burst
    assert codes[burst:] == [429, 429]
    # The failed attempts are what filled the bucket, and they were rolled back with their requests.
    with engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM rate_limit_buckets WHERE action='login'")).scalar_one() == 1


def test_an_unreachable_store_refuses_requests_instead_of_admitting_them(tmp_path) -> None:
    dead = create_engine("postgresql+psycopg://nobody:nothing@127.0.0.1:1/none", connect_args={"connect_timeout": 1})
    rl = PostgresRateLimiter(dead, {"a": (5, 1.0)})
    with pytest.raises(Unavailable) as exc:
        rl.check("a", "k")
    assert status_for(exc.value) == 503 and exc.value.code == "rate_limit_unavailable" and exc.value.retryable


def test_over_long_keys_are_hashed_not_rejected(engine) -> None:
    rl = PostgresRateLimiter(engine, {"a": (1, 3600.0)}, clock=lambda: 0.0)
    long_key = "x" * (KEY_MAX_LENGTH + 50)
    rl.check("a", long_key)
    with pytest.raises(QuotaExceeded):
        rl.check("a", long_key)
    with engine.connect() as c:
        stored = c.execute(text("SELECT bucket_key FROM rate_limit_buckets")).scalar_one()
    assert stored.startswith("sha256:") and len(stored) <= KEY_MAX_LENGTH


def test_sweep_removes_only_buckets_that_are_full_again(engine) -> None:
    t = [0.0]
    rl = PostgresRateLimiter(engine, {"a": (2, 10.0)}, clock=lambda: t[0])
    rl.check("a", "old")
    t[0] = 15.0
    rl.check("a", "recent")
    t[0] = 25.0  # "old" last changed 25 s ago, longer than the 20 s a full refill takes; "recent" 10 s ago
    assert rl.sweep() == 1
    with engine.connect() as c:
        assert [r[0] for r in c.execute(text("SELECT bucket_key FROM rate_limit_buckets"))] == ["recent"]
    # Dropping a full bucket changes nothing: the next call finds a fresh, full one.
    assert spend(rl, "a", "old", 5) == 2


def test_the_sweep_runs_by_itself(engine) -> None:
    t = [0.0]
    rl = PostgresRateLimiter(engine, {"a": (1, 1.0)}, clock=lambda: t[0])
    rl.check("a", "stale")
    t[0] = 100.0
    for i in range(255):
        rl.check("a", f"k{i}")  # call 256 in total triggers the sweep
    with engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM rate_limit_buckets WHERE bucket_key='stale'")).scalar_one() == 0


def test_rules_must_be_usable() -> None:
    for bad in ({"a": (0, 1.0)}, {"a": (1, 0.0)}):
        with pytest.raises(ValueError):
            RateLimiter(bad)
        with pytest.raises(ValueError):
            PostgresRateLimiter(None, bad)  # type: ignore[arg-type]


def test_table_is_unlogged_and_not_project_data(engine) -> None:
    with engine.connect() as c:
        assert c.execute(text("SELECT relpersistence FROM pg_class WHERE relname='rate_limit_buckets'")).scalar_one() == "u"
