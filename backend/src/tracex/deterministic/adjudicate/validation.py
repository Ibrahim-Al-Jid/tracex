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
defined for it cannot reach E3, because the Blueprint says other families stay disabled until their predicates and tests
exist. Which family a weakness uses is declared by its own record and published in ``catalog/families.json``, generated
from those records; the predicates themselves are here, because they
are logic. The deterministic predicate all current checks fail is ``capability_supported``: nearly every registered check
is still ``implemented``, so nearly every rule-backed candidate is ``needs_review`` today, as it was before this policy
existed.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from tracex.core.limits import repo_root
from tracex.infrastructure.observability.logging import scrub
from tracex.seam import ReviewerOutput

POLICY_VERSION = "validation-policy-3"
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
    #: Files the snapshot holds that could not be read while the locators were checked. Their locators are neither
    #: proven nor refuted, so the candidate is left for a person instead of being rejected as outside the snapshot.
    unreadable_paths: frozenset[str] = frozenset()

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
    unreadable: list[str] = []
    for o in subject.observations:
        loc = o["locator"]
        path = str(loc["path"])
        if path not in subject.line_counts:
            if path in subject.unreadable_paths:
                unreadable.append(f"{path}: could not be read")
            else:
                bad.append(f"{path}: not in the snapshot")
            continue
        start, end = loc.get("start_line"), loc.get("end_line")
        if start is None or end is None:
            # A finding the tool reported without a span - a Dockerfile's image user, a Pod's missing security context -
            # resolves to its file and nothing more. There is no line to convert and no span to compare, and inventing
            # one would name a place the tool never pointed at.
            continue
        if not 1 <= int(start) <= int(end) <= subject.line_counts[path]:
            bad.append(f"{path}: lines {start}-{end} are outside the file")
    if bad:
        return Predicate("locator_resolves", "fail", "; ".join(sorted(set(bad))[:3]))
    if unreadable:
        return Predicate("locator_resolves", "unknown",
                         "; ".join(sorted(set(unreadable))[:3]) + ": in the snapshot but not readable here")
    return Predicate("locator_resolves", "pass",
                     "every locator resolves to a file and, where the tool gave one, a span")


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


def _bound_span(subject: Subject, observation: Mapping[str, Any], sources: frozenset[tuple[str, str]]) -> bool:
    """Check that one observation carries its own registered source, rule and complete line span."""
    cap = observation.get("capability") or {}
    locator = observation.get("locator") or {}
    rule = observation.get("rule_id")
    tool = observation.get("tool_id")
    start, end = locator.get("start_line"), locator.get("end_line")
    path = locator.get("path")
    return (
        (tool, observation.get("kind")) in sources
        and tool == cap.get("tool_id")
        and rule == cap.get("rule_id")
        and rule in subject.rule_refs
        and cap.get("weakness_id") == subject.weakness_id
        and observation.get("weakness_id") == subject.weakness_id
        and type(start) is int and type(end) is int
        and isinstance(path, str)
        and 1 <= start <= end <= subject.line_counts.get(path, 0)
    )


def _recorded_source(subject: Subject, name: str, sources: frozenset[tuple[str, str]],
                     *, secret: bool = False) -> Predicate:
    observations = subject.tool_observations
    ok = bool(observations) and all(
        _bound_span(subject, obs, sources) and (not secret or obs.get("payload") == {})
        for obs in observations
    )
    return Predicate(name, "pass" if ok else "fail",
                     "every observation has the capability's reviewed source, rule and line span"
                     if ok else "an observation lacks the required source, rule, line span or redaction")


def _package_setting(subject: Subject) -> Predicate:
    return _recorded_source(subject, "package_setting_at_reviewed_span", frozenset({("internal-checks", "rule_match")}))


def _redacted_secret(subject: Subject) -> Predicate:
    return _recorded_source(subject, "secret_rule_and_span_without_payload",
                            frozenset({("gitleaks", "secret_match")}), secret=True)


