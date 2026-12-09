"""R1.5 close-out: model text is scrubbed at the policy and at scrub_output, field by field, and the log paths hold.

Ungated (no database, no sandbox, no semgrep): each test plants a canary in exactly one field, so removing the scrub of
any single field fails exactly that test."""
from __future__ import annotations

import io
import json
import logging

import pytest

from tracex.infrastructure.observability import logging as obslog
from tracex.infrastructure.observability.redaction import redact_shapes
from tracex.intelligence.agents import runtime as rt
from tracex.intelligence.agents.contracts import ReviewerOutput, SpecialistOutput
from tracex.deterministic.adjudicate import validation

CANARY = "TXCANARY-model-echo-9271"
REF = "E-0123456789ab"


# --- validation.apply_review scrubs the reviewer's text itself (validation.py `review = _scrubbed(review)`) ---------------------

def _decision(state="needs_review", level="E2"):
    preds = (validation.Predicate("locator_resolves", "pass", "ok"), validation.Predicate("capability_supported", "fail", "implemented"))
    return validation.Decision(state, level, "deterministic_rule", preds, (), "policy-v1: base")


def _subject(origin_agent=False):
    obs = {"kind": "agent_candidate" if origin_agent else "rule_match", "rule_id": "r1", "weakness_id": "WK-001",
           "locator": {"path": "a.js", "start_line": 1, "end_line": 1}, "payload": {}, "capability": None}
    return validation.Subject("WK-001", (obs,), {"a.js": 3}, frozenset({"a.js"}), frozenset({"r1"}))


def _review(verdict, *, rationale="plain rationale", limitations=(), note=""):
    return ReviewerOutput.model_validate({
        "verdict": verdict, "rationale": rationale, "limitations": list(limitations),
        "predicate_assessments": [{"predicate": "locator_resolves", "assessment": "pass", "note": note}]})


def _everything_stored(decision: validation.Decision) -> str:
    return json.dumps([decision.reviewer, list(decision.contradictions), decision.rationale], default=str)


@pytest.mark.parametrize("verdict", ["supports", "contradicts", "uncertain"])
@pytest.mark.parametrize("field", ["rationale", "limitations", "note"])
def test_apply_review_scrubs_each_reviewer_text_field(field, verdict):
    """Kills deleting `review = _scrubbed(review)`, and `_scrubbed` skipping rationale, limitations or the assessment note."""
    kw = {"rationale": f"echo {CANARY} here", "limitations": (f"limit {CANARY}",), "note": f"note {CANARY}"}
    review = _review(verdict, **{field: kw[field]})
    for agent in (False, True):
        out = validation.apply_review(_decision(), _subject(agent), review)
        assert CANARY not in _everything_stored(out), (field, verdict, agent)
        assert out.reviewer is not None and out.reviewer["verdict"] == verdict


def test_the_scrubbed_review_still_carries_the_rest_of_its_text():
    out = validation.apply_review(_decision(), _subject(), _review("contradicts", rationale=f"line {CANARY} end"))
    assert "[REDACTED]" in out.reviewer["rationale"] and out.reviewer["rationale"].startswith("line ")
    assert any(c.endswith("line [REDACTED] end") for c in out.contradictions)


# --- the unlisted-predicate drop (validation.py `if a.predicate in listed`) -------------------------------------------------

def test_an_assessment_of_a_predicate_the_policy_did_not_list_is_kept_out_of_the_stored_summary():
    review = ReviewerOutput.model_validate({"verdict": "supports", "rationale": "because", "predicate_assessments": [
        {"predicate": "invented_predicate", "assessment": "pass", "note": "n1"},
        {"predicate": "locator_resolves", "assessment": "pass", "note": "n2"}]})
    out = validation.apply_review(_decision(), _subject(), review)
    assert [a["predicate"] for a in out.reviewer["assessments"]] == ["locator_resolves"]
    allowed = validation.apply_review(_decision(), _subject(), review, allowed_predicates=("invented_predicate",))
    assert [a["predicate"] for a in allowed.reviewer["assessments"]] == ["invented_predicate", "locator_resolves"]


# --- exact (state, level) outcomes of a review, from every starting point ------------------------------------------------

def _obs(kind="rule_match", supported=False):
    cap = {"id": "CAP-1", "tool_id": "semgrep", "support_state": "supported" if supported else "implemented"}
    return {"kind": kind, "rule_id": "r1", "weakness_id": "WK-001", "locator": {"path": "app.js", "start_line": 3, "end_line": 3},
            "payload": {}, "capability": None if kind == "agent_candidate" else cap}


def _real_subject(obs):
    return validation.Subject("WK-001", (obs,), {"app.js": 10}, frozenset({"app.js"}), frozenset({"r1"}))


