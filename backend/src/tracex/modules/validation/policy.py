"""The validation policy: what turns a candidate into ``validated``, ``needs_review`` or ``rejected`` (Blueprint 05).

Deterministic code decides. A model can add a rationale and a contradiction to a decision, and can reject a claim that
only a model made. It can never promote anything: ``validated`` needs evidence level E3, and E3 is computed from
predicates this module evaluates against the stored evidence, not from anything a model said.

Evidence levels (a TraceX convention, Blueprint 05, not an external standard):

* E0 invalid or missing: a locator does not resolve in the snapshot, or points outside what the checks covered.
* E1 resolvable and attributable: every locator resolves to a file and span in the snapshot.
* E2 relevant to the claim: E1, and a deterministic tool or reviewed check produced an observation for it.
* E3 every family predicate holds, the capability behind it is ``supported`` and no contradiction stands.
* E4 independent verification in an authorised environment. Nothing in Phase 1 produces it.

State: E0 is ``rejected``; E3 is ``validated``; everything between is ``needs_review``. A weakness with no predicates
defined here cannot reach E3, because the Blueprint says other families stay disabled until their predicates and tests
exist. The deterministic predicate all current checks fail is ``capability_supported``: every registered check is still
``implemented``, so every rule-backed candidate is ``needs_review`` today, as it was before this policy existed.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from tracex.infrastructure.observability.logging import scrub
from tracex.intelligence.agents.contracts import ReviewerOutput

POLICY_VERSION = "validation-policy-1"
PredicateState = Literal["pass", "fail", "unknown"]
Level = Literal["E0", "E1", "E2", "E3"]
State = Literal["validated", "needs_review", "rejected"]


@dataclass(frozen=True)
class Predicate:
    name: str
    state: PredicateState
    detail: str


@dataclass(frozen=True)
class Subject:
    """What the policy looks at: one candidate's observations, and the snapshot facts needed to resolve their locators."""

    weakness_id: str
    observations: tuple[Mapping[str, Any], ...]
    line_counts: Mapping[str, int]  # path -> number of lines, for every snapshot file the locators name
    eligible_paths: frozenset[str]  # files the planned checks covered
    rule_refs: frozenset[str]  # rules the weakness record lists

    @property
    def tool_observations(self) -> tuple[Mapping[str, Any], ...]:
        return tuple(o for o in self.observations if o.get("kind") != "agent_candidate")

    @property
    def origin(self) -> Literal["rule", "agent"]:
        return "rule" if self.tool_observations else "agent"


@dataclass(frozen=True)
class Decision:
    state: State
    level: Level
    method: str
    predicates: tuple[Predicate, ...]
    contradictions: tuple[str, ...]
    rationale: str
    policy_version: str = POLICY_VERSION
    reviewer: Mapping[str, Any] | None = field(default=None)

    def predicate_json(self) -> list[dict[str, str]]:
        return [{"predicate": p.name, "state": p.state, "detail": p.detail} for p in self.predicates]


def _resolves(subject: Subject) -> Predicate:
    bad: list[str] = []
    for o in subject.observations:
        loc = o["locator"]
        path = str(loc["path"])
        if path not in subject.line_counts:
            bad.append(f"{path}: not in the snapshot")
        elif "start_line" in loc and not 1 <= int(loc["start_line"]) <= int(loc["end_line"]) <= subject.line_counts[path]:
            bad.append(f"{path}: lines {loc['start_line']}-{loc['end_line']} are outside the file")
    detail = "; ".join(sorted(set(bad))[:3]) or "every locator resolves to a file and span"
    return Predicate("locator_resolves", "fail" if bad else "pass", detail)


def _in_scope(subject: Subject) -> Predicate:
    out = sorted({str(o["locator"]["path"]) for o in subject.observations} - subject.eligible_paths)
    return Predicate("in_checked_scope", "fail" if out else "pass",
                     f"{out[0]} was not covered by the planned checks" if out else "every file was covered by a planned check")


def _deterministic(subject: Subject) -> Predicate:
    ok = bool(subject.tool_observations)
    return Predicate("deterministic_observation", "pass" if ok else "fail",
                     "a reviewed check produced an observation" if ok else "no reviewed check observed this; a model proposed it")


def _supported(subject: Subject) -> Predicate:
    caps = [o["capability"] for o in subject.tool_observations if o.get("capability")]
    if not caps:
        return Predicate("capability_supported", "unknown", "no capability stands behind this candidate")
    weak = sorted({c["id"] for c in caps if c.get("support_state") != "supported"})
    return Predicate("capability_supported", "fail" if weak else "pass",
                     f"{', '.join(weak)} is not supported yet" if weak else "every capability behind it is supported")


def _rule_matched(subject: Subject) -> Predicate:
    ok = any(o.get("rule_id") in subject.rule_refs for o in subject.tool_observations)
    return Predicate("reviewed_rule_matched", "pass" if ok else "fail",
                     "an observation came from a rule the weakness record lists" if ok else "no observation came from a listed rule")