def _iac_setting(subject: Subject) -> Predicate:
    return _recorded_source(subject, "iac_check_at_reviewed_span",
                            frozenset({("trivy", "misconfiguration"), ("dockerfile-checks", "rule_match")}))


def _route_observation(subject: Subject) -> Predicate:
    # The reviewed check establishes the route-specific condition. Validation checks the returned evidence;
    # a span is not an independent reconstruction of a dataflow path.
    return _recorded_source(subject, "route_check_at_reviewed_span", frozenset({("flow-checks", "rule_match")}))


#: The families a weakness can use, and the predicates each one runs. The predicates are code because they are logic;
#: the names and what each family means are in ``deterministic/families.py``, which has no import-time load so the
#: generator can read it while the published table is stale. Which weakness uses which family is data: the weakness
#: record declares it, and ``catalog/families.json`` is generated from those records rather than edited by hand.
FAMILY_PREDICATES_BY_FAMILY: dict[str, tuple[Callable[[Subject], Predicate], ...]] = {
    "rule": (_rule_matched,),
    "advisory": (_advisory_match,),
    "package_setting": (_package_setting,),
    "redacted_secret": (_redacted_secret,),
    "iac_setting": (_iac_setting,),
    "route_observation": (_route_observation,),
    "none": (),
}

FAMILIES_FILE = Path("catalog/families.json")
WEAKNESSES_DIR = Path("catalog/weaknesses")


@dataclass(frozen=True)
class Families:
    """Which family each weakness uses, read from the file that declares them."""

    mapping: dict[str, str]


class FamiliesUnavailable(RuntimeError):
    """``catalog/families.json`` is missing or wrong. The service does not start on a table it did not read."""


def _declared(root: Path) -> tuple[dict[str, str], dict[str, str]]:
    """The family definitions and the generated mirror, from the file that publishes them."""
    path = root / FAMILIES_FILE
    if not path.is_file():
        raise FamiliesUnavailable(f"{FAMILIES_FILE} is missing from {path.parent}")
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise FamiliesUnavailable(f"{FAMILIES_FILE}: {exc}") from exc
    declared = doc.get("families") if isinstance(doc, dict) else None
    mirror = doc.get("weaknesses") if isinstance(doc, dict) else None
    if not isinstance(declared, dict) or not declared:
        raise FamiliesUnavailable(f"{FAMILIES_FILE}: no families block")
    if not isinstance(mirror, dict) or not mirror:
        raise FamiliesUnavailable(f"{FAMILIES_FILE}: no weaknesses block")
    for name in sorted(declared):
        if name not in FAMILY_PREDICATES_BY_FAMILY:
            raise FamiliesUnavailable(f"{FAMILIES_FILE}: family {name} has no predicates in code")
    return declared, mirror


def declared_families(root: Path | None = None) -> dict[str, str]:
    """The families a record may name, from the file that defines them."""
    return _declared(root or repo_root())[0]


def _from_records(root: Path, declared: dict[str, str]) -> dict[str, str]:
    """Which family each weakness uses, read from the records that declare it."""
    directory = root / WEAKNESSES_DIR
    if not directory.is_dir():
        raise FamiliesUnavailable(f"{WEAKNESSES_DIR} is missing from {root}")
    mapping: dict[str, str] = {}
    for path in sorted(directory.glob("*.json")):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise FamiliesUnavailable(f"{WEAKNESSES_DIR}/{path.name}: {exc}") from exc
        weakness_id = record.get("id") if isinstance(record, dict) else None
        family = record.get("family") if isinstance(record, dict) else None
        if not isinstance(weakness_id, str):
            raise FamiliesUnavailable(f"{WEAKNESSES_DIR}/{path.name}: no id")
        if not isinstance(family, str) or family not in FAMILY_PREDICATES_BY_FAMILY:
            raise FamiliesUnavailable(f"{weakness_id}: family {family!r}, which has no predicates in code")
        if family not in declared:
            raise FamiliesUnavailable(f"{weakness_id}: family {family}, which the families block does not define")
        mapping[weakness_id] = family
    if not mapping:
        raise FamiliesUnavailable(f"{WEAKNESSES_DIR}: no weakness record declares a family")
    return mapping


