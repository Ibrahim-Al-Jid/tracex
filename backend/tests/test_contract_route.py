"""The contract route: a document arrives as a stream and leaves as an artifact version (E1.2).

Five idempotency behaviours are asserted separately, because they are five different answers and a client author
guessing at them is how a retry becomes a duplicate: same key and same body replays, same key with only the `label`
changed is a 409 because the label is part of the fingerprint, same key and a different body is a 409 through the shared
`Conflict`, a new key with identical bytes is a new version and not a conflict, and duplicate bytes alone are never a
conflict.
"""

from __future__ import annotations

import hashlib

from tests.test_api_flow import env, setup_project, zip_bytes  # noqa: F401  the API world

import json as json_module
import types

from tracex.api.idempotency import REPLAYED_HEADER
from tracex.core.limits import load_limits
from tracex.modules.intake import documents

CONTRACT = b'{"openapi": "3.1.0", "info": {"title": "acme", "version": "1"}, "paths": {}}'
REMOTE = b'{"openapi": "3.1.0", "paths": {"/x": {"$ref": "https://elsewhere.example/x.json"}}}'


def _asset(cl, h, pid: str, kind: str = "url") -> str:  # noqa: ANN001
    identifier = "https://api.example.com/openapi.json" if kind == "url" else "acme-contract"
    made = cl.post(f"/v1/projects/{pid}/assets", json={"identifier": identifier, "kind": kind}, headers=h)
    assert made.status_code == 201, made.text
    return made.json()["id"]


def _post(cl, h, pid: str, asset: str, body: bytes, key: str, label: str = "acme-api"):  # noqa: ANN001, ANN202
    return cl.post(f"/v1/projects/{pid}/assets/{asset}/contracts", params={"label": label},
                   content=body, headers={**h, "Idempotency-Key": key, "Content-Type": "application/json"})


def test_a_contract_is_stored_as_an_artifact_version(env) -> None:  # noqa: F811
    _eng, _store, login = env
    cl, h = login("contract-store")
    pid, _a, _c, _d = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    asset = _asset(cl, h, pid)

    made = _post(cl, h, pid, asset, CONTRACT, "contract-key-0001")

    assert made.status_code == 201, made.text
    body = made.json()
    assert body["digest"] == hashlib.sha256(CONTRACT).hexdigest()
    assert body["size_bytes"] == len(CONTRACT)
    assert body["label"] == "acme-api"


def test_the_same_key_and_body_replays_and_creates_no_second_version(env) -> None:  # noqa: F811
    _eng, _store, login = env
    cl, h = login("contract-replay")
    pid, _a, _c, _d = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    asset = _asset(cl, h, pid)

    first = _post(cl, h, pid, asset, CONTRACT, "contract-key-0002")
    again = _post(cl, h, pid, asset, CONTRACT, "contract-key-0002")

    assert first.status_code == 201, first.text
    assert again.status_code == 201
    assert again.headers.get(REPLAYED_HEADER) == "true"
    assert again.json()["id"] == first.json()["id"]


def test_the_same_key_with_a_different_body_is_a_conflict(env) -> None:  # noqa: F811
    _eng, _store, login = env
    cl, h = login("contract-key-conflict")
    pid, _a, _c, _d = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    asset = _asset(cl, h, pid)

    assert _post(cl, h, pid, asset, CONTRACT, "contract-key-0003").status_code == 201
    other = _post(cl, h, pid, asset, CONTRACT + b" ", "contract-key-0003")

    assert other.status_code == 409, other.text
    assert other.json()["code"] == "conflict"


def test_the_same_key_with_only_the_label_changed_is_a_conflict(env) -> None:  # noqa: F811
    """``label`` is part of the fingerprint: the same bytes under a new name is a different request, not a replay.

    The alternative is answering the first name back to a caller who asked for the second, which is the one wrong answer
    here - it looks like a successful rename and is not one.
    """
    _eng, _store, login = env
    cl, h = login("contract-label-conflict")
    pid, _a, _c, _d = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    asset = _asset(cl, h, pid)

    first = _post(cl, h, pid, asset, CONTRACT, "contract-key-0006")
    renamed = _post(cl, h, pid, asset, CONTRACT, "contract-key-0006", label="acme-api-v2")

    assert first.status_code == 201, first.text
    assert renamed.status_code == 409, renamed.text
    assert renamed.json()["code"] == "conflict"
    assert REPLAYED_HEADER not in renamed.headers