def _advisory_match(subject: Subject) -> Predicate:
    ok = any(o.get("kind") == "dependency_advisory"
             and all(o["locator"].get(k) for k in ("package", "version", "ecosystem", "advisory_id"))
             for o in subject.tool_observations)
    return Predicate("package_version_in_pinned_advisory", "pass" if ok else "fail",
                     "ecosystem, package, resolved version and advisory id are recorded from the pinned snapshot match" if ok
                     else "the package, version or advisory id is missing")


#: Family predicates by weakness. A weakness absent here has no defined predicates and cannot be validated.
_RULE_FAMILY: tuple[Callable[[Subject], Predicate], ...] = (_rule_matched,)
FAMILY_PREDICATES: dict[str, tuple[Callable[[Subject], Predicate], ...]] = {
    "WK-001": _RULE_FAMILY, "WK-002": (_advisory_match,), "WK-003": _RULE_FAMILY, "WK-014": _RULE_FAMILY,
    "WK-015": _RULE_FAMILY, "WK-016": _RULE_FAMILY, "WK-017": _RULE_FAMILY, "WK-018": _RULE_FAMILY, "WK-019": _RULE_FAMILY,
}


def evaluate(subject: Subject) -> Decision:
    """The deterministic decision for one candidate."""
    family = FAMILY_PREDICATES.get(subject.weakness_id)
    predicates = [_resolves(subject), _in_scope(subject), _deterministic(subject), _supported(subject)]
    if family is None:
        predicates.append(Predicate("family_predicates_defined", "unknown", f"{subject.weakness_id} has no validation predicates yet"))
    else:
        predicates += [p(subject) for p in family]
    by = {p.name: p for p in predicates}
    if by["locator_resolves"].state != "pass" or by["in_checked_scope"].state != "pass":
        level: Level = "E0"
    elif by["deterministic_observation"].state != "pass":
        level = "E1"
    elif all(p.state == "pass" for p in predicates):
        level = "E3"
    else:
        level = "E2"
    state: State = "rejected" if level == "E0" else "validated" if level == "E3" else "needs_review"
    open_ = [p.name for p in predicates if p.state != "pass"]
    why = {
        "E0": "a locator does not resolve inside the checked scope: " + "; ".join(p.detail for p in predicates[:2] if p.state != "pass"),
        "E1": "resolvable, but no reviewed check observed it: a person has to confirm",
        "E2": "observed by a reviewed check; not validated because " + ", ".join(open_),
        "E3": "every family predicate holds and the capability is supported",
    }[level]
    return Decision(state, level, "deterministic_rule" if subject.tool_observations else "deterministic_policy",
                    tuple(predicates), (), f"{POLICY_VERSION}: {why}")


def _scrubbed(review: ReviewerOutput) -> ReviewerOutput:
    return review.model_copy(update={
        "rationale": scrub(review.rationale), "limitations": tuple(scrub(x) for x in review.limitations),
        "predicate_assessments": tuple(a.model_copy(update={"note": scrub(a.note)}) for a in review.predicate_assessments)})


def apply_review(decision: Decision, subject: Subject, review: ReviewerOutput | None, reason: str | None = None,
                 allowed_predicates: Sequence[str] = ()) -> Decision:
    """Fold a reviewer's verdict into a deterministic decision. The reviewer can never raise the state.

    * ``supports`` and ``uncertain`` leave state and level exactly as they were; the rationale is kept.
    * ``contradicts`` rejects a claim only a model made, keeps a rule-backed candidate as it is but records the
      contradiction, and demotes ``validated`` to ``needs_review`` (E3 needs the contradiction addressed).
    * Assessments of predicates the policy did not list are dropped; assessments that disagree with a computed predicate
      are recorded as contradictions, never applied.
    """
    if review is None:
        return decision
    review = _scrubbed(review)  # model text is untrusted: scrubbed here too, whoever built the review
    computed = {p.name: p.state for p in decision.predicates}
    listed = set(allowed_predicates) | set(computed)
    kept = [a for a in review.predicate_assessments if a.predicate in listed]
    clashes = tuple(f"reviewer assessed {a.predicate} as {a.assessment}; the policy computed {computed[a.predicate]}"
                    for a in kept if a.predicate in computed and a.assessment != "unknown" and a.assessment != computed[a.predicate])
    contradictions = decision.contradictions + clashes
    state, level = decision.state, decision.level
    if review.verdict == "contradicts":
        contradictions += ("the reviewer found the evidence does not support the claim: " + review.rationale[:200],)
        if subject.origin == "agent":
            state = "rejected"
        elif state == "validated":
            state, level = "needs_review", "E2"
    summary = {"verdict": review.verdict, "rationale": review.rationale, "limitations": list(review.limitations),
               "assessments": [{"predicate": a.predicate, "assessment": a.assessment, "note": a.note} for a in kept]}
    return Decision(state, level, "conditional_reviewer", decision.predicates, contradictions,
                    f"{decision.rationale}; reviewer verdict {review.verdict} (input only, the policy decides)"
                    + ("; rejected: only a model proposed it and the reviewer contradicts it"
                       if state == "rejected" and decision.state != "rejected" else ""),
                    reviewer=summary)


def needs_reviewer(decision: Decision) -> bool:
    """A candidate is worth a reviewer call only when the policy left it unresolved. Never for a rejected or validated one."""
    return decision.state == "needs_review"
