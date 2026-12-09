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

import difflib
import hashlib
import itertools
import re
from collections import defaultdict
from pathlib import Path

from tests.catalog_evidence import PIPELINE_PROVEN, SEEDED_RUN_PROVEN

from tracex.core.limits import repo_root
from tracex.deterministic.catalog import SUPPORT_STATES, Registry, load_registry

REGISTRY = load_registry()
ROOT = repo_root()

#: The states that claim the check is written and proved by its fixtures, so both fixture kinds must be on disk.
PROVEN_STATES = frozenset({"implemented", "integrated", "functionally_verified", "supported"})


def _fixture_files(capability: dict, kind: str, root: Path = ROOT) -> list[Path]:
    """The files under one fixture directory, named by the record's own path rather than by a convention."""
    relative = (capability.get("fixtures") or {}).get(kind)
    if not relative:
        return []
    directory = root / relative
    if not directory.is_dir():
        return []
    return sorted(path for path in directory.rglob("*") if path.is_file())


def _fixture_digest(capability: dict, kind: str, root: Path = ROOT) -> str:
    # Content only, in file-name order: the same fixture in two capability folders is the duplicate this looks for,
    # so the folder it happens to live in cannot be part of what makes two fixtures different.
    digest = hashlib.sha256()
    for path in _fixture_files(capability, kind, root):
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
    "functionally_verified": ("pipeline_run", "fixed", "seeded_run"),
    "supported": ("pipeline_run", "fixed", "near_miss", "seeded_run"),
}

#: The states that claim nothing about a check being written, so no evidence is owed for them.
CLAIMS_NOTHING = frozenset({"planned", "unsupported"})


def _missing_evidence(capability: dict) -> list[str]:
    """The evidence this record's state claims and the tree does not hold, one name per missing artifact."""
    missing = []
    for need in RUNG_EVIDENCE[capability["support_state"]]:
        if need == "pipeline_run":
            if capability["id"] not in PIPELINE_PROVEN:
                missing.append("a run of the pipeline (its id is not in tests/catalog_evidence.py PIPELINE_PROVEN)")
        elif need == "seeded_run":
            if not any(capability["id"] in proven for proven in SEEDED_RUN_PROVEN.values()):
                missing.append("a run over the generated seeded repository at its scope phase "
                               "(its id is in no phase of SEEDED_RUN_PROVEN)")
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


def test_every_seeded_run_phase_is_a_phase_the_manifest_has() -> None:
    """A phase key the manifest does not have is a run nobody can re-do, and its entries would be unfalsifiable."""
    from tests.seeded_repo import load

    phases = set(load()["phases"])
    unknown = sorted(set(SEEDED_RUN_PROVEN) - phases)
    assert not unknown, f"SEEDED_RUN_PROVEN names phases the manifest does not: {unknown}"


def test_every_seeded_run_entry_is_a_record() -> None:
    """An entry for a record that does not exist lets a deleted record keep a proof."""
    unknown = sorted(set().union(*SEEDED_RUN_PROVEN.values()) - set(REGISTRY.capabilities))
    assert not unknown, f"listed as found by a seeded run with no record: {unknown}"


def test_the_pipeline_proven_set_names_records_that_exist() -> None:
    """A stale id in the set would let a deleted record keep a proof, and a typo would let a record be promoted on it."""
    unknown = sorted(PIPELINE_PROVEN - set(REGISTRY.capabilities))
    assert not unknown, f"listed as pipeline-proven with no record: {unknown}"


#: How alike two positive fixtures have to read, once comments and whitespace are gone, to be one concept written twice.
#: Measured on this tree rather than picked: inside one weakness the highest pair that is legitimately two records is
#: 0.788, the npm lifecycle-script and unpinned-range fixtures, which read the same package.json for two different
#: defects. A copy that differs by a renamed identifier reads 0.946 on a fixture of this size, so the line sits in the
#: gap between them rather than at a number that felt strict.
NEAR_DUPLICATE_RATIO = 0.90

#: What a comparison strips before it reads two fixtures: a comment is not what a check detects, and whitespace is not
#: either, so a copy with a fresh comment on top is the same fixture. The comparison is over tokens rather than
#: characters: on characters difflib discounts the common ones once a string passes two hundred of them, which turned a
#: renamed identifier into a ratio of 0.66 on a fixture where the tokens differed by three.
_COMMENT = re.compile(r"^\s*(#|//).*$", re.MULTILINE)
_BLOCK_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
_TOKEN = re.compile(r"[A-Za-z_][A-Za-z_0-9]*|\d+|\S")


