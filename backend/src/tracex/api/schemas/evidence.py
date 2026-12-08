"""The one evidence shape two route modules answer with: the single evidence row and the evidence page."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel


class EvidenceOut(BaseModel):
    id: str
    # The locator is the evidence's coordinates inside the artifact, and its keys follow the analyzer that produced it:
    # a code finding carries path/start_line/end_line, a dependency carries path/package/version/ecosystem/advisory_id.
    # It stays an open object because a fixed model here would either drop a kind's coordinates or invent fields the
    # producing tool never set.
    locator: dict[str, Any]
    content_digest: str
    source_kind: str