def load_families(root: Path | None = None) -> Families:
    """Which family each weakness uses: the records declare it, and the file that publishes it must agree.

    The weakness record is the source. ``catalog/families.json`` carries the family definitions, which are policy, and a
    generated mirror of the mapping, which a reader can look at without opening fifty files; the mirror is checked
    against the records here and by ``scripts/generate_families.py --check`` in the suite, so it cannot drift.

    A missing file, a record with no family, a family with no predicates in code and a mirror that disagrees with the
    records are all the same class of accident - the tree cannot answer how a weakness is judged - and get the same
    answer: raise, so the service does not start on a table it could not read.
    """
    base = root or repo_root()
    declared, mirror = _declared(base)
    mapping = _from_records(base, declared)
    if mirror != mapping:
        stale = [f"{wid}: the record says {mapping.get(wid, 'nothing')} and the file says {mirror.get(wid, 'nothing')}"
                 for wid in sorted(set(mirror) | set(mapping)) if mirror.get(wid) != mapping.get(wid)]
        raise FamiliesUnavailable(
            f"{FAMILIES_FILE}: the generated mapping is out of date with the records - "
            + "; ".join(stale[:6])
            + ("; and more" if len(stale) > 6 else "")
            + ". Run scripts/generate_families.py.")
    return Families(mapping)


FAMILIES = load_families()

#: Family predicates by weakness. A weakness absent here has no defined predicates and cannot be validated.
FAMILY_PREDICATES: dict[str, tuple[Callable[[Subject], Predicate], ...]] = {
    weakness_id: FAMILY_PREDICATES_BY_FAMILY[family] for weakness_id, family in FAMILIES.mapping.items()
}


def evaluate(subject: Subject) -> Decision:
    """The deterministic decision for one candidate."""
    family = FAMILY_PREDICATES.get(subject.weakness_id)
    predicates = [_resolves(subject), _in_scope(subject), _deterministic(subject), _supported(subject)]
    if not family:  # absent, or recorded as a family with no predicates: both are "nothing to check against"
        # "none" is an answer, not a gap: a weakness recorded that way is not waiting for predicates to be written.
        recorded_none = FAMILIES.mapping.get(subject.weakness_id) == "none"
        predicates.append(Predicate(
            "family_predicates_defined", "unknown",
            f"{subject.weakness_id} is recorded with no validation predicates" if recorded_none
            else f"{subject.weakness_id} has no validation predicates yet"))
    else:
        predicates += [p(subject) for p in family]
    by = {p.name: p for p in predicates}
    if by["locator_resolves"].state == "fail" or by["in_checked_scope"].state == "fail":
        level: Level = "E0"
    elif by["locator_resolves"].state == "unknown":
        # The file is in the snapshot and this process could not read it. That is not a locator outside the tree, so it
        # is not rejected; it is a candidate nobody has checked, which is what needs_review is for (ERR-13).
        level = "E1"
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
        "E1": "resolvable, but no reviewed check observed it: a person has to confirm"
              if by["locator_resolves"].state == "pass"
              else "a locator could not be checked against the snapshot: a person has to confirm",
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


def needs_reviewer(decision: Decision, subject: Subject) -> bool:
    """Whether this candidate is worth a reviewer call: the policy left it unresolved **and** a reviewer can move it.

    Two conditions, and the second is the owner's decision of 13 December 2026 (TX-042). A candidate the policy
    validated or rejected is settled and never sent. A candidate it left ``needs_review`` is sent only when the model
    raised it: a rule-origin candidate is the deterministic layer's own finding, the reviewer's answer cannot change its
    state, and up to four reviewer calls - a third of a review's twelve-call budget - were buying an annotation nothing
    can act on. Paying that for a comment nobody can act on is the wrong trade.

    The cost, recorded with the decision: those candidates lose their reviewer annotation, and a future reader who wants
    it back needs a cheaper path than a full model call.
    """
    return decision.state == "needs_review" and subject.origin == "agent"
