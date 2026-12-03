"""The one place that knows what a secret looks like (D7, H6, M10).

Logging, the model request scope and the specialist context builder all redact through this module, so there is a
single set of patterns and a single way of replacing them. Two rules matter:

* A private key is a block, not a line. The pattern runs from the BEGIN line to the END line (or, when the END line is
  missing, to the end of the quoted text), so the body and the footer never survive a lost header.
* A replacement keeps the number of line breaks of the text it replaces. A caller that numbers lines (the context
  builder) therefore still sees the same line numbers the deterministic tools reported.
"""

from __future__ import annotations

import re

REDACTED = "[REDACTED]"

#: Field names whose values are never logged. ``code`` is not here: ``reason_code`` and ``error_code`` are safe words.
SENSITIVE_KEYS = re.compile(r"(secret|password|token|api[_-]?key|authorization|cookie|prompt|snippet|source|raw_output)", re.I)

#: Known secret shapes. The first entry is the block pattern; the others are single values.
#: Also the PGP form ("PRIVATE KEY BLOCK") and any letter case of the header.
PRIVATE_KEY_BLOCK = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY(?: BLOCK)?-----.*?(?:-----END [A-Z ]*PRIVATE KEY(?: BLOCK)?-----|(?=[\"'`])|\Z)",
    re.DOTALL | re.IGNORECASE)
SENSITIVE_VALUES: list[re.Pattern[str]] = [
    PRIVATE_KEY_BLOCK,
    re.compile(r"(?i)bearer\s+[a-z0-9._~+/=-]{8,}"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{8,}\b"),
    re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{20,}"),  # Google API key
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),  # GitHub token
    re.compile(r"\bTXCANARY[-_][A-Za-z0-9_-]{6,}\b"),  # synthetic canary used by redaction tests
]
#: ``name = "value"`` where the name says it is a secret. Only the value is replaced.
ASSIGNMENT = re.compile(
    r"(?i)((?:api[_-]?key|secret|token|passw(?:or)?d|credential|private[_-]?key)[\w-]*['\"]?\s*[:=]\s*)(['\"])[^'\"\n]{6,}\2")


def _blank(match: re.Match[str]) -> str:
    return REDACTED + "\n" * match.group(0).count("\n")


def redact_shapes(text: str) -> tuple[str, int]:
    """Replace every known secret shape and say how many values were replaced. Line breaks are preserved."""
    total = 0
    for pattern in SENSITIVE_VALUES:
        text, n = pattern.subn(_blank, text)
        total += n
    text, n = ASSIGNMENT.subn(lambda m: f"{m.group(1)}{m.group(2)}{REDACTED}{m.group(2)}", text)
    return text, total + n
