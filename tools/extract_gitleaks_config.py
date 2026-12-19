#!/usr/bin/env python3
"""Write out the default config the pinned gitleaks binary carries, and the register that cites it (detection catalogue, step 1.4).

gitleaks 8.30.1 has no command that emits its embedded default config: its commands are ``completion``, ``dir``, ``git``,
``help``, ``stdin`` and ``version``. The config is embedded in the binary as one contiguous run of plain text, so this
reads it out of the binary and writes it byte for byte, then writes the register beside it: the binary's identity, the
config's digest and the rule ids the config carries.

The refusals are the point. A binary with no config, a binary with more than one copy (so the wrong one cannot be
picked), a config that does not parse, a rule with no id or a repeated id, and a rule count that disagrees with the
number of rules read are all errors rather than a short file written and shipped.

usage: extract_gitleaks_config.py --binary PATH --out PATH --register PATH
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import tomllib
from pathlib import Path
from typing import Any

HEADER = b'title = "gitleaks config"'
RULE = b"[[rules]]"
PRINTABLE = set(range(32, 127)) | {9, 10, 13}
RULE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
#: The fields the register's header carries, in order. The two digests and the size are what a reader checks the
#: coverage source against; the rule count is what the capability records cite.
FIELDS = {
    "id": "the rule id gitleaks reports, e.g. generic-api-key",
    "description": "the rule description as the config carries it",
    "entropy": "the entropy threshold the rule sets, null where the rule sets none",
}


class ExtractionError(RuntimeError):
    """The binary does not carry exactly one default config this generator can vouch for."""


def extract(binary: Path) -> bytes:
    data = binary.read_bytes()
    first = data.find(HEADER)
    if first < 0:
        raise ExtractionError(f"{binary}: no embedded gitleaks config found")
    if data.find(HEADER, first + 1) >= 0:
        raise ExtractionError(f"{binary}: more than one embedded config, refusing to guess which")
    start = first
    while start > 0 and data[start - 1] in PRINTABLE:
        start -= 1
    end = data.rfind(RULE)
    while end < len(data) and data[end] in PRINTABLE:
        end += 1
    config = data[start:end]
    # The config opens with the generated-file comment the release ships above the title, so the header is the anchor
    # that was found, not the first byte. A run that does not carry it near the start is a run that was not this config.
    if HEADER not in config[:2048]:
        raise ExtractionError(f"{binary}: the extracted text does not carry the config header near its start")
    return config


def read_rules(config: bytes) -> list[dict[str, Any]]:
    try:
        parsed = tomllib.loads(config.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ExtractionError(f"the extracted config does not parse: {exc}") from exc
    rules = parsed.get("rules")
    if not isinstance(rules, list) or not rules:
        raise ExtractionError("the extracted config carries no rules")
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for rule in rules:
        rule_id = rule.get("id") if isinstance(rule, dict) else None
        if not isinstance(rule_id, str) or not RULE_ID_RE.match(rule_id):
            raise ExtractionError(f"a rule has no usable id: {rule_id!r}")
        if rule_id in seen:
            raise ExtractionError(f"the rule id {rule_id} appears twice")
        seen.add(rule_id)
        out.append({"id": rule_id, "description": rule.get("description"),
                    "entropy": rule.get("entropy")})
    if config.count(RULE) != len(out):
        raise ExtractionError(f"{config.count(RULE)} rule blocks but {len(out)} rules parsed")
    return out


def register(binary: Path, config: bytes, rules: list[dict[str, Any]], version: str) -> dict[str, Any]:
    parsed = tomllib.loads(config.decode("utf-8"))
    return {
        "header": {
            "tool": "gitleaks",
            "version": version,
            "sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
            "size_bytes": binary.stat().st_size,
            "config_sha256": hashlib.sha256(config).hexdigest(),
            "config_size_bytes": len(config),
            "config_title": parsed.get("title"),
            "config_min_version": parsed.get("minVersion"),
            "rule_count": len(rules),
            "rules_with_entropy": sum(1 for r in rules if r["entropy"] is not None),
            "fields": FIELDS,
        },
        "rules": rules,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="extract the pinned gitleaks default config and its register")
    ap.add_argument("--binary", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path, help="where the config TOML is written")
    ap.add_argument("--register", required=True, type=Path, help="where the register JSON is written")
    ap.add_argument("--version", default="8.30.1")
    ap.add_argument("--expect-rules", type=int, default=222,
                    help="the rule count the pinned config carries; a different count is an error")
    ap.add_argument("--expect-config-sha256", default=None,
                    help="the config digest the coverage source cites; a different digest is an error")
    args = ap.parse_args(argv)
    try:
        if not args.binary.is_file():
            raise ExtractionError(f"{args.binary}: no such file")
        config = extract(args.binary)
        rules = read_rules(config)
        if len(rules) != args.expect_rules:
            raise ExtractionError(f"the config carries {len(rules)} rules, not the {args.expect_rules} pinned")
        digest = hashlib.sha256(config).hexdigest()
        if args.expect_config_sha256 and digest != args.expect_config_sha256:
            raise ExtractionError(f"the config digests to {digest}, not the {args.expect_config_sha256} pinned")
    except ExtractionError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(config)
    args.register.write_text(json.dumps(register(args.binary, config, rules, args.version), indent=1) + "\n",
                             encoding="utf-8")
    print(f"{len(config)} bytes written to {args.out}")
    print(f"sha256 {digest}")
    print(f"rules {len(rules)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
