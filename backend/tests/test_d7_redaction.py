"""D7: no key, raw prompt or source text reaches a log or a metric (NFR-007, TEST-003, TEST-012, Blueprint 06).

The planted values are canaries. Some match a known secret shape and some deliberately do not, because the
exact-value layer is the one that has to hold for a key nobody wrote a pattern for.
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from tests.test_api_flow import env  # noqa: F401
from tests.test_worker_attempts import T0, _queued  # noqa: F401

from tracex.agents.models.budget import ReviewBudget
from tracex.agents.models.gateway import ModelGateway
from tracex.agents.models.providers import ProviderOutput
from tracex.agents.models.selector import ModelSelector
from tracex.core.limits import load_limits
from tracex.core.model_connections import ModelConnection, ModelUsageRecord
from tracex.core.model_contracts import GenerationRequest, Usage
from tracex.deterministic.catalog import load_registry
from tracex.deterministic.dispatch.failure import STDERR_CLASSES, ToolFailure, failure_facts, stderr_class
from tracex.engine.run import Attempt, process_job
from tracex.infrastructure.observability import metrics
from tracex.infrastructure.observability.logging import (
    JsonFormatter,
    configure_logging,
    protect,
    redact_value,
    scrub,
)

KEY = "unshaped-provider-key-7f3a9c21"  # matches no secret pattern on purpose
PROMPT = "Review this handler: app.get('/admin', (req, res) => res.send(process.env.INTERNAL_TOKEN_VALUE_5521))"
SOURCE = "const customerRecord = loadPrivateCustomer('TXCANARY-source-9988');"
#: The model every request in this file names: the selector no longer picks one for a caller that names none (TX-006).
MODEL = next(iter(ModelSelector.load().profiles["openai"].models))
CONNECTION = ModelConnection("openai", "secret://test", "ready")


@pytest.fixture(autouse=True)
def restore_logging():  # type: ignore[no-untyped-def]
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    names = ("uvicorn", "uvicorn.error", "uvicorn.access")
    servers = {n: (logging.getLogger(n).handlers[:], logging.getLogger(n).propagate) for n in names}
    yield
    root.handlers[:], root.level = handlers, level
    for name, (h, p) in servers.items():
        logging.getLogger(name).handlers[:], logging.getLogger(name).propagate = h, p


def line(message: str, **fields: object) -> str:
    record = logging.LogRecord("t", logging.INFO, "f", 1, message, None, None)
    record.fields = fields
    return JsonFormatter().format(record)


# ---- the scrubber -------------------------------------------------------------------------------------------

def test_a_protected_value_is_scrubbed_everywhere_in_a_line_and_only_while_protected() -> None:
    assert KEY in line(f"before {KEY}"), "nothing protects it yet: no pattern knows this shape"
    with protect(KEY):
        out = line(f"calling with {KEY}", detail={"nested": [f"x {KEY} y"]}, plain=KEY)
        assert KEY not in out and "[REDACTED]" in out
    assert KEY in line(f"after {KEY}"), "the protection ends with the block"


def test_protection_ends_when_the_block_raises() -> None:
    with pytest.raises(RuntimeError), protect(KEY):
        raise RuntimeError("boom")
    assert KEY in scrub(KEY)


def test_two_holders_of_the_same_value_do_not_unprotect_each_other() -> None:
    with protect(KEY):
        with protect(KEY):
            pass
        assert KEY not in scrub(KEY), "the inner block ended, the outer one still holds it"
    assert KEY in scrub(KEY)


def test_values_too_short_to_scrub_safely_are_ignored() -> None:
    with protect("abc", "", None):
        assert scrub("abc def") == "abc def"


def test_a_value_with_quotes_and_newlines_is_scrubbed_in_its_json_escaped_form() -> None:
    value = 'line one "quoted"\nline two with the private part 5521'
    with protect(value):
        direct = line("event", payload=value)
        stringified = line("event", payload=SimpleNamespace(text=value))  # stringified by json.dumps, so only the last layer sees it
    for out in (direct, stringified):
        assert "private part 5521" not in out
        json.loads(out)  # still one valid JSON line


def test_the_longer_of_two_overlapping_values_is_removed_whole() -> None:
    inner, outer = "sharedprefix-12345", "sharedprefix-12345-and-the-rest-67890"
    with protect(inner, outer):
        assert scrub(f"a {outer} b") == "a [REDACTED] b"


def test_an_object_stringified_at_serialisation_cannot_carry_a_secret_out() -> None:
    class Holder:
        def __str__(self) -> str:
            return f"holder({KEY})"

    with protect(KEY):
        assert KEY not in line("event", thing=Holder())
    assert "TXCANARY-object-77aa77" not in line("event", thing=SimpleNamespace(v="TXCANARY-object-77aa77"))


def test_the_traceback_is_kept_with_its_frames_and_the_type_and_a_protected_value_in_it_is_scrubbed() -> None:
    """The stack is what a 500 needs to be diagnosable; the exception's text inside it is scrubbed like any message.

    The limit is the scrubber's own: a value that matches no known shape and that no caller declared with
    ``protect`` is not caught, exactly as it would not be caught in a message line.
    """
    with protect(KEY):
        try:
            raise ValueError(f"provider said {KEY}")
        except ValueError:
            record = logging.LogRecord("t", logging.ERROR, "f", 1, "failed", None, sys.exc_info())
        out = JsonFormatter().format(record)
    payload = json.loads(out)
    assert payload["exc_type"] == "ValueError"
    assert "Traceback (most recent call last)" in payload["traceback"] and "test_d7_redaction.py" in payload["traceback"]
    assert KEY not in out


@pytest.mark.parametrize("secret", [
    "sk-proj-abcdefghijklmnop1234", "sk-ant-api03-abcdefghijklmnopqrstu", "sk-or-v1-0123456789abcdef0123",
    "AIzaSyA-abcdefghijklmnopqrstuvwxyz0123", "ghp_abcdefghijklmnopqrstuvwxyz0123456789", "AKIAABCDEFGHIJKLMNOP",
    "Bearer abcdefghijklmnop.qrstuv", "-----BEGIN RSA PRIVATE KEY-----",
])
def test_every_provider_key_shape_is_scrubbed_without_being_protected(secret: str) -> None:
    assert secret not in line(f"value {secret}") and secret not in json.dumps(redact_value({"a": [secret]}))


@pytest.mark.parametrize("line_text,secret", [
    ("clone https://deploy:s3cretpass@github.com/acme/web.git", "s3cretpass"),
    ("password=hunter2hunter2", "hunter2hunter2"),
    ("api_key: abcdef123456", "abcdef123456"),
    ("AWS_SECRET_ACCESS_KEY=wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY", "wJalrXUtnFEMI"),
    ("secret_key: 1234567890abcdef", "1234567890abcdef"),
    ("Authorization: Basic dXNlcjpwYXNzd29yZA==", "dXNlcjpwYXNzd29yZA=="),
])
def test_unquoted_assignments_url_credentials_and_auth_schemes_are_scrubbed(line_text: str, secret: str) -> None:
    """The assignment pattern required quotes, so a shell export, a YAML line or a log field kept its value in the
    clear, and there was no shape at all for credentials inside a URL or for an Authorization scheme's value."""
    assert secret not in line(line_text)
    assert secret not in json.dumps(redact_value({"note": line_text}))