def test_a_new_key_with_identical_bytes_creates_a_version_and_is_not_a_conflict(env) -> None:  # noqa: F811
    """Duplicate bytes alone are not a conflict: a second version under a new key is a legitimate second statement."""
    _eng, _store, login = env
    cl, h = login("contract-new-key")
    pid, _a, _c, _d = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    asset = _asset(cl, h, pid)

    first = _post(cl, h, pid, asset, CONTRACT, "contract-key-0004")
    second = _post(cl, h, pid, asset, CONTRACT, "contract-key-0005")

    assert (first.status_code, second.status_code) == (201, 201), (first.text, second.text)
    assert first.json()["id"] != second.json()["id"]
    assert first.json()["digest"] == second.json()["digest"]


def test_a_reference_that_leaves_the_document_is_refused(env) -> None:  # noqa: F811
    _eng, _store, login = env
    cl, h = login("contract-remote-ref")
    pid, _a, _c, _d = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    asset = _asset(cl, h, pid)

    refused = _post(cl, h, pid, asset, REMOTE, "contract-key-0006")

    assert refused.status_code == 422, refused.text
    assert refused.json()["code"] == "unprocessable"


def test_a_contract_does_not_attach_to_a_source_asset(env) -> None:  # noqa: F811
    _eng, _store, login = env
    cl, h = login("contract-wrong-kind")
    pid, source, _c, _d = setup_project(cl, h, zip_bytes({"a.js": b"1"}))

    refused = _post(cl, h, pid, source, CONTRACT, "contract-key-0007")

    assert refused.status_code == 422, refused.text


def test_a_body_over_the_cap_is_refused_with_413_and_the_limit_is_named(env) -> None:  # noqa: F811
    """The body is past `openapi_or_policy_bytes`, and the answer names that limit and its number.

    The two bounds this route sits behind are different sizes, so which one answers is the thing being tested. The
    envelope's JSON bound would answer with a sentence that names nothing; the route's own cap is the one that applies
    to a streamed document. Since the envelope counts a streamed route against that cap, the answer comes from the
    envelope and still names the cap - `test_the_envelope_names_the_cap_that_refused_it` pins the sentence.
    """
    _eng, _store, login = env
    cl, h = login("contract-over-cap")
    pid, _a, _c, _d = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    asset = _asset(cl, h, pid)
    cap = load_limits().openapi_or_policy_bytes

    refused = _post(cl, h, pid, asset, b" " * (cap + 1), "contract-key-0008")

    assert refused.status_code == 413, refused.text
    body = refused.json()
    assert body["code"] == "limit_exceeded"
    assert str(cap) in body["message"], body["message"]
    assert "openapi_or_policy_bytes" in body["message"], body["message"]


def test_the_envelope_names_the_cap_that_refused_it(env) -> None:  # noqa: F811
    """A streamed body over its cap is refused by the envelope, and the sentence names the cap and its key.

    Before the envelope counted this path, the route's spooler produced this answer and the envelope produced a
    sentence naming nothing. Both bounds were in the tree and only one of them was measured here.
    """
    _eng, _store, login = env
    cl, h = login("contract-envelope-names-cap")
    pid, _a, _c, _d = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    asset = _asset(cl, h, pid)
    cap = load_limits().openapi_or_policy_bytes

    refused = _post(cl, h, pid, asset, b" " * (cap + 1), "contract-key-0011")

    assert refused.status_code == 413, refused.text
    assert refused.json()["message"] == f"Request body is larger than {cap} bytes (openapi_or_policy_bytes)."


