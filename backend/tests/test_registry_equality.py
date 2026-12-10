"""The registry the engine layout produces is the registry the older layout produced, for every check the tree ships.

The move of the detection knowledge into catalog/ is only safe if it changes where a thing is written down and nothing
else. This test reads the registry from whatever layout the tree has and compares it against a baseline generated from
the layout before the move: the same check ids, the same rule ids, the same applicability, the same weakness records
and the same content in every rule file and every fixture.

It runs before the older layout is deleted and keeps running afterwards, which is the point: the same test proves the
half-way tree, the moved tree and the deleted-old-folders tree all carry one registry.
"""

from __future__ import annotations

import json
from pathlib import Path

from tests.registry_fingerprint import fingerprint

from tracex.deterministic.catalog import load_registry

BASELINE = Path(__file__).with_name("fixtures") / "registry-baseline.json"


def _baseline() -> dict:  # type: ignore[type-arg]
    return json.loads(BASELINE.read_text(encoding="utf-8"))


def test_the_shipped_registry_matches_the_baseline() -> None:
    assert fingerprint() == _baseline()


def test_the_baseline_covers_every_check_and_rule() -> None:
    base = _baseline()
    reg = load_registry()
    assert set(base["checks"]) == set(reg.capabilities)
    assert set(base["rules"]) == set(reg.rules)
    # No count here. A number of checks is a set that changes whenever the catalogue does, so it fails on the addition
    # it was meant to notice and then has to be edited by whoever adds a check; the set equality above already catches
    # an addition, and a removal, on its own.


def test_every_check_names_a_rule_file_of_its_own() -> None:
    base = _baseline()
    reg = load_registry()
    for cid, check in base["checks"].items():
        assert check["rule_id"] in base["rules"], f"{cid} names a rule the registry does not define"
        if base["rules"][check["rule_id"]]["builtin"]:
            # The tool definition is this rule's declaration: there is no rule file of its own to carry. Which tools
            # work that way is read from the tool records rather than listed here, so a tool that starts carrying its
            # rules in its own record never has to edit this test to say so.
            assert check["rule_id"] in reg.tools[check["tool_id"]].get("builtin_rules", {}), (
                f"{cid} carries a built-in rule its tool record does not declare")
            assert not check["rule_files"], cid
        else:
            assert check["rule_files"], f"{cid} carries no rule file"
        for kind in ("positive", "clean"):
            assert check["fixtures"].get(kind), f"{cid} carries no {kind} fixture"


def test_every_tool_bind_points_at_something_that_exists() -> None:
    # The advisory data moved; a bind left pointing at the old path would leave the sandbox with no database and no
    # error, which is the failure this asserts against.
    from tracex.core.limits import repo_root

    for tool in load_registry().tools.values():
        for host, _inside in tool.get("extra_ro_binds", []):
            assert (repo_root() / host).exists(), f"{tool['id']} binds a path that is not there: {host}"