@pytest.mark.parametrize(("obs", "start", "verdict", "expected"), [
    (_obs(), ("needs_review", "E2"), "supports", ("needs_review", "E2")),
    (_obs(), ("needs_review", "E2"), "uncertain", ("needs_review", "E2")),
    (_obs(), ("needs_review", "E2"), "contradicts", ("needs_review", "E2")),
    (_obs("agent_candidate"), ("needs_review", "E1"), "supports", ("needs_review", "E1")),
    (_obs("agent_candidate"), ("needs_review", "E1"), "uncertain", ("needs_review", "E1")),
    # a rejected model-only claim keeps the level of the evidence it had (E1): E0 is the locator failure, not this route
    (_obs("agent_candidate"), ("needs_review", "E1"), "contradicts", ("rejected", "E1")),
    (_obs(supported=True), ("validated", "E3"), "supports", ("validated", "E3")),
    (_obs(supported=True), ("validated", "E3"), "uncertain", ("validated", "E3")),
    (_obs(supported=True), ("validated", "E3"), "contradicts", ("needs_review", "E2")),
])
def test_a_review_yields_exactly_these_state_and_level(obs, start, verdict, expected):
    """Replaces an `A and B or C` assertion that passed for any rejected result whatever its level."""
    s = _real_subject(obs)
    base = validation.evaluate(s)
    assert (base.state, base.level) == start
    out = validation.apply_review(base, s, _review(verdict))
    assert (out.state, out.level) == expected
    assert out.method == "conditional_reviewer"


# --- scrub_output, field by field (runtime.scrub_output) ------------------------------------------------------------

def _specialist(**over):
    cand = {"weakness_id": "WK-001", "claim": "a claim", "evidence_refs": [REF],
            "locator": {"path": "a.js", "start_line": 1, "end_line": 1}, "rationale": "a reason", "limitations": []}
    interp = {"evidence_ref": REF, "text": "an interpretation", "limitations": []}
    out = {"disposition": "candidates", "candidates": [cand], "interpretations": [interp], "rationale": "overall", "limitations": []}
    for path, value in over.items():
        node = out
        *head, last = path.split(".")
        for part in head:
            node = node[int(part)] if part.isdigit() else node[part]
        node[int(last) if last.isdigit() else last] = value
    return SpecialistOutput.model_validate(out)


SPECIALIST_FIELDS = {
    "candidate claim": ("candidates.0.claim", f"claim {CANARY}"),
    "candidate rationale": ("candidates.0.rationale", f"why {CANARY}"),
    "candidate limitations": ("candidates.0.limitations", [f"cl {CANARY}"]),
    "interpretation text": ("interpretations.0.text", f"text {CANARY}"),
    "interpretation limitations": ("interpretations.0.limitations", [f"il {CANARY}"]),
    "output rationale": ("rationale", f"overall {CANARY}"),
    "output limitations": ("limitations", [f"ol {CANARY}"]),
}


@pytest.mark.parametrize("name", sorted(SPECIALIST_FIELDS))
def test_scrub_output_scrubs_every_specialist_string_field(name):
    path, value = SPECIALIST_FIELDS[name]
    clean = rt.scrub_output(_specialist(**{path: value}))
    assert CANARY not in clean.model_dump_json(), name
    assert "[REDACTED]" in clean.model_dump_json()
    assert clean.candidates[0].evidence_refs == (REF,) and clean.candidates[0].locator.start_line == 1, "structure is kept"


@pytest.mark.parametrize(("field", "value"), [
    ("rationale", f"r {CANARY}"), ("limitations", [f"l {CANARY}"]), ("note", f"n {CANARY}")])
def test_scrub_output_scrubs_every_reviewer_string_field(field, value):
    review = _review("uncertain", **{field: value})
    clean = rt.scrub_output(review)
    assert CANARY not in clean.model_dump_json(), field
    assert clean.verdict == "uncertain" and clean.predicate_assessments[0].predicate == "locator_resolves"


# --- the log paths --------------------------------------------------------------------------------------------------------

def test_a_non_propagating_third_party_handler_prints_the_scrubbed_traceback():
    """The record factory formats the traceback once, scrubbed, so a handler with a plain Formatter prints that stack
    rather than the raw one. The canary is a value the caller declared, the way the gateway declares the key it read."""
    obslog.configure_logging()
    buf = io.StringIO()
    handler = logging.StreamHandler(buf)
    handler.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    lg = logging.getLogger("thirdparty.noprop")
    lg.handlers[:] = [handler]
    lg.propagate = False
    try:
        with obslog.protect(CANARY):
            try:
                raise RuntimeError(f"connection failed with {CANARY}")
            except RuntimeError:
                lg.error("request failed", exc_info=True)
    finally:
        lg.handlers[:] = []
    out = buf.getvalue()
    assert CANARY not in out, "the traceback is kept, the declared value inside it is not"
    assert "Traceback (most recent call last)" in out and "RuntimeError" in out


@pytest.mark.parametrize("block", [
    "-----BEGIN PGP PRIVATE KEY BLOCK-----\nlQOYBF8abc\n=abcd\n-----END PGP PRIVATE KEY BLOCK-----",
    "-----begin private key-----\nMIIEvQIBADANBgkqhkiG9w0B\n-----end private key-----",
    "-----BEGIN OPENSSH PRIVATE KEY-----\nb3BlbnNzaC1rZXktdjEAAAAA\n-----END OPENSSH PRIVATE KEY-----",
])
def test_private_key_blocks_in_every_header_form_are_redacted_whole(block):
    out, n = redact_shapes(f"a\n{block}\nb")
    assert n == 1 and out == "a\n[REDACTED]" + "\n" * block.count("\n") + "\nb"


def test_a_private_key_block_that_loses_its_footer_stops_at_the_closing_quote():
    """The `(?=["'`])` stop: the text after the quote is not swallowed."""
    out, n = redact_shapes("k = '-----BEGIN PRIVATE KEY-----\nMIIEv\nzzz' and more")
    assert n == 1 and "MIIEv" not in out and out.endswith("' and more")
