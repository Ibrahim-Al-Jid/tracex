"""The three mechanical checks the catalogue's growth depends on (plan phase 1, one of its three tests, not a gate).

At fifteen records a support state can be a hand-written string and nobody notices. At a hundred it is the default
outcome, so the checks that keep it honest are written before the growth rather than after it:

1. A support state cannot be claimed without the fixtures that are supposed to prove it. Today that means a positive
   fixture and a clean fixture on disk, each with at least one file, for every record above `planned`.
2. Two records whose positive fixtures are the same file are one record, not two. The fixture is the contract, so two
   capabilities that are proved by identical input are a merge waiting to happen.
3. Every capability record names a support state from the ladder, so a typo cannot pass as a promotion.

The next rung is deliberately not asserted here. `integrated`, `functionally_verified` and `supported` are earned with
a real scan, a `fixed` fixture and a `near_miss` fixture, and those two fixture kinds do not exist yet: requiring them
now would fail the five records that are supported today, which is the phase 5 promotion rule and not this test. What
this file does assert is that no record claims a state it has no fixtures for at all.
"""

from __future__ import annotations

import hashlib
from collections import defaultdict
from pathlib import Path

from tracex.core.limits import repo_root
from tracex.intelligence.tools.registry import SUPPORT_STATES, load_registry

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


def test_every_record_names_a_state_on_the_ladder() -> None:
    """A state outside the ladder is a promotion nobody can review, and the registry's own list is the ladder."""
    unknown = [
        (capability["id"], capability["support_state"])
        for capability in REGISTRY.capabilities.values()
        if capability["support_state"] not in SUPPORT_STATES
    ]
    assert not unknown, f"support states outside {SUPPORT_STATES}: {unknown}"
