"""Catalogue promotion requires real fixture, corpus and applicable benchmark evidence."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from pathlib import Path

from tracex.core.limits import repo_root
from tracex.deterministic.catalog import SUPPORT_STATES, load_registry

REGISTRY = load_registry()
ROOT = repo_root()

#: The states that claim the check is written and proved by its fixtures, so both fixture kinds must be on disk.
PROVEN_STATES = frozenset({"implemented", "integrated", "functionally_verified", "supported"})

#: The states that claim a person proved the check rather than only wrote it. `implemented` is not one of them: a
#: capability can be implemented on the strength of its rules and the two fixtures that show they fire and stay quiet.
#: Above that the claim is that the check was run against a real scan and that its silence means something, which takes
#: the fix and the near miss as well (detection catalogue, step 0.6).
EARNED_STATES = frozenset({"integrated", "functionally_verified", "supported"})

#: What an earned state has to be able to show: the tree it reports on, the tree it must stay quiet on, the same tree
#: with the problem fixed, and a tree that only looks like the problem.
REQUIRED_KINDS = ("positive", "clean", "fixed", "near_miss")


def _fixture_files(capability: dict, kind: str) -> list[Path]:
    """The files under one fixture directory, named by the record's own path rather than by a convention."""
    relative = (capability.get("fixtures") or {}).get(kind)
    if not relative:
        return []
    directory = ROOT / relative
    if not directory.is_dir():
        return []
    return sorted(path for path in directory.rglob("*") if path.is_file())


def _fixture_digest(capability: dict, kind: str) -> str:
    # Content only, in file-name order: the same fixture in two capability folders is the duplicate this looks for,
    # so the folder it happens to live in cannot be part of what makes two fixtures different.
    digest = hashlib.sha256()
    for path in _fixture_files(capability, kind):
        digest.update(path.read_bytes())
    return digest.hexdigest()


def test_every_claimed_state_has_both_fixtures() -> None:
    """The gate: a record that claims to be proved by fixtures has them, and each one carries at least one file."""
    proved = [c for c in REGISTRY.capabilities.values() if c["support_state"] in PROVEN_STATES]
    # Without this, a catalogue whose every record sat at `planned` would pass this test with nothing checked at all.
    assert proved, "no record claims a proved state, so there is nothing here to check"
    missing = [
        (capability["id"], capability["support_state"], kind)
        for capability in proved
        for kind in ("positive", "clean")
        if not _fixture_files(capability, kind)
    ]
    assert not missing, "records claiming a proved state with no fixture behind it:\n" + "\n".join(
        f"  {cap_id} ({state}) has no {kind} fixture" for cap_id, state, kind in missing
    )


#: Duplicates that exist today, frozen so the set can only shrink and so the finding is visible in review rather than
#: fixed by weakening the check. The detection catalogue is where the catalogue grows, and the merge belongs there with the records.
#: Empty, and it stays empty: the one entry it held was WK-025's two secrets capabilities, which were proved by the same
#: three files until each got a positive tree of its own. A duplicate found from now on is reported, never allowlisted.
DUPLICATE_ALLOWLIST: frozenset[frozenset[str]] = frozenset()


def test_no_two_positive_fixtures_are_the_same() -> None:
    """Two capabilities proved by identical input are one capability, so the duplicate is reported, not tolerated."""
    by_digest: dict[str, list[str]] = defaultdict(list)
    for capability in REGISTRY.capabilities.values():
        if _fixture_files(capability, "positive"):
            by_digest[_fixture_digest(capability, "positive")].append(capability["id"])
    found = {frozenset(ids) for ids in by_digest.values() if len(ids) > 1}
    new = sorted(sorted(group) for group in found - DUPLICATE_ALLOWLIST)
    assert not new, "capabilities whose positive fixtures are the same files:\n" + "\n".join(f"  {' = '.join(group)}" for group in new)
    stale = sorted(sorted(group) for group in DUPLICATE_ALLOWLIST - found)
    assert not stale, f"allowlisted duplicates that no longer exist, delete them: {stale}"


def test_every_record_names_a_state_on_the_ladder() -> None:
    """A state outside the ladder is a promotion nobody can review, and the registry's own list is the ladder."""
    unknown = [
        (capability["id"], capability["support_state"])
        for capability in REGISTRY.capabilities.values()
        if capability["support_state"] not in SUPPORT_STATES
    ]
    assert not unknown, f"support states outside {SUPPORT_STATES}: {unknown}"


def _scan_record(capability: dict) -> bool:
    """The scan a state rests on: a record under `docs/records/` that names this capability and exists on disk."""
    proof = capability.get("proof_scan")
    if not isinstance(proof, str) or not proof.startswith("docs/records/"):
        return False
    path = ROOT / proof
    if not path.is_file():
        return False
    return capability["id"] in path.read_text(encoding="utf-8")


def test_the_fixture_kinds_the_bar_needs_are_declared() -> None:
    """The bar cannot be met by a fixture kind the registry refuses: the two kinds have to exist to be required."""
    from tracex.deterministic.catalog import FIXTURE_KINDS

    assert {"fixed", "near_miss"} <= set(FIXTURE_KINDS)