def _positive_tokens(capability: dict, root: Path = ROOT) -> list[str]:
    """A positive fixture as the tokens a similarity check can read: comments gone, whitespace gone, file by file."""
    tokens: list[str] = []
    for path in _fixture_files(capability, "positive", root):
        text = _COMMENT.sub("", path.read_text(errors="replace"))
        tokens.append(path.suffix)
        tokens.extend(_TOKEN.findall(_BLOCK_COMMENT.sub("", text)))
    return tokens


def near_duplicate_pairs(registry: Registry, root: Path = ROOT) -> list[tuple[str, str]]:
    """Every pair of one weakness's capabilities whose positive fixtures read as the same tree with trivial differences.

    The weakness is the concept, so this compares inside one weakness: two capabilities of WK-016 proved by nearly the
    same tree are the same idea twice, while WK-001's cookie flag and WK-014's cookie flag are two different flags that
    happen to be shown on similar apps, and a check that flagged them would be flagging the catalogue's shape rather
    than a duplicate. A copy that crossed a weakness boundary is the exact-duplicate check's business, one test up.
    """
    capabilities = {cap_id: capability for cap_id, capability in registry.capabilities.items()
                    if _fixture_files(capability, "positive", root)}
    tokens = {cap_id: _positive_tokens(capability, root) for cap_id, capability in capabilities.items()}
    return sorted(
        (a, b) for a, b in itertools.combinations(sorted(tokens), 2)
        if capabilities[a]["weakness_id"] == capabilities[b]["weakness_id"]
        and difflib.SequenceMatcher(None, tokens[a], tokens[b], autojunk=False).ratio() >= NEAR_DUPLICATE_RATIO
    )


def test_no_two_positive_fixtures_read_as_the_same_tree() -> None:
    """The exact-duplicate check one step out: two records proved by fixtures that differ by a comment or a rename are
    one concept written twice, and the merge belongs in the catalogue rather than in a reviewer's memory."""
    found = near_duplicate_pairs(REGISTRY)
    new = [pair for pair in found if frozenset(pair) not in DUPLICATE_ALLOWLIST]
    assert not new, "capabilities whose positive fixtures read as the same tree:\n" + "\n".join(
        f"  {a} ~ {b}" for a, b in new)


def test_the_near_duplicate_comparison_names_a_copy_that_differs_by_a_rename(tmp_path: Path) -> None:
    """The checker's own guard, on a tree built here: a copy with one identifier renamed is reported by both ids, and a
    comparison that has gone blind fails here before it fails a reviewer. The second pair is the control: two fixtures
    that share a shape and nothing else are not reported, so the comparison is not simply reporting everything."""
    app = (
        "const express = require('express');\n"
        "const session = require('express-session');\n"
        "const app = express();\n"
        "app.use(session({ secret: 'k', cookie: { secure: false, httpOnly: true } }));\n"
        "app.get('/', (req, res) => res.send('ok'));\n"
        "module.exports = app;\n"
    )
    for name, body in (
        ("first/positive/app.js", app),
        # The copy: one identifier renamed, which is not new evidence about the check.
        ("copy/positive/app.js", app.replace("app.", "server.").replace("const app =", "const server =")),
        ("other/positive/app.js", "import os\nKEY = os.environ['KEY']\nprint('unrelated tree', KEY)\n"),
    ):
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body, encoding="utf-8")
    registry = Registry()
    registry.capabilities = {
        "CAP-A": {"id": "CAP-A", "weakness_id": "WK-001", "fixtures": {"positive": "first/positive"}},
        "CAP-B": {"id": "CAP-B", "weakness_id": "WK-001", "fixtures": {"positive": "copy/positive"}},
        "CAP-C": {"id": "CAP-C", "weakness_id": "WK-001", "fixtures": {"positive": "other/positive"}},
        # A different weakness with the same tree is the exact-duplicate check's finding, not this one's.
        "CAP-D": {"id": "CAP-D", "weakness_id": "WK-014", "fixtures": {"positive": "copy/positive"}},
    }
    assert near_duplicate_pairs(registry, tmp_path) == [("CAP-A", "CAP-B")]


def test_every_record_names_a_state_on_the_ladder() -> None:
    """A state outside the ladder is a promotion nobody can review, and the registry's own list is the ladder."""
    unknown = [
        (capability["id"], capability["support_state"])
        for capability in REGISTRY.capabilities.values()
        if capability["support_state"] not in SUPPORT_STATES
    ]
    assert not unknown, f"support states outside {SUPPORT_STATES}: {unknown}"
