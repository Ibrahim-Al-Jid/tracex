"""A contract or a policy document, checked before anything stores it.

The two checks here are the ones the design settles without a table: a document is pinned by the digest of the bytes it
arrived as, and a reference that leaves the document is refused rather than followed. Everything else about an intake -
where the bytes are kept, which artifact version they become, what the report says about them - is settled by the schema
migration 0046 added (`imported_observations`, `artifact_links`) and by the intake routes that write it.

Nothing here resolves a reference or opens a connection. A caller that already holds the bytes hands them over, and the
answer is either a refusal naming what is wrong or the parsed document.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from tracex.core.errors import PayloadTooLarge, Unprocessable

#: The identifier a refusal quotes. The key is read from `configs/limits.json` by the route and the envelope, which pass
#: the value to ``max_bytes``; spelling it once here keeps the message a caller sees the same whatever the configured
#: value is.
LIMIT_NAME = "openapi_or_policy_bytes"

#: The keys a reference can travel in. OpenAPI 3.0 uses ``$ref``; the two dynamic forms are read too, because a
#: document that carried one would otherwise reach a reader that follows it.
REFERENCE_KEYS = ("$ref", "$dynamicRef", "$recursiveRef")

#: How deep a document may nest before it is refused rather than walked. A pointer can address any depth, so the walk is
#: the one place a hostile document could cost the process its stack; a bound here is cheaper than a recursion error
#: arriving as a server error.
MAX_DEPTH = 100


#: The request fields an intake route fingerprints its `Idempotency-Key` against, spelled once.
#:
#: A route that stores a document answers 409 when the same key arrives with a different request, so what counts as
#: "different" is a published rule and not an implementation detail. It is asset, digest, size **and label**: `label` is
#: part of the request and it changes the answer, so a retry that changed only the label is a conflict rather than a
#: replay that hands back a name the caller did not send. Two routes read this one function - the contract route and the
#: policy route - so the rule cannot drift into two copies of itself.
INTAKE_FINGERPRINT_FIELDS = ("asset_id", "digest", "size", "label")


def intake_fingerprint(*, asset_id: str, digest: str, size: int, label: str) -> dict[str, Any]:
    """The idempotency payload for a document intake: the four request fields that decide replay versus conflict."""
    return {"asset_id": asset_id, "digest": digest, "size": size, "label": label}


def sha256_digest(body: bytes) -> str:
    """The digest a document version is pinned by: the SHA-256 of the bytes as they arrived."""
    return hashlib.sha256(body).hexdigest()


def refuse_over_limit(size: int, max_bytes: int) -> None:
    """Refuse a document larger than the ceiling, naming the limit that refused it and both numbers.

    The name is the identifier the configuration key will carry, so the wiring that later supplies the configured value
    changes where the number comes from and nothing a caller reads. The message carries sizes and no content: a refusal
    must not become a way to see part of a document that was not accepted.
    """
    if size > max_bytes:
        raise PayloadTooLarge(
            f"A document is at most {max_bytes} bytes ({LIMIT_NAME}); this one is {size} bytes.")


def decode(body: bytes, *, max_bytes: int) -> Any:
    """The document ``body`` holds, or a refusal naming what is wrong with it.

    The size is checked on the bytes first, so a body over the limit costs one comparison rather than a parse, and a
    body that is both too large and not JSON is refused for its size.
    """
    refuse_over_limit(len(body), max_bytes)
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise Unprocessable("A document must be UTF-8 JSON.") from exc
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise Unprocessable(f"A document must be JSON: {exc.msg} at line {exc.lineno}.") from exc
    except RecursionError as exc:
        # The decoder recurses as it parses, so a document nested past the interpreter's limit raises here, before the
        # depth guard in references() runs. It is the same refusal, said the same way, rather than a 500.
        raise Unprocessable("A document is nested too deeply to read.") from exc


def references(document: Any, *, _depth: int = 0) -> list[str]:
    """Every reference in ``document``, in the order the walk meets them."""
    if _depth > MAX_DEPTH:
        raise Unprocessable("A document is nested too deeply to read.")
    found: list[str] = []
    if isinstance(document, dict):
        for key, value in document.items():
            if key in REFERENCE_KEYS:
                if not isinstance(value, str):
                    raise Unprocessable(f"{key} must be a string.")
                found.append(value)
            else:
                found.extend(references(value, _depth=_depth + 1))
    elif isinstance(document, list):
        for item in document:
            found.extend(references(item, _depth=_depth + 1))
    return found


def check_local_references_only(document: Any) -> None:
    """Refuse a document whose reference leaves it, naming the first one that does.

    A local reference is a fragment of the same document (``#/components/schemas/Pet``). Anything else - a relative
    file, an absolute path, a URL - is a reference to something this process would have to go and read, which is the
    thing the intake does not do. The check reads text and follows nothing.
    """
    for reference in references(document):
        if not reference.startswith("#"):
            raise Unprocessable(f"A reference must be local to the document: {reference}")
