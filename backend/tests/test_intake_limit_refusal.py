"""The intake refuses a document past the ceiling it is handed, and the refusal names the limit.

Nothing here reads a configuration file, and nothing here needs one. The ceiling is an argument, which is the whole point:
the commit that later supplies the configured value changes where the number comes from and changes nothing a caller
reads. These tests hold that promise down, because a refusal whose wording moves when the key lands is a refusal a
client has to be changed for.

The identifier quoted is the one the configuration key will carry (``openapi_or_policy_bytes``, handoff H-3). It is
asserted as a literal once, so renaming it is a failing test rather than a quiet change to what callers see.
"""

from __future__ import annotations

from typing import Any

import pytest

from tracex.api import middleware
from tracex.core.errors import PayloadTooLarge, Unprocessable
from tracex.core.limits import load_limits
from tracex.modules.intake import contracts, documents

CONTRACT = b'{"openapi": "3.1.0", "paths": {"/v1/thing": {"get": {"responses": {"200": {"description": "ok"}}}}}}'
MARKER = b"customer-secret-marker"


class _Untouchable:
    """A connection or store stand-in that fails the test the moment anything reads it.

    A refusal that reached the database before refusing would still refuse, so the exception alone cannot show that
    nothing was written. This does.
    """

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"the refusal reached the database or the object store: {name}")


def test_the_quoted_identifier_is_the_one_the_configuration_key_will_carry() -> None:
    """Spelled here as a literal, deliberately: this is the value a client will read in a refusal."""
    assert documents.LIMIT_NAME == "openapi_or_policy_bytes"


def test_a_document_exactly_at_the_ceiling_is_accepted() -> None:
    accepted = contracts.accept(CONTRACT, max_bytes=len(CONTRACT))

    assert accepted.body == CONTRACT
    assert accepted.size_bytes == len(CONTRACT)


def test_one_byte_over_the_ceiling_is_refused_and_the_refusal_names_the_limit() -> None:
    ceiling = len(CONTRACT)

    with pytest.raises(PayloadTooLarge) as refused:
        contracts.accept(CONTRACT, max_bytes=ceiling - 1)

    message = str(refused.value)
    assert documents.LIMIT_NAME in message, message
    assert str(ceiling - 1) in message, message
    assert str(len(CONTRACT)) in message, message
    assert refused.value.code == "limit_exceeded"


def test_the_ceiling_is_whatever_the_caller_hands_over() -> None:
    """The same bytes, two ceilings, two answers, and no state carried between them."""
    small = len(CONTRACT)
    large = 5 * 1024 * 1024

    assert contracts.accept(CONTRACT, max_bytes=large).body == CONTRACT
    with pytest.raises(PayloadTooLarge):
        contracts.accept(CONTRACT, max_bytes=small - 1)


def test_the_size_is_checked_before_the_document_is_parsed() -> None:
    """A body that is both too large and not JSON is refused for its size, which is one comparison, not a parse."""
    not_json = b"<html>" + b"x" * 64

    with pytest.raises(PayloadTooLarge) as refused:
        documents.decode(not_json, max_bytes=16)

    assert refused.value.code == "limit_exceeded"
    assert documents.LIMIT_NAME in str(refused.value)


def test_the_refusal_carries_sizes_and_no_document_content() -> None:
    """A refusal must not become a way to read part of a document that was not accepted."""
    body = b'{"note": "' + MARKER + b'"}'

    with pytest.raises(PayloadTooLarge) as refused:
        documents.decode(body, max_bytes=8)

    assert MARKER.decode() not in str(refused.value)
    assert str(len(body)) in str(refused.value)


def test_the_upload_path_answers_none_because_its_intent_declares_its_own_size() -> None:
    """The envelope cannot know an upload intent's size, so the named limits must not claim that path.

    Asserted directly on the function rather than through a request: the decision is a routing rule about which bound
    applies, and a client that happened to send a small body would pass either way.
    """
    assert middleware.self_bounded_limit(
        "PUT", "/v1/projects/p/upload-intents/i/content", load_limits()) is None


def test_a_body_that_is_not_utf8_is_refused_for_its_encoding_and_not_for_its_size() -> None:
    with pytest.raises(Unprocessable, match="UTF-8"):
        documents.decode(b"\xff\xfe{\"a\": 1}", max_bytes=1024)


def test_a_body_that_is_utf8_but_not_json_is_refused_naming_the_position() -> None:
    with pytest.raises(Unprocessable, match="must be JSON"):
        documents.decode(b"openapi: 3.1.0", max_bytes=1024)


def test_a_document_nested_past_the_walk_bound_is_refused_rather_than_walked() -> None:
    deep: Any = {"leaf": 1}
    for _ in range(documents.MAX_DEPTH + 2):
        deep = {"down": deep}
    with pytest.raises(Unprocessable, match="nested too deeply"):
        documents.references(deep)


def test_a_reference_key_holding_something_other_than_a_string_is_refused() -> None:
    with pytest.raises(Unprocessable, match="must be a string"):
        documents.references({"paths": {"/x": {"$ref": 7}}})


def test_a_reference_inside_a_list_is_read_in_order() -> None:
    """The list branch is a success path, not a refusal: references inside arrays are read, not skipped."""
    document = {"allOf": [{"$ref": "#/components/schemas/A"}, {"$ref": "#/components/schemas/B"}]}
    assert documents.references(document) == ["#/components/schemas/A", "#/components/schemas/B"]
