"""The five secret checks name where a credential is and never what it is.

Gitleaks reports the matched text, the secret, the whole line and, for a history scan, the author and the commit
message. None of that may reach an observation, because an observation becomes a finding and a finding becomes a
report. These tests feed the normaliser the fields gitleaks actually emits, filled with the value each check's own
positive fixture holds, and assert that no part of that value survives: not the whole string, not a prefix or a suffix
long enough to narrow it, and not a decoded form of the private key body.
"""

from __future__ import annotations

import base64
import json
import re
from pathlib import Path

import pytest

from tracex.deterministic.dispatch.normalizers.gitleaks import _gitleaks

ROOT = Path(__file__).resolve().parents[2]
CHECKS = ROOT / "catalog" / "checks"

SECRET_CHECKS = (
    "CAP-WK-025-aws-access-token",
    "CAP-WK-025-generic-api-key",
    "CAP-WK-035-gcp-api-key",
    "CAP-WK-036-github-pat",
    "CAP-WK-036-github-fine-grained-pat",
    "CAP-WK-036-gitlab-pat",
    "CAP-WK-037-private-key",
)

PEM_RE = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S)
ASSIGN_RE = re.compile(r'^[A-Z_]+ = "([^"]+)"$', re.M)


def _value(check: str) -> str:
    """The synthetic credential the check's positive fixture holds, read from the fixture rather than restated here."""
    fixture = CHECKS / check / "fixtures" / "positive"
    for path in sorted(fixture.iterdir()):
        if path.suffix not in (".py", ".json", ".txt", ".env", ".yaml", ".yml", ".md"):
            continue
        text = path.read_text(encoding="utf-8")
        pem = PEM_RE.search(text)
        if pem:
            return pem.group(0)
        found = ASSIGN_RE.search(text)
        if found:
            return found.group(1)
    raise AssertionError(f"{check}: no positive fixture value found")


def _entry(check: str, value: str) -> dict[str, object]:
    """One gitleaks report entry with the value in every field the tool fills, plus the fields a history scan adds."""
    rule = json.loads((CHECKS / check / "check.json").read_text(encoding="utf-8"))["rule_id"].split(".", 1)[1]
    return {
        "RuleID": rule, "Description": "a rule description", "File": "src/app/settings.py",
        "StartLine": 3, "EndLine": 4, "StartColumn": 1, "EndColumn": 40,
        "Match": f'TOKEN = "{value}"', "Secret": value, "Line": f'TOKEN = "{value}"',
        "Entropy": 5.1, "Author": "someone", "Email": "someone@example.invalid",
        "Commit": "0000000000000000000000000000000000000000", "Message": f"add {value}",
        "Date": "2026-01-01T00:00:00Z", "Fingerprint": value, "SymlinkFile": "",
        "Tags": [],
    }


@pytest.mark.parametrize("check", SECRET_CHECKS)
def test_no_part_of_the_value_reaches_the_observation(check: str) -> None:
    value = _value(check)
    out = _gitleaks([_entry(check, value)], {"id": "gitleaks"})
    rendered = json.dumps([o for o in out.observations], sort_keys=True)
    assert value not in rendered
    for size in (len(value) // 2, 8):
        if size < 4:
            continue
        assert value[:size] not in rendered, f"{check}: a prefix of {size} characters reached the observation"
        assert value[-size:] not in rendered, f"{check}: a suffix of {size} characters reached the observation"
    for observation in out.observations:
        assert observation["payload"] == {}, check
        assert set(observation) == {"kind", "rule_id", "weakness_id", "locator", "identity", "payload"}, check
        assert set(observation["locator"]) == {"path", "start_line", "end_line"}, check


def test_a_decoded_private_key_body_does_not_reach_the_observation() -> None:
    value = _value("CAP-WK-037-private-key")
    body = "".join(value.splitlines()[1:-1])
    decoded = base64.b64decode(body + "=" * (-len(body) % 4), validate=False)
    out = _gitleaks([_entry("CAP-WK-037-private-key", value)], {"id": "gitleaks"})
    rendered = json.dumps(out.observations, sort_keys=True)
    assert decoded.decode("latin-1") not in rendered
    assert base64.b64encode(decoded).decode() not in rendered


@pytest.mark.parametrize("check", SECRET_CHECKS)
def test_the_check_requires_the_no_value_evidence_rule(check: str) -> None:
    record = json.loads((CHECKS / check / "check.json").read_text(encoding="utf-8"))
    assert "secret_path_rule_and_line_never_the_value" in record["evidence_requirements"], check
    assert record["support_state"] in {"implemented", "supported"}, check
