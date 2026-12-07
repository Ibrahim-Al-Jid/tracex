"""Unit and integration tests for leases, registry, archive validation, object store, redaction, sessions, OIDC."""
from __future__ import annotations

import io
import logging
import zipfile
from datetime import UTC, datetime, timedelta

import pytest
from alembic import command
from sqlalchemy import create_engine, text
from tests.conftest import alembic_config
from tests.helpers import make_world

from tracex.core.errors import QuotaExceeded
from tracex.core.limits import load_limits
from tracex.infrastructure.jobs import leases
from tracex.infrastructure.observability.logging import JsonFormatter
from tracex.infrastructure.storage.objects import LocalObjectStore, ObjectStoreError
from tracex.intelligence.tools.registry import load_registry
from tracex.modules.identity import sessions
from tracex.modules.ingestion.snapshot import extract_zip
from tracex.modules.ingestion.validators.archive import ArchiveRejected, validate_zip
from tracex.security.rate_limit import RateLimiter

K = "projects/00000000-0000-0000-0000-000000000001/artifacts/a.zip"
NOW = datetime(2026, 1, 1, tzinfo=UTC)


def _zip(entries: dict[str, bytes]) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for k, v in entries.items():
            z.writestr(k, v)
    return b.getvalue()


@pytest.fixture()
def engine(fresh_db_url):
    command.upgrade(alembic_config(fresh_db_url), "head")
    e = create_engine(fresh_db_url)
    yield e
    e.dispose()


def test_registry_valid_and_dangling_detected(tmp_path):
    assert load_registry().errors == []
    import shutil

    from tracex.core.limits import repo_root
    for d in ("engine", "capabilities", "rules"):
        if (repo_root() / d).is_dir():  # capabilities/ goes away when the last check has moved
            shutil.copytree(repo_root() / d, tmp_path / d)
    shutil.rmtree(tmp_path / "engine" / "checks" / "CAP-WK-001-express-session")
    errs = load_registry(tmp_path).errors
    assert any("dangling capability" in e for e in errs)


def test_lease_claim_fencing_and_reclaim(engine):
    make_world(engine, with_job=True)
    with engine.begin() as c:
        a = leases.claim_next(c, "w1", NOW, 60)
    assert a and a.generation == 1
    with engine.begin() as c:
        assert leases.claim_next(c, "w2", NOW, 60) is None  # not expired
    later = NOW + timedelta(seconds=120)
    with engine.begin() as c:
        b = leases.claim_next(c, "w2", later, 60)
    assert b and b.generation == 2 and b.attempt == a.attempt + 1
    with pytest.raises(leases.StaleLease), engine.begin() as c:
        leases.finish(c, a, "succeeded")  # stale worker cannot write
    with engine.begin() as c:
        leases.finish(c, b, "succeeded")
    with pytest.raises(leases.StaleLease), engine.begin() as c:
        leases.finish(c, b, "succeeded")  # duplicate finalization refused


def test_concurrent_claims_are_exclusive(engine):
    make_world(engine, with_job=True)
    c1, c2 = engine.connect(), engine.connect()
    t1, t2 = c1.begin(), c2.begin()
    a = leases.claim_next(c1, "w1", NOW, 60)
    b = leases.claim_next(c2, "w2", NOW, 60)  # SKIP LOCKED
    assert a is not None and b is None
    t1.commit()
    t2.rollback()
    c1.close()
    c2.close()


def test_sessions_hash_only_expiry_revoke(engine):
    w = make_world(engine)
    with engine.begin() as c:
        tok = sessions.create_session(c, w["account_id"], NOW, 100)
        stored = c.execute(text("SELECT token_hash FROM sessions")).scalar_one()
        assert tok not in stored and len(stored) == 64
        p = sessions.resolve(c, tok, NOW)
        assert p and p.account_id == w["account_id"]
        assert sessions.resolve(c, tok, NOW + timedelta(seconds=101)) is None
        assert sessions.resolve(c, "garbage", NOW) is None
        sessions.revoke(c, p.token_hash, NOW)
        assert sessions.resolve(c, tok, NOW) is None


def test_archive_negatives():
    lim = load_limits()
    ok = validate_zip(_zip({"a/b.js": b"x=1"}), lim)
    assert [e.path for e in ok.entries] == ["a/b.js"]
    for bad in ("../x", "/abs", "a/../../x", "C:/x", "a\\..\\x"):
        with pytest.raises(ArchiveRejected):
            validate_zip(_zip({bad: b"x"}), lim)
    with pytest.raises(ArchiveRejected):
        validate_zip(b"not a zip", lim)
    bomb = _zip({"z": b"0" * 50_000_000})
    with pytest.raises(ArchiveRejected):
        validate_zip(bomb, lim.model_copy(update={"zip_max_compression_ratio": 10}))


def test_extract_deterministic(tmp_path):
    lim = load_limits()
    data = _zip({"b.js": b"2", "a.js": b"1"})
    s1 = extract_zip(data, tmp_path / "1", lim)
    s2 = extract_zip(data, tmp_path / "2", lim)
    assert s1.normalized_digest == s2.normalized_digest
    assert (tmp_path / "1" / "a.js").read_bytes() == b"1"


def test_object_store_immutable_versions(tmp_path):
    s = LocalObjectStore(tmp_path)
    o1 = s.put(K, b"one")
    o2 = s.put(K, b"two")
    assert o1.version != o2.version
    assert s.get(K, o1.version) == b"one" and s.get(K, o2.version) == b"two"
    with pytest.raises(ObjectStoreError):
        s.put("projects/x/../escape", b"x")


def test_log_redaction_canary():
    rec = logging.LogRecord("t", logging.INFO, "f", 1, "login", None, None)
    rec.fields = {"password": "TXCANARY-secret", "token": "TXCANARY-t", "ok": "fine"}
    out = JsonFormatter().format(rec)
    assert "TXCANARY" not in out and "fine" in out


def test_rate_limiter():
    t = [0.0]
    rl = RateLimiter({"a": (2, 10.0)}, clock=lambda: t[0])
    rl.check("a", "k")
    rl.check("a", "k")
    with pytest.raises(QuotaExceeded):
        rl.check("a", "k")
    t[0] = 11.0
    rl.check("a", "k")
