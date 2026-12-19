"""The register of the rules the pinned gitleaks binary's default config carries (detection catalogue, step 1.4).

``catalog/advisories/gitleaks-config/<version>.toml`` is the default config the pinned binary embeds, read out of the
binary byte for byte by ``tools/extract_gitleaks_config.py``. ``<version>.json`` is the register beside it: the binary's
digest and size, the config's digest and size, the rule count, and every rule id the config carries. Both are generated
and neither is hand-edited.

The refusals are the point, the same rule the trivy register follows. A register that is missing, empty, of another
version, without the binary's identity, with a count that disagrees with its rows, with a repeated rule id or with an id
that is not an id is an error rather than a pass with nothing to compare against. A capability may only name a rule the
register holds, so a hand-typed rule id cannot reach the catalogue.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REGISTER_DIR = Path("catalog") / "advisories" / "gitleaks-config"
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
RULE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")


class GitleaksConfigUnavailable(RuntimeError):
    """The register, or the config it cites, is missing or unusable."""


@dataclass(frozen=True)
class Rule:
    id: str
    description: str | None
    entropy: float | None


@dataclass(frozen=True)
class Register:
    version: str
    binary_sha256: str
    binary_size: int
    config_sha256: str
    config_size: int
    rule_count: int
    rules: tuple[Rule, ...]

    def ids(self) -> frozenset[str]:
        return frozenset(rule.id for rule in self.rules)


def register_path(version: str, root: Path | None = None) -> Path:
    base = root or Path(__file__).resolve().parents[4]
    return base / REGISTER_DIR / f"{version}.json"


def config_path(version: str, root: Path | None = None) -> Path:
    base = root or Path(__file__).resolve().parents[4]
    return base / REGISTER_DIR / f"{version}.toml"


def read_register(version: str, root: Path | None = None) -> Register:
    path = register_path(version, root)
    if not path.is_file():
        raise GitleaksConfigUnavailable(f"the pinned binary's register is missing: {path}")
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise GitleaksConfigUnavailable(f"{path}: not JSON ({exc})") from exc
    header = document.get("header") if isinstance(document, dict) else None
    rows = document.get("rules") if isinstance(document, dict) else None
    if not isinstance(header, dict) or not isinstance(rows, list):
        raise GitleaksConfigUnavailable(f"{path}: no header or no rules")
    if header.get("tool") != "gitleaks" or header.get("version") != version:
        raise GitleaksConfigUnavailable(f"{path}: header names {header.get('tool')} {header.get('version')}")
    for key in ("sha256", "config_sha256"):
        if not isinstance(header.get(key), str) or not SHA256_RE.match(header[key]):
            raise GitleaksConfigUnavailable(f"{path}: {key} is not a digest")
    for key in ("size_bytes", "config_size_bytes", "rule_count"):
        if not isinstance(header.get(key), int) or isinstance(header.get(key), bool) or header[key] < 1:
            raise GitleaksConfigUnavailable(f"{path}: {key} is not a positive count")
    if header["rule_count"] != len(rows):
        raise GitleaksConfigUnavailable(
            f"{path}: the header counts {header['rule_count']} rules and the rows are {len(rows)}")
    seen: set[str] = set()
    rules: list[Rule] = []
    for row in rows:
        rule_id = row.get("id") if isinstance(row, dict) else None
        if not isinstance(rule_id, str) or not RULE_ID_RE.match(rule_id):
            raise GitleaksConfigUnavailable(f"{path}: rule id {rule_id!r} is not an id")
        if rule_id in seen:
            raise GitleaksConfigUnavailable(f"{path}: {rule_id} is listed twice")
        seen.add(rule_id)
        rules.append(Rule(id=rule_id, description=row.get("description"), entropy=row.get("entropy")))
    return Register(version=version, binary_sha256=header["sha256"], binary_size=header["size_bytes"],
                    config_sha256=header["config_sha256"], config_size=header["config_size_bytes"],
                    rule_count=header["rule_count"], rules=tuple(rules))


def read_config(version: str, root: Path | None = None) -> str:
    """The config itself, checked against the digest and size the register cites before it is returned."""
    import hashlib

    register = read_register(version, root)
    path = config_path(version, root)
    if not path.is_file():
        raise GitleaksConfigUnavailable(f"the pinned binary's default config is missing: {path}")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != register.config_sha256:
        raise GitleaksConfigUnavailable(f"{path}: the config does not hash to the digest the register cites")
    if len(data) != register.config_size:
        raise GitleaksConfigUnavailable(f"{path}: the config is {len(data)} bytes, not the {register.config_size} cited")
    return data.decode("utf-8")


def rule_count_in(config: str) -> int:
    return config.count("[[rules]]")


def provenance(version: str, root: Path | None = None) -> dict[str, Any]:
    register = read_register(version, root)
    return {"tool": "gitleaks", "version": register.version, "binary_sha256": register.binary_sha256,
            "binary_size": register.binary_size, "config_sha256": register.config_sha256,
            "config_size": register.config_size, "rule_count": register.rule_count}