@pytest.mark.parametrize("name", ["api_key", "Authorization", "prompt", "raw_prompt", "source", "snippet", "password", "cookie"])
def test_sensitive_field_names_are_redacted_whatever_the_value(name: str) -> None:
    assert json.loads(line("event", **{name: "ordinary words"}))[name] == "[REDACTED]"


# ---- wiring -------------------------------------------------------------------------------------------------

def test_configure_logging_puts_the_redacting_formatter_on_the_root_and_the_server_loggers() -> None:
    server = logging.getLogger("uvicorn.error")
    server.handlers[:] = [logging.StreamHandler(io.StringIO())]  # what uvicorn installs for itself
    server.propagate = False
    stream = io.StringIO()
    configure_logging("INFO", stream)
    assert len(logging.getLogger().handlers) == 1 and isinstance(logging.getLogger().handlers[0].formatter, JsonFormatter)
    assert server.handlers == [] and server.propagate is True
    server.info("started with %s", "TXCANARY-uvicorn-3131")
    assert "TXCANARY" not in stream.getvalue() and json.loads(stream.getvalue())["logger"] == "uvicorn.error"


def test_the_api_the_worker_and_the_maintenance_pass_configure_logging_at_start(monkeypatch, tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Every process that can be started by hand configures logging before it can log: the API, the review worker and
    the maintenance pass, which is the only entrypoint that purges."""
    from tracex.api import main as api_main
    from tracex.worker import main as worker_main
    from tracex.worker import maintenance as maintenance_main

    seen: list[str] = []
    for module in (api_main, worker_main, maintenance_main):
        monkeypatch.setattr(module, "configure_logging", lambda level, _m=module.__name__: seen.append(_m))
    monkeypatch.setattr(api_main, "create_app", lambda *a, **k: "app")
    monkeypatch.setattr(worker_main, "run_once", Mock(side_effect=SystemExit))
    monkeypatch.setattr(maintenance_main, "run_pass", lambda *a, **k: maintenance_main.MaintenanceReport())
    monkeypatch.setenv("TRACEX_OBJECT_STORE_DIR", str(tmp_path))
    monkeypatch.setenv("TRACEX_SESSION_SECRET", "x" * 40)
    monkeypatch.setattr(sys, "argv", ["maintenance"])
    from tracex.core.settings import get_settings
    get_settings.cache_clear()
    try:
        assert api_main.create() == "app"
        with pytest.raises(SystemExit):
            worker_main.main()
        maintenance_main.main()
    finally:
        get_settings.cache_clear()
    assert seen == [api_main.__name__, worker_main.__name__, maintenance_main.__name__]


# ---- the gateway --------------------------------------------------------------------------------------------

def _gateway(adapter_generate, sink=None):  # type: ignore[no-untyped-def]
    adapter = SimpleNamespace(id="openai", remote_token_count=True, verify=AsyncMock(), count_tokens=AsyncMock(return_value=10),
                              generate=adapter_generate)
    secrets = Mock()
    secrets.get.return_value = KEY
    return ModelGateway(ModelSelector.load(), secrets, load_limits(), [adapter], usage_sink=sink), adapter


def _request() -> GenerationRequest:
    return GenerationRequest.model_validate({
        "provider": "openai", "model": MODEL,
        "messages": [{"role": "system", "content": "You judge findings."}, {"role": "user", "content": PROMPT}],
        "max_output_tokens": 16,
    })


def _run(gateway: ModelGateway):  # type: ignore[no-untyped-def]
    return asyncio.run(gateway.generate(CONNECTION, _request(), ReviewBudget(12, 24_000), uuid.uuid4()))


def test_a_provider_sdk_that_logs_the_key_and_the_prompt_is_scrubbed_while_the_call_is_in_flight() -> None:
    """The provider libraries log requests at debug level. That is the one place the gateway does not control."""
    stream = io.StringIO()
    configure_logging("DEBUG", stream)
    sdk = logging.getLogger("provider_sdk")

    async def generate(key, payload, timeout):  # type: ignore[no-untyped-def]
        sdk.debug("Request options: %s", {"headers": {"x-api-key": key}, "json": payload.messages[-1].content})
        sdk.debug("sending key %s then prompt %s", key, payload.messages[-1].content)
        return ProviderOutput("fine", Usage(input_tokens=10, output_tokens=5, total_tokens=15))

    gateway, _ = _gateway(generate)
    response = _run(gateway)
    out = stream.getvalue()
    assert response.status == "completed" and out.count("provider_sdk") == 2, "the SDK lines were written"
    assert KEY not in out and "INTERNAL_TOKEN_VALUE_5521" not in out and "/admin" not in out


def test_the_protection_is_released_after_the_call_whatever_its_outcome() -> None:
    async def fails(key, payload, timeout):  # type: ignore[no-untyped-def]
        raise RuntimeError(f"upstream echoed {key}")

    gateway, _ = _gateway(fails)
    response = _run(gateway)
    assert response.status == "error"
    assert KEY in scrub(KEY) and PROMPT in scrub(PROMPT), "nothing stays protected after the request"


def test_the_failure_path_logs_and_returns_neither_the_key_nor_the_prompt(caplog) -> None:  # type: ignore[no-untyped-def]
    records: list[ModelUsageRecord] = []

    async def fails(key, payload, timeout):  # type: ignore[no-untyped-def]
        raise RuntimeError(f"upstream echoed {key} and {payload.messages[-1].content}")

    gateway, _ = _gateway(fails, sink=records.append)
    with caplog.at_level(logging.DEBUG):
        response = _run(gateway)
    surfaces = [response.model_dump_json(), repr(response), repr(records), *[JsonFormatter().format(r) for r in caplog.records],
                *[r.getMessage() for r in caplog.records]]
    for surface in surfaces:
        assert KEY not in surface and "INTERNAL_TOKEN_VALUE_5521" not in surface and "/admin" not in surface
    assert records, "usage rows were written"


def test_a_verification_that_logs_the_key_is_scrubbed_too() -> None:
    stream = io.StringIO()
    configure_logging("DEBUG", stream)

    async def verify(key, model, timeout):  # type: ignore[no-untyped-def]
        logging.getLogger("provider_sdk").debug("auth header %s", key)

    gateway, adapter = _gateway(AsyncMock())
    adapter.verify = verify
    result = asyncio.run(gateway.verify(CONNECTION))
    assert result.status == "ready" and "auth header" in stream.getvalue()
    assert KEY not in stream.getvalue() and KEY in scrub(KEY)


# ---- the pipeline's own log ---------------------------------------------------------------------------------

def test_a_failed_run_logs_the_tool_status_and_never_the_tool_output(env, caplog, tmp_path) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    eng, job = _queued(env)

    class QuotingStore:
        def get(self, *_a, **_k):  # type: ignore[no-untyped-def]
            raise ToolFailure("tool_failed", f"semgrep: syntax error near {SOURCE}")

    with caplog.at_level(logging.DEBUG):
        result = process_job(Attempt(
                                          engine=eng,
                                          job=job,
                                          store=QuotingStore(),
                                          reg=load_registry(),
                                          limits=load_limits(),
                                          tool_root=Path("/tmp"),
                                          now=T0,
                                      ))
    assert result.startswith("failed:")
    failure = [r for r in caplog.records if r.getMessage().startswith("run failed")]
    assert failure and "tool_failed" in failure[0].getMessage()
    for record in caplog.records:
        assert "TXCANARY-source-9988" not in record.getMessage() and "TXCANARY" not in JsonFormatter().format(record)
    with eng.connect() as c:
        from sqlalchemy import text
        stored = " ".join(c.execute(text("SELECT row_to_json(s)::text FROM stage_runs s WHERE run_id=:r"), {"r": job.run_id}).scalars())
        stored += c.execute(text("SELECT row_to_json(r)::text FROM review_runs r WHERE id=:r"), {"r": job.run_id}).scalar_one()
    assert "failed" in stored, "the rows that were read are the run's own"
    assert "TXCANARY" not in stored


def test_a_failed_run_logs_the_runner_numbers_and_still_no_text(env, caplog) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    """The exit code, signal, time, peak memory and limit are logged so a flaky tool failure can be diagnosed. The
    runner's report also carries stderr, an error string and whatever else a tool printed: none of it may reach the log,
    even under a key that is allowed, and a non-number under an allowed key is dropped."""
    eng, job = _queued(env)
    outcome = {"status": "failed", "exit_code": 2, "signal": None, "elapsed_ms": 1234, "peak_rss_kb": 56789,
               "limits": {"memory_bytes": 8589934592}, "stderr_tail": f"syntax error near {SOURCE}", "error": SOURCE,
               "cpu_ms": SOURCE, "stdout_tail": SOURCE}
    facts = failure_facts(outcome)
    assert facts == {"exit_code": 2, "elapsed_ms": 1234, "peak_rss_kb": 56789, "memory_limit": 8589934592,
                     "stderr_class": STDERR_CLASSES.index(r"invalid|parse|syntax|config") + 1}
    assert failure_facts({"exit_code": SOURCE, "elapsed_ms": True, "limits": {"memory_bytes": SOURCE}}) == {"stderr_class": 0}
    assert stderr_class(None) == 0 and stderr_class("nothing recognisable") == 0
    assert stderr_class("Semgrep: rule timed out") == 1 and stderr_class("MemoryError") == 2
    assert ToolFailure("failed", SOURCE, {"exit_code": 2, "note": SOURCE}).facts == {"exit_code": 2}  # type: ignore[dict-item]

    class FailingStore:
        def get(self, *_a, **_k):  # type: ignore[no-untyped-def]
            raise ToolFailure("failed", f"semgrep: {SOURCE}", facts)

    with caplog.at_level(logging.DEBUG):
        process_job(Attempt(
                                 engine=eng,
                                 job=job,
                                 store=FailingStore(),
                                 reg=load_registry(),
                                 limits=load_limits(),
                                 tool_root=Path("/tmp"),
                                 now=T0,
                             ))
    failure = [r for r in caplog.records if r.getMessage().startswith("run failed")]
    assert failure and "exit_code" in failure[0].getMessage() and "1234" in failure[0].getMessage()
    for record in caplog.records:
        assert "TXCANARY" not in record.getMessage() and "TXCANARY" not in JsonFormatter().format(record)


# ---- metrics ------------------------------------------------------------------------------------------------

def test_a_metric_label_cannot_carry_content() -> None:
    metrics.reset()
    metrics.inc("model_calls_total", provider="openai", outcome="completed")
    assert metrics.snapshot() == {'model_calls_total{outcome="completed",provider="openai"}': 1.0}
    metrics.inc("m_total", profile="a", resource="b", provider="c", reason="d", code="e")  # names that merely contain a word are fine
    for labels in ({"prompt": "x"}, {"source": "x"}, {"api_key": "x"}, {"apikey": "x"}, {"file_content": "x"}, {"access_token": "x"},
                   {"raw_prompts": "x"}, {"Authorization": "x"}):
        with pytest.raises(ValueError):
            metrics.inc("m", **labels)
    for value in (KEY + " with spaces", "a" * 65, "", "line\nbreak", 'quo"te'):
        with pytest.raises(ValueError):
            metrics.inc("m", reason=value)
    with pytest.raises(ValueError):
        metrics.inc("Bad Name")
    with pytest.raises(ValueError):
        metrics.inc("m", run_id="r")
    assert sorted(metrics.snapshot()) == [
        'm_total{code="e",profile="a",provider="c",reason="d",resource="b"}',
        'model_calls_total{outcome="completed",provider="openai"}',
    ], "a refused label records nothing"
    metrics.reset()


# ---- the ADR-025 redaction gate: one planted value through every surface -----------------------------------

PLANTED = "TXCANARY-planted-secret-5150"


def test_a_planted_secret_in_source_reaches_no_log_row_report_or_status(fresh_db_url, tmp_path, caplog) -> None:  # type: ignore[no-untyped-def]
    """ADR-025 asks for a planted value to be followed through evidence, logs, model requests and the export.

    No analyser rule matches this file, so the run publishes a report with no finding: the point is that the
    value, which the pipeline reads (it is indexed and inventoried), is held by nothing it stores or logs.
    The model-request surface is covered by test_d7_model_scope, since no running code builds one yet.
    """
    import io as _io
    import zipfile
    from datetime import UTC, datetime

    from alembic import command
    from sqlalchemy import create_engine, text
    from tests.conftest import alembic_config
    from tests.helpers import make_world, pin_scope

    from tracex.infrastructure.jobs import leases
    from tracex.infrastructure.storage.objects import LocalObjectStore

    now = datetime(2026, 1, 1, tzinfo=UTC)
    command.upgrade(alembic_config(fresh_db_url), "head")
    eng = create_engine(fresh_db_url)
    world = make_world(eng, with_job=True)
    buf = _io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("src/config.js", f"const apiKey = '{PLANTED}';\nmodule.exports = {{ apiKey }};\n")
        z.writestr("README.md", f"token {PLANTED}\n")
    store = LocalObjectStore(tmp_path / "obj")
    key = f"projects/{world['project_id']}/artifacts/a.zip"
    stored = store.put(key, buf.getvalue())
    with eng.begin() as c:
        art = c.execute(text("INSERT INTO artifacts(project_id,asset_id,kind,label) VALUES (:p,:a,'zip','x') RETURNING id"),
                        {"p": world["project_id"], "a": world["asset_id"]}).scalar_one()
        version = c.execute(
            text("INSERT INTO artifact_versions(project_id,artifact_id,object_key,object_version,digest,size_bytes) "
                 "VALUES (:p,:a,:k,:v,:d,:s) RETURNING id"),
            {"p": world["project_id"], "a": art, "k": key, "v": stored.version, "d": stored.digest,
             "s": stored.size}).scalar_one()
        pin_scope(c, project_id=world["project_id"], run_id=world["run_id"], artifact_version_id=version)
        job = leases.claim_next(c, "w1", now, 60)
    with caplog.at_level(logging.DEBUG):
        state = process_job(Attempt(
                                         engine=eng,
                                         job=job,
                                         store=store,
                                         reg=load_registry(),
                                         limits=load_limits(),
                                         tool_root=Path("/tmp/no-tools"),
                                         now=now,
                                     ))
    # The secrets check reads every file now, so a run whose tool root has no binaries cannot be complete: the check
    # that should have run did not, and the report says so. That is the honest state; what this test guards is what
    # the planted value must never reach, and that assertion is unchanged below.
    assert state == "partial", state
    with eng.connect() as c:
        tables = c.execute(text("SELECT tablename FROM pg_tables WHERE schemaname='public'")).scalars().all()
        dump = []
        for table in tables:
            dump.extend(c.execute(text(f'SELECT row_to_json(t)::text FROM "{table}" t')).scalars())  # noqa: S608 - names from pg_tables
        report = c.execute(text("SELECT payload_ref FROM reports")).scalar_one()
    assert "reports" in tables and len(dump) > 10 and f'"status":"{state}"' in report, "the dump covers the run's own rows"
    assert not [row for row in dump if PLANTED in row], "no table holds the planted value"
    assert PLANTED not in report
    for record in caplog.records:
        assert PLANTED not in record.getMessage() and PLANTED not in JsonFormatter().format(record)
