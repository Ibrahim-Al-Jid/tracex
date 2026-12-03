"""Redaction for model-bound text. There is one redactor and it lives in ``infrastructure/observability``.

This module only keeps the name the agent code imports. It adds nothing of its own, so the patterns used for
logs, for the model request scope and for the context builder cannot drift apart.
"""

from __future__ import annotations

from tracex.infrastructure.observability.logging import scrub
from tracex.infrastructure.observability.redaction import REDACTED

__all__ = ["REDACTED", "redact"]


def redact(text: str) -> str:
    return scrub(text)