def test_a_document_above_the_json_body_bound_is_accepted(env) -> None:  # noqa: F811
    """2 MiB is over `max_json_body_bytes` and under `openapi_or_policy_bytes`: the intake cap is the one that applies.

    Before this, the envelope refused it, so the configured cap for a contract was a number no request could reach.
    """
    _eng, _store, login = env
    cl, h = login("contract-above-json-bound")
    pid, _a, _c, _d = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    asset = _asset(cl, h, pid)
    filler = b"a" * (2 * 1024 * 1024)
    document = b'{"openapi": "3.1.0", "info": {"title": "' + filler + b'", "version": "1"}, "paths": {}}'

    made = _post(cl, h, pid, asset, document, "contract-key-0009")

    assert made.status_code == 201, made.text[:300]
    assert made.json()["size_bytes"] == len(document)


def test_a_chunked_body_over_the_cap_is_refused_by_the_count(env) -> None:  # noqa: F811
    """No `Content-Length` to read, so the count is the only thing that can refuse it, and the count refuses it.

    The envelope counts this path against the route's configured cap rather than exempting it, so a chunked body is
    stopped at the cap by the bytes that arrived. The route's spooler still bounds a direct call, which
    `test_intake_limit_refusal.py` covers without a database.
    """
    _eng, _store, login = env
    cl, h = login("contract-chunked-over-cap")
    pid, _a, _c, _d = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    asset = _asset(cl, h, pid)
    cap = load_limits().openapi_or_policy_bytes

    def chunks():  # noqa: ANN202
        sent = 0
        while sent <= cap:
            yield b" " * (64 * 1024)
            sent += 64 * 1024

    refused = cl.post(f"/v1/projects/{pid}/assets/{asset}/contracts", params={"label": "acme-api"},
                      content=chunks(),
                      headers={**h, "Idempotency-Key": "contract-key-0010", "Content-Type": "application/json"})

    assert refused.status_code == 413, refused.text
    assert "openapi_or_policy_bytes" in refused.json()["message"], refused.text


def test_a_chunked_body_under_the_cap_is_accepted(env) -> None:  # noqa: F811
    """The mirror of the refusal: no `Content-Length`, under the cap, and the bytes are stored as they were sent.

    The envelope cannot measure a body that announces no length, and the route must not refuse what it cannot measure
    as over the bound. The digest in the answer is the proof that the stream was read whole and in order.
    """
    _eng, _store, login = env
    cl, h = login("contract-chunked-under-cap")
    pid, _a, _c, _d = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    asset = _asset(cl, h, pid)
    document = (b'{"openapi": "3.1.0", "info": {"title": "' + b"b" * (256 * 1024)
                + b'", "version": "1"}, "paths": {}}')

    def chunks():  # noqa: ANN202
        for start in range(0, len(document), 32 * 1024):
            yield document[start:start + 32 * 1024]

    made = cl.post(f"/v1/projects/{pid}/assets/{asset}/contracts", params={"label": "acme-api"},
                   content=chunks(),
                   headers={**h, "Idempotency-Key": "contract-key-0011", "Content-Type": "application/json"})

    assert made.status_code == 201, made.text[:300]
    assert made.json()["size_bytes"] == len(document)
    assert made.json()["digest"] == hashlib.sha256(document).hexdigest()


def test_a_decoder_recursion_is_refused_as_a_bad_document(env, monkeypatch) -> None:  # noqa: F811
    """A decoder that recurses past the interpreter's limit is a refusal, not a 500.

    The failure is mocked at the decoder rather than produced with a deeply nested body: the branch under test is the
    exception mapping in documents.decode, and a crafted payload would say nothing more about it.
    """
    _eng, _store, login = env
    cl, h = login("contract-recursion")
    pid, _a, _c, _d = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    asset = _asset(cl, h, pid)

    def _too_deep(*_args, **_kwargs):  # noqa: ANN002, ANN003, ANN202
        raise RecursionError("maximum recursion depth exceeded while decoding a JSON document")

    monkeypatch.setattr(documents, "json", types.SimpleNamespace(loads=_too_deep,
                                                                JSONDecodeError=json_module.JSONDecodeError))
    refused = _post(cl, h, pid, asset, CONTRACT, "contract-key-recursion")
    assert refused.status_code == 422, refused.text
    assert "nested too deeply" in refused.text