def test_an_earned_state_needs_a_scan_a_fix_and_a_near_miss() -> None:
    """The gate for every state above `implemented`: a real scan, a fixed fixture and a near-miss fixture.

    A state is raised by evidence or not at all. `implemented` says the rules exist and fire; `integrated`,
    `functionally_verified` and `supported` say a person ran the check and saw what it did, so the record has to name the
    scan and carry the two fixture kinds that make the claim checkable - the positive tree with the problem corrected,
    which the check must leave alone, and a tree that looks like the problem and is not, which it must also leave alone.
    """
    earned = [c for c in REGISTRY.capabilities.values() if c["support_state"] in EARNED_STATES]
    assert earned, "no record claims an earned state, so there is nothing here to check"
    missing = [(c["id"], kind) for c in earned for kind in REQUIRED_KINDS if not _fixture_files(c, kind)]
    assert not missing, "records claiming an earned state without the fixtures behind it:\n" + "\n".join(
        f"  {cap_id} ({REGISTRY.capabilities[cap_id]['support_state']}) has no {kind} fixture"
        for cap_id, kind in missing)
    unproved = [(c["id"], c.get("proof_scan")) for c in earned if not _scan_record(c)]
    assert not unproved, "records claiming an earned state with no scan record behind it:\n" + "\n".join(
        f"  {cap_id} names {proof!r}, which is not a record under docs/records/ naming that capability"
        for cap_id, proof in unproved)


# These five earned support under the step-zero bar before the step-1.7 measurements existed.
# They still have to pass the fixture and recorded-scan requirements above.
PRE_MEASUREMENT = frozenset({
    "CAP-WK-001-express-session", "CAP-WK-002-pypi-lockfile", "CAP-WK-016-cors-any-origin-credentials",
    "CAP-WK-017-npm-non-registry-dependency", "CAP-WK-025-aws-access-token",
})
PHASE5_PROOF = ROOT / "docs/records/corpus/phase5-promotion-evidence.json"


def test_new_earned_states_have_a_completed_corpus_and_applicable_benchmark() -> None:
    earned = {c["id"]: c for c in REGISTRY.capabilities.values()
              if c["support_state"] in EARNED_STATES and c["id"] not in PRE_MEASUREMENT}
    if not earned:
        assert not PHASE5_PROOF.exists(), "promotion evidence exists but no new state was earned"
        return
    from tests.test_fixture_suite import PHASE5_PROMOTED

    assert {cid for cid, cap in earned.items() if cap["support_state"] == "supported"} == PHASE5_PROMOTED
    records = json.loads(PHASE5_PROOF.read_text(encoding="utf-8"))
    assert set(records) == set(earned), "each new earned state must have a matching proof row"
    corpus = json.loads((ROOT / "docs/records/corpus/near-miss-baseline.json").read_text(encoding="utf-8"))
    owasp = json.loads((ROOT / "docs/records/corpus/owasp-python-baseline.json").read_text(encoding="utf-8"))
    assert owasp["state"] == "completed"
    for cid, cap in earned.items():
        proof = records[cid]
        assert set(proof["fixtures"]) == set(REQUIRED_KINDS), cid
        assert proof["near_miss_own_findings"] == corpus["capabilities"][cid]["own_weakness"] == 0, cid
        assert corpus["capabilities"][cid]["state"] == "completed", cid
        # What the bar asks a tree for depends on what the tool can answer. A tool that counts the files it opened owes a
        # reviewed count above zero; a tool that reports findings and never says how much it read - trivy's
        # misconfiguration scanner, gitleaks - owes the finding on the positive tree and silence on the three quiet ones,
        # which the two assertions below this loop already require. Asking it for a reviewed count asked for a number it
        # does not produce, and seven capabilities were held for that silence (catalog.TOOL_EVIDENCE).
        evidence = REGISTRY.tools[cap["tool_id"]].get("evidence")
        for kind, outcome in proof["fixtures"].items():
            assert outcome["path"] == cap["fixtures"][kind], (cid, kind)
            assert outcome["tree_digest"] == _fixture_digest(cap, kind), (cid, kind)
            assert outcome["state"] == "completed", (cid, kind)
            if evidence == "files":
                assert outcome["reviewed_count"] > 0, (cid, kind)
            else:
                assert evidence == "findings", (cid, evidence)
            if kind == "positive":
                assert outcome["own_rule_findings"] > 0, cid
            else:
                assert outcome["own_rule_findings"] == 0, (cid, kind)
            if cap["support_state"] == "supported" and kind == "positive":
                assert outcome["own_rule_validated"] > 0, cid
        cwes = {cwe.removeprefix("CWE-") for cwe in REGISTRY.weaknesses[cap["weakness_id"]]["cwe"]}
        applicable = {category: {"cases": row["cases"], "true_positive": row["true_positive"],
                                 "false_positive": row["false_positive"]}
                      for category, row in owasp["by_category"].items() if cwes.intersection(row["cwe"])}
        assert proof["owasp_categories"] == applicable, cid
