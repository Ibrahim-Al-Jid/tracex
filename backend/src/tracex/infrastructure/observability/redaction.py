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
    # D7 widened the list beyond the first four shapes. A provider key of another shape that a provider SDK logs at
    # debug level, or that a tool echoes back, is still a key, and the layer that was supposed to be the net has to
    # know it. Each entry is anchored on a prefix the service itself assigns, so it cannot match ordinary prose.
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),  # GitHub fine-grained token
    re.compile(r"\bglpat-[A-Za-z0-9_-]{16,}\b"),  # GitLab personal access token
    re.compile(r"\b[sr]k_(?:live|test)_[A-Za-z0-9]{16,}\b"),  # Stripe secret or restricted key
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),  # Slack token (bot, user, app, refresh, workspace)
    re.compile(r"\bnpm_[A-Za-z0-9]{36}\b"),  # npm automation token
    re.compile(r"\bSG\.[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,}\b"),  # SendGrid key
    re.compile(r"\bSK[0-9a-fA-F]{32}\b"),  # Twilio account key
    re.compile(r"\bhf_[A-Za-z0-9]{30,}\b"),  # Hugging Face token
    re.compile(r"\bdop_v1_[a-f0-9]{64}\b"),  # DigitalOcean token
    re.compile(r"\bya29\.[A-Za-z0-9_-]{20,}\b"),  # Google OAuth access token
    re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"),  # JWT
    re.compile(r"(?i)[?&]sig=[A-Za-z0-9%_-]{20,}"),  # Azure SAS signature
    re.compile(r"\bTXCANARY[-_][A-Za-z0-9_-]{6,}\b"),  # synthetic canary used by redaction tests
]
#: ``name = "value"`` where the name says it is a secret. Only the value is replaced. The quotes are optional: a
#: shell export (``AWS_SECRET_ACCESS_KEY=...``), a YAML line (``api_key: ...``) and a log field (``password=...``) are
#: all unquoted, and requiring quotes left every one of them in the clear.
ASSIGNMENT = re.compile(
    r"(?i)((?:api[_-]?key|secret|token|passw(?:or)?d|credential|private[_-]?key|authorization|auth)[\w-]*['\"]?\s*[:=]\s*)"
    r"(?:(['\"])([^'\"\n]{6,})\2|([^\s'\",;]{6,}))")
#: Credentials inside a URL: ``https://user:password@host/path``. The user is often the account name, the password is
#: the secret, and neither survives: the scheme is kept so the line still says what it was.
URL_CREDENTIALS = re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://)[^/\s:@]{1,}:[^/\s@]{1,}@")
#: An authorization scheme and its credentials: ``Authorization: Basic dXNlcjpwYXNz``. The scheme stays, the value goes.
AUTH_SCHEME = re.compile(r"(?i)\b(basic|digest)\s+[A-Za-z0-9+/=]{8,}")


def _blank(match: re.Match[str]) -> str:
    return REDACTED + "\n" * match.group(0).count("\n")


def _assigned(m: re.Match[str]) -> str:
    """The name and the separator stay; the value goes, quoted the way it was so the line still reads as a field."""
    quote = m.group(2) or ""
    return f"{m.group(1)}{quote}{REDACTED}{quote}"


def redact_shapes(text: str) -> tuple[str, int]:
    """Replace every known secret shape and say how many values were replaced. Line breaks are preserved."""
    total = 0
    for pattern in SENSITIVE_VALUES:
        text, n = pattern.subn(_blank, text)
        total += n
    text, n = URL_CREDENTIALS.subn(lambda m: f"{m.group(1)}{REDACTED}@", text)
    total += n
    text, n = AUTH_SCHEME.subn(lambda m: f"{m.group(1)} {_blank(m)}", text)
    total += n
    text, n = ASSIGNMENT.subn(_assigned, text)
    return text, total + n
