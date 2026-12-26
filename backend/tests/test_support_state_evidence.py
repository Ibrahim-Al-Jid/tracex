"""REQ-025: a record's `support_state` is the state its own fixtures and scan record earn.

The registry refuses a promotion without its evidence at load time (`catalog.py`), and
`test_catalog_promotion.py` checks that a record claiming an earned state has the four fixtures and a scan record. What
neither did is check the pair per record in both directions: a capability whose own artifacts meet the whole bar while
its record still says `implemented` passed both, so the catalogue could sit below its own evidence and nobody would see
it. That is the gap `docs/blueprint/07-delivery.md` names at the end of phase 2, and this file is what closes it.

The bar is the one the promotion scan was measured against: four fixture kinds on disk, a scan record under
`docs/records/` naming the capability, and a row in `docs/records/corpus/phase5-promotion-evidence.json` where every
tree finished, the positive reported at least one of its own findings, and the clean, fixed and near-miss trees reported
none - with the near-miss baseline agreeing.

A record that meets the bar and is not declared `supported` has to be named in `HELD` with the reason it is held, so a
hold is a written decision rather than an omission. `HELD` can only shrink: an entry that no longer needs holding fails
the suite.
"""
from __future__ import annotations

import json
from pathlib import Path

from tracex.core.limits import repo_root
from tracex.deterministic.catalog import load_registry

REGISTRY = load_registry()
ROOT = repo_root()
EVIDENCE = ROOT / "docs/records/corpus/phase5-promotion-evidence.json"
NEAR_MISS = ROOT / "docs/records/corpus/near-miss-baseline.json"
KINDS = ("positive", "clean", "fixed", "near_miss")

#: The five capabilities that earned `supported` under the step-zero bar, before the step-1.7 measurements existed.
#: `test_catalog_promotion.py` names them for the same reason: they carry no row in the promotion evidence.
PRE_MEASUREMENT = frozenset({
    "CAP-WK-001-express-session", "CAP-WK-002-pypi-lockfile", "CAP-WK-016-cors-any-origin-credentials",
    "CAP-WK-017-npm-non-registry-dependency", "CAP-WK-025-aws-access-token",
})

#: Records whose artifacts meet the bar and whose state is deliberately left below it, with the reason. Empty means every
#: record is at the state its evidence earns.
HELD: dict[str, str] = {}


def _fixture_files(capability: dict, kind: str) -> list[Path]:
    relative = (capability.get("fixtures") or {}).get(kind)
    if not relative:
        return []
    directory = ROOT / relative
    if not directory.is_dir():
        return []
    return sorted(path for path in directory.rglob("*") if path.is_file())


def _scan_record(capability: dict) -> bool:
    proof = capability.get("proof_scan")
    if not isinstance(proof, str) or not proof.startswith("docs/records/"):
        return False
    path = ROOT / proof
    return path.is_file() and capability["id"] in path.read_text(encoding="utf-8")


def _rows() -> dict[str, dict]:
    return json.loads(EVIDENCE.read_text(encoding="utf-8"))


def _near_miss() -> dict[str, dict]:
    return json.loads(NEAR_MISS.read_text(encoding="utf-8"))["capabilities"]


def _earns_supported(capability: dict, rows: dict[str, dict], near_miss: dict[str, dict]) -> bool:
    """Whether this record's own artifacts meet the bar the promotion scan was measured against."""
    if any(not _fixture_files(capability, kind) for kind in KINDS):
        return False
    if not _scan_record(capability):
        return False
    if capability["id"] in PRE_MEASUREMENT:
        return True
    proof = rows.get(capability["id"])
    if not proof or set(proof.get("fixtures", {})) != set(KINDS):
        return False
    evidence = REGISTRY.tools[capability["tool_id"]].get("evidence")
    for kind, outcome in proof["fixtures"].items():
        if outcome.get("state") != "completed":
            return False
        # A `files` tool owes a reviewed count; a `findings` tool owes findings on the positive tree and none elsewhere,
        # which the two branches below already ask for (catalog.TOOL_EVIDENCE).
        if evidence == "files" and not outcome.get("reviewed_count", 0) > 0:
            return False
        if kind == "positive":
            if not outcome.get("own_rule_findings", 0) > 0:
                return False
        elif outcome.get("own_rule_findings", 0) != 0:
            return False
    row = near_miss.get(capability["id"])
    return bool(row) and row.get("state") == "completed" and row.get("own_weakness") == 0


def test_a_record_that_earns_supported_is_declared_supported() -> None:
    """The gap: a capability whose artifacts meet the bar cannot keep saying `implemented` without a written reason."""
    rows, near_miss = _rows(), _near_miss()
    below = sorted(
        capability["id"]
        for capability in REGISTRY.capabilities.values()
        if _earns_supported(capability, rows, near_miss)
        and capability["support_state"] != "supported"
        and capability["id"] not in HELD
    )
    assert not below, ("records whose own fixtures and scan record meet the promotion bar but whose state is below it, "
                       "with no reason recorded in HELD:\n" + "\n".join(f"  {cap_id}" for cap_id in below))


def test_a_record_declared_supported_earns_it() -> None:
    """The other direction, per record: a `supported` claim is backed by that record's own artifacts."""
    rows, near_miss = _rows(), _near_miss()
    unsupported = sorted(
        capability["id"]
        for capability in REGISTRY.capabilities.values()
        if capability["support_state"] == "supported" and not _earns_supported(capability, rows, near_miss)
    )
    assert not unsupported, ("records that claim `supported` without the fixtures, the scan record and the measured "
                             "quiet trees behind them:\n" + "\n".join(f"  {cap_id}" for cap_id in unsupported))


def test_every_held_record_still_needs_holding() -> None:
    """A hold is a decision about today's artifacts, so the list can only shrink."""
    rows, near_miss = _rows(), _near_miss()
    stale = sorted(cap_id for cap_id in HELD
                   if cap_id not in REGISTRY.capabilities
                   or _earns_supported(REGISTRY.capabilities[cap_id], rows, near_miss))
    assert not stale, ("records held for a reason that no longer holds, or that do not exist, delete them: "
                       + ", ".join(stale))


def test_every_hold_says_why() -> None:
    empty = sorted(cap_id for cap_id, reason in HELD.items() if not reason.strip())
    assert not empty, f"records held with no reason written: {empty}"
