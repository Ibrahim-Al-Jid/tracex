"""Version matching written independently of OSV-Scanner, used only to check its matches (R1.2 dependency precision).

Two readings of "is this version affected":

- `affected_by` follows the OSV schema for an `affected` entry: an explicit `versions` list, or SEMVER and ECOSYSTEM ranges made of
  `introduced`, `fixed` and `last_affected` events, applied in version order. Prerelease versions order as semver says.
- `npm_range_satisfies` follows the npm range language the registry's advisory service answers in (`>=1.0.0 <1.2.11 || >=2.0.0 <2.1.0`),
  including the node-semver rule that a prerelease version satisfies a range only when one of its comparators names a prerelease of
  the same major.minor.patch.

Neither reads the advisory snapshot through OSV-Scanner, so agreement is evidence the match logic is not wrong, not evidence the advisory
data is right. Versions that are not semver return None and are counted by the caller, never guessed.
"""

from __future__ import annotations

import re
from typing import Any

_SEMVER = re.compile(r"^v?(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$")
Key = tuple[tuple[int, int, int], tuple[Any, ...]]
_ZERO: Key = ((0, 0, 0), (0, ()))


def parse(version: str) -> Key | None:
    m = _SEMVER.match(version.strip())
    if not m:
        return None
    major, minor, patch, pre = m.groups()
    core = (int(major), int(minor or 0), int(patch or 0))
    if pre is None:
        return core, (1,)  # a release sorts above every prerelease of the same core
    ids = tuple((0, int(p), "") if p.isdigit() else (1, 0, p) for p in pre.split("."))
    return core, (0, ids)


def has_prerelease(version: str) -> bool:
    k = parse(version)
    return k is not None and k[1][0] == 0 and k != _ZERO


def _event_key(value: str) -> Key | None:
    return _ZERO if value == "0" else parse(value)


def in_range(version: str, events: list[dict[str, str]]) -> bool | None:
    """OSV range semantics. None when the version or an event is not semver."""
    v = parse(version)
    if v is None:
        return None
    ordered: list[tuple[Key, int, str]] = []
    for e in events:
        ((kind, value),) = e.items()
        k = _event_key(value)
        if k is None:
            return None
        ordered.append((k, 0 if kind == "introduced" else 1, kind))
    affected = False
    for k, _, kind in sorted(ordered):
        if kind == "introduced" and v >= k:
            affected = True
        elif (kind == "fixed" and v >= k) or (kind == "last_affected" and v > k):
            affected = False
    return affected


def affected_by(version: str, entry: dict[str, Any]) -> bool | None:
    """One OSV `affected` entry. True when listed in `versions` or inside a SEMVER or ECOSYSTEM range."""
    if version in entry.get("versions", []):
        return True
    unknown = False
    for rng in entry.get("ranges", []):
        if rng.get("type") not in ("SEMVER", "ECOSYSTEM"):
            continue
        hit = in_range(version, rng["events"])
        if hit:
            return True
        unknown = unknown or hit is None
    return None if unknown else False


_COMPARATOR = re.compile(r"(>=|<=|>|<|=)?\s*v?([^\s<>=]+)")


def npm_range_satisfies(version: str, expression: str) -> bool | None:
    """node-semver `satisfies` without includePrerelease, for the simple ranges advisories use."""
    v = parse(version)
    if v is None:
        return None
    for alternative in expression.split("||"):
        comparators = [(op or "=", x) for op, x in _COMPARATOR.findall(alternative.strip()) if x not in ("*", "")]
        parsed = [(op, parse(x), x) for op, x in comparators]
        if any(p is None for _, p, _ in parsed):
            return None
        ok = True
        for op, k, _ in parsed:
            assert k is not None
            ok = ok and {">=": v >= k, "<=": v <= k, ">": v > k, "<": v < k, "=": v == k}[op]
        if ok and v[1][0] == 0 and not any(k is not None and k[1][0] == 0 and k[0] == v[0] for _, k, _ in parsed):
            ok = False  # a prerelease only satisfies a range that names a prerelease of its own major.minor.patch
        if ok:
            return True
    return False
