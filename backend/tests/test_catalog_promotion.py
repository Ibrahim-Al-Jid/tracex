"""The three mechanical checks the catalogue's growth depends on (plan phase 1, one of its three tests, not a gate).

At fifteen records a support state can be a hand-written string and nobody notices. At a hundred it is the default
outcome, so the checks that keep it honest are written before the growth rather than after it:

1. A support state cannot be claimed without the fixtures that are supposed to prove it. Today that means a positive
   fixture and a clean fixture on disk, each with at least one file, for every record above `planned`.
2. Two records whose positive fixtures are the same file are one record, not two. The fixture is the contract, so two
   capabilities that are proved by identical input are a merge waiting to happen.
3. Every capability record names a support state from the ladder, so a typo cannot pass as a promotion.

4. A state above `implemented` is earned, rung by rung, and the evidence each rung claims is named in one table:
   `integrated` needs a real run of the pipeline (tests/catalog_evidence.py), `functionally_verified` needs the positive
   tree repaired, `supported` needs a tree that resembles the defect without being it. A record that claims a rung the
   tree does not earn fails naming the record and the artifact it is missing, which is the point: the state is a claim
   about files, and a claim is only reviewable when the file it is missing can be named.
"""

from __future__ import annotations

import hashlib
from collections import defaultdict
from pathlib import Path

from tests.catalog_evidence import PIPELINE_PROVEN

from tracex.core.limits import repo_root
from tracex.deterministic.catalog import SUPPORT_STATES, load_registry

REGISTRY = load_registry()
ROOT = repo_root()

#: The states that claim the check is written and proved by its fixtures, so both fixture kinds must be on disk.
PROVEN_STATES = frozenset({"implemented", "integrated", "functionally_verified", "supported"})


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
#: fixed by weakening the check. Phase 5 is where the catalogue grows, and the merge belongs there with the records.
DUPLICATE_ALLOWLIST: frozenset[frozenset[str]] = frozenset(
    {
        # Both are Gitleaks rules proved by the same tree: the AWS key in it is also a generic API key, so one fixture
        # fires both. Either the second becomes a capability under one concept or the two concepts are one; phase 5 decides
        # with the rest of the secrets family, which grows from one weakness to ten.
        frozenset({"CAP-WK-025-aws-access-token", "CAP-WK-025-generic-api-key"}),
    }
)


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


#: What each rung above `implemented` is earned with, and nothing else. `pipeline_run` is the set in
#: tests/catalog_evidence.py; the other two are fixture kinds, so a rung names the file that would have to exist for the
#: claim to be reviewable. A rung is a claim about artifacts on disk, not a stronger word for the one below it.
RUNG_EVIDENCE: dict[str, tuple[str, ...]] = {
    "integrated": ("pipeline_run",),
    "functionally_verified": ("pipeline_run", "fixed"),
    "supported": ("pipeline_run", "fixed", "near_miss"),
}

#: The states that claim nothing about a check being written, so no evidence is owed for them.
CLAIMS_NOTHING = frozenset({"planned", "unsupported"})


def _missing_evidence(capability: dict) -> list[str]:
    """The evidence this record's state claims and the tree does not hold, one name per missing artifact."""
    missing = []
    for need in RUNG_EVIDENCE[capability["support_state"]]:
        if need == "pipeline_run":
            if capability["id"] not in PIPELINE_PROVEN:
                missing.append("a run of the pipeline (its id is not in tests/catalog_evidence.py)")
        elif not _fixture_files(capability, need):
            missing.append(f"a {need} fixture")
    return missing


def test_a_state_above_implemented_has_the_evidence_it_claims() -> None:
    """The gate for every rung above `implemented`, naming the record and the artifact it is missing."""
    claimed = [c for c in REGISTRY.capabilities.values() if c["support_state"] in RUNG_EVIDENCE]
    assert claimed, "no record claims a state above `implemented`, so there is nothing here to check"
    unearned = {capability["id"]: _missing_evidence(capability) for capability in claimed}
    unearned = {cap_id: missing for cap_id, missing in unearned.items() if missing}
    assert not unearned, "records claiming a state the tree does not earn:\n" + "\n".join(
        f"  {cap_id} ({REGISTRY.capabilities[cap_id]['support_state']}) is missing {', '.join(missing)}"
        for cap_id, missing in sorted(unearned.items())
    )


def test_every_state_above_implemented_is_described_by_that_table() -> None:
    """A state added to the ladder without a line here is a promotion nobody can earn, so the table is closed too."""
    described = CLAIMS_NOTHING | {"implemented"} | set(RUNG_EVIDENCE)
    assert set(SUPPORT_STATES) == described, sorted(set(SUPPORT_STATES) ^ described)


def test_the_pipeline_proven_set_names_records_that_exist() -> None:
    """A stale id in the set would let a deleted record keep a proof, and a typo would let a record be promoted on it."""
    unknown = sorted(PIPELINE_PROVEN - set(REGISTRY.capabilities))
    assert not unknown, f"listed as pipeline-proven with no record: {unknown}"


def test_every_record_names_a_state_on_the_ladder() -> None:
    """A state outside the ladder is a promotion nobody can review, and the registry's own list is the ladder."""
    unknown = [
        (capability["id"], capability["support_state"])
        for capability in REGISTRY.capabilities.values()
        if capability["support_state"] not in SUPPORT_STATES
    ]
    assert not unknown, f"support states outside {SUPPORT_STATES}: {unknown}"
