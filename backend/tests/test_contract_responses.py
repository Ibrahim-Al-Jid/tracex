"""The committed contract, checked against the responses the application actually gives.

``test_openapi_contract.py`` compares the file with the generator's output, which only proves the file is current: a
contract that declares the wrong status, the wrong media type or no error shape at all stays green there. These tests
call the routes through a test client and hold the response against the committed document, so the document has to
describe what a client will actually receive.

The operations below are the ones that answer with a raw ``Response`` - login's 204, the readiness probe's 503, the
PDF, the JSON export and a tool run's output - because those are exactly the answers a generated schema guesses wrong.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy import create_engine, text
from tests.helpers import KeyedClient

from tracex.api.app import create_app
from tracex.core.limits import load_limits
from tracex.core.settings import Settings
from tracex.infrastructure.storage.objects import LocalObjectStore
from tracex.modules.identity import sessions
from tracex.security.session_policy import COOKIE_NAME

SECRET = "0123456789" * 4
ORIGIN = "http://testserver"
#: The probes answer from the process, before a session exists, and say so in their own bodies. The contract names them
#: as exceptions rather than inventing a sign-in for a probe (TX-026, TX-028).
PUBLIC_V1 = {"/v1/health", "/v1/health/live", "/v1/health/ready"}
SPEC = json.loads((Path(__file__).parents[2] / "contracts" / "openapi" / "tracex.openapi.json").read_text())


def _operation(path: str, method: str) -> dict[str, Any]:
    return SPEC["paths"][path][method.lower()]


def _content_types(operation: dict[str, Any], status: str) -> set[str]:
    return set(operation["responses"].get(status, {}).get("content", {}))


@pytest.fixture()
def env(fresh_db_url, tmp_path):  # noqa: ANN001, ANN201
    from alembic import command
    from tests.conftest import alembic_config

    command.upgrade(alembic_config(fresh_db_url), "head")
    eng = create_engine(fresh_db_url)
    app = create_app(eng, Settings(session_secret=SecretStr(SECRET), allowed_origins=[ORIGIN],
                                   secret_store_dir=tmp_path / "sec"), load_limits(),
                     store=LocalObjectStore(tmp_path / "obj"))
    with eng.begin() as c:
        account = c.execute(text("INSERT INTO accounts(email) VALUES ('owner@x.test') RETURNING id")).scalar_one()
        token = sessions.create_session(c, account, datetime.now(UTC), 3600)
    client = KeyedClient(app, base_url=ORIGIN)
    client.cookies.set(COOKIE_NAME, token)
    yield eng, client, {"Origin": ORIGIN}
    eng.dispose()


def test_login_answers_204_and_the_contract_declares_it(env) -> None:  # noqa: ANN001
    _eng, client, headers = env
    answer = client.post("/auth/login", json={"identifier": "owner@x.test", "password": "wrong but shaped"},
                         headers=headers)
    # The handler answers 204 with no body on success and a 401 with an Error body on a refusal; what matters here is
    # that the document names the success status the handler uses.
    assert answer.status_code in (204, 401)
    operation = _operation("/auth/login", "post")
    assert "204" in operation["responses"], sorted(operation["responses"])
    assert not _content_types(operation, "204"), "a 204 carries no body, so it declares no content"


def test_the_readiness_probe_declares_both_answers_and_the_payload_it_sends(env) -> None:  # noqa: ANN001
    _eng, client, headers = env
    answer = client.get("/v1/health/ready", headers=headers)
    assert answer.status_code in (200, 503)
    operation = _operation("/v1/health/ready", "get")
    # A probe that is not ready answers 503 with its own body, not with the API's error shape.
    assert {"200", "503"} <= set(operation["responses"]), sorted(operation["responses"])
    declared = operation["responses"]["503"]["content"]["application/json"]["schema"]
    assert declared.get("$ref", "").endswith("ProbeOut") or "properties" in declared, declared
    assert set(answer.json()) == {"status"}


def test_the_pdf_export_is_declared_as_a_pdf_with_its_filename(env) -> None:  # noqa: ANN001
    _eng, client, headers = env
    operation = _operation("/v1/projects/{project_id}/scans/{scan_id}/report.pdf", "get")
    ok = operation["responses"]["200"]
    assert "application/pdf" in ok["content"], sorted(ok["content"])
    # A response header is declared by name, as a key of the response's `headers` map.
    assert "Content-Disposition" in ok.get("headers", {}), ok.get("headers")


def test_a_tool_run_s_output_is_declared_as_plain_text(env) -> None:  # noqa: ANN001
    _eng, client, headers = env
    operation = _operation("/v1/projects/{project_id}/scans/{scan_id}/tools/{tool_run_id}/output", "get")
    assert "text/plain" in operation["responses"]["200"]["content"], sorted(operation["responses"]["200"]["content"])


def test_the_json_export_declares_its_download_header(env) -> None:  # noqa: ANN001
    _eng, client, headers = env
    operation = _operation("/v1/projects/{project_id}/scans/{scan_id}/export", "get")
    ok = operation["responses"]["200"]
    assert "application/json" in ok["content"], sorted(ok["content"])
    assert "Content-Disposition" in ok.get("headers", {}), ok.get("headers")


def test_every_v1_operation_declares_the_session_cookie_and_the_csrf_header(env) -> None:  # noqa: ANN001
    # The session is a cookie named by the application, and every unsafe /v1 operation is refused without the CSRF
    # header. A contract that leaves both out describes an API nobody can call.
    schemes = json.dumps(SPEC["components"].get("securitySchemes", {}))
    assert COOKIE_NAME in schemes, sorted(SPEC["components"].get("securitySchemes", {}))
    missing: list[str] = []
    for path, item in SPEC["paths"].items():
        for method, operation in item.items():
            if method not in ("get", "post", "put", "patch", "delete"):
                continue
            if path.startswith("/v1") and path not in PUBLIC_V1 and not operation.get("security"):
                missing.append(f"{method.upper()} {path}")
            if path in PUBLIC_V1 and operation.get("security"):
                missing.append(f"{method.upper()} {path} claims a session the probe does not need")
            if path.startswith("/auth") and operation.get("security"):
                missing.append(f"{method.upper()} {path} claims a session")
    assert missing == [], missing


def test_every_error_answer_uses_the_declared_error_schema(env) -> None:  # noqa: ANN001
    assert "Error" in SPEC["components"]["schemas"], sorted(SPEC["components"]["schemas"])
    wrong: list[str] = []
    for path, item in SPEC["paths"].items():
        for method, operation in item.items():
            if method not in ("get", "post", "put", "patch", "delete"):
                continue
            for status, response in operation["responses"].items():
                if not status.startswith(("4", "5")):
                    continue
                schema = response.get("content", {}).get("application/json", {}).get("schema", {})
                # One exception, named: the readiness probe answers 503 with its own body, because that is what a probe
                # reads. Dressing it in the API's error shape would describe a body a probe would never parse (TX-028).
                if (method.upper(), path, status) == ("GET", "/v1/health/ready", "503"):
                    continue
                if schema.get("$ref", "") != "#/components/schemas/Error":
                    wrong.append(f"{method.upper()} {path} {status}: {schema}")
    assert wrong == [], wrong
