"""A tool observation is attributed to the sibling capability whose plan carries its file.

The advisory checks are one rule per ecosystem and one capability per lockfile that ecosystem writes, so
``osv.pypi.advisory-match`` is both the requirements.txt capability and the poetry.lock one. Attribution used to take
the first capability the registry listed for the rule id, and the eligibility filter then dropped the observation when
that sibling had no eligible file on the tree: a requirements.txt tree reported CAP-WK-002-pypi-lockfile executed and
published nothing, while the same tree's advisories sat in the tool output. These cases pin the attribution and the
filter that follows it, and one of them reads the shipped catalogue rather than a fixture, because the shape that
caused the loss is a property of the catalogue.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from tracex.deterministic.catalog import load_registry
from tracex.engine.checkpoints import capability_for, publishable_observations


def _reg(*caps: dict[str, Any]) -> Any:
    return SimpleNamespace(capabilities={c["id"]: c for c in caps})


def _plan(**eligible: tuple[str, ...]) -> Any:
    return SimpleNamespace(capabilities={cid: SimpleNamespace(eligible=list(paths)) for cid, paths in eligible.items()})


def _cap(cid: str, rule_id: str, weakness: str = "WK-002", tool: str = "osv-scanner") -> dict[str, Any]:
    return {"id": cid, "rule_id": rule_id, "tool_id": tool, "weakness_id": weakness}


def _row(rule_id: str, path: str, tool: str = "osv-scanner") -> Any:
    return SimpleNamespace(rule_id=rule_id, tool_id=tool, locator={"path": path, "package": "django", "version": "1.11.0"},
                           payload={}, tool_run_id="run", kind="dependency_advisory", identity="PyPI:django@1.11.0|X",
                           id="obs")


def test_a_shared_rule_id_is_attributed_to_the_sibling_whose_plan_has_the_file() -> None:
    requirements = _cap("CAP-requirements", "osv.pypi.advisory-match")
    poetry = _cap("CAP-poetry", "osv.pypi.advisory-match")
    reg = _reg(poetry, requirements)  # the poetry capability is listed first, which is what used to decide
    plan = _plan(**{"CAP-poetry": (), "CAP-requirements": ("requirements.txt",)})

    assert capability_for(reg, plan, "osv.pypi.advisory-match", "osv-scanner", "requirements.txt")["id"] == "CAP-requirements"
    both = _plan(**{"CAP-poetry": ("poetry.lock",), "CAP-requirements": ("requirements.txt",)})
    assert capability_for(reg, both, "osv.pypi.advisory-match", "osv-scanner", "poetry.lock")["id"] == "CAP-poetry"
    assert capability_for(reg, both, "osv.pypi.advisory-match", "osv-scanner", "requirements.txt")["id"] == "CAP-requirements"


def test_the_observation_survives_the_filter_it_used_to_be_dropped_by() -> None:
    requirements = _cap("CAP-requirements", "osv.pypi.advisory-match")
    poetry = _cap("CAP-poetry", "osv.pypi.advisory-match")
    reg = _reg(poetry, requirements)
    plan = _plan(**{"CAP-poetry": (), "CAP-requirements": ("requirements.txt",)})

    kept = publishable_observations(reg, plan, {"requirements.txt": object()}, [_row("osv.pypi.advisory-match",
                                                                                     "requirements.txt")])

    assert [k["capability"]["id"] for k in kept] == ["CAP-requirements"]
    assert kept[0]["kind"] == "dependency_advisory"


def test_a_file_no_sibling_covers_is_still_not_published() -> None:
    requirements = _cap("CAP-requirements", "osv.pypi.advisory-match")
    poetry = _cap("CAP-poetry", "osv.pypi.advisory-match")
    reg = _reg(poetry, requirements)
    plan = _plan(**{"CAP-poetry": (), "CAP-requirements": ("requirements.txt",)})

    assert publishable_observations(reg, plan, {"other.txt": object()}, [_row("osv.pypi.advisory-match", "other.txt")]) == []


def test_a_capability_the_plan_does_not_carry_still_publishes() -> None:
    only = _cap("CAP-only", "internal.rule")
    reg = _reg(only)
    plan = _plan()  # the capability was not planned at all, so nothing constrains which files it may report on

    assert capability_for(reg, plan, "internal.rule", "osv-scanner", "any.py")["id"] == "CAP-only"


def test_every_shared_rule_id_in_the_catalogue_resolves_to_the_eligible_sibling() -> None:
    """The catalogue's own shape: each pair of siblings must attribute by file, whatever order the registry lists them."""
    reg = load_registry()
    by_rule: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for cap in reg.capabilities.values():
        by_rule.setdefault((cap["tool_id"], cap["rule_id"]), []).append(cap)
    shared = {key: caps for key, caps in by_rule.items() if len(caps) > 1}
    assert shared, "no capability pair shares a rule id any more: this case would stop covering the bug it was written for"

    for (tool_id, rule_id), caps in shared.items():
        for cap in caps:
            eligible = sorted(cap.get("applicability", {}).get("requires_any_file_named") or ["file"])
            plan = _plan(**{c["id"]: (tuple(eligible) if c["id"] == cap["id"] else ()) for c in caps})
            got = capability_for(reg, plan, rule_id, tool_id, eligible[0])
            assert got is not None and got["id"] == cap["id"], f"{rule_id} on {eligible[0]} went to {got and got['id']}"

def test_a_result_refused_for_a_check_we_ship_is_counted_with_its_reason() -> None:
    """The filter refuses in two ways for a rule the catalogue carries, and neither is a silence.

    A path outside the snapshot and a file no capability for that rule was planned to read are both results the engine
    produced for a check we ship, so the report has to say how many were not published and why. The third way, a rule no
    capability ships, is not counted here: ``static._unclaimed`` records it per check id with its severity and count.
    """
    requirements = _cap("CAP-requirements", "osv.pypi.advisory-match")
    reg = _reg(requirements)
    plan = _plan(**{"CAP-requirements": ("requirements.txt",)})
    rows = [_row("osv.pypi.advisory-match", "requirements.txt"),
            _row("osv.pypi.advisory-match", "poetry.lock"),
            _row("osv.pypi.advisory-match", "outside/requirements.txt"),
            _row("osv.unknown.rule", "requirements.txt")]
    refused: dict[str, dict[str, Any]] = {}

    kept = publishable_observations(reg, plan, {"requirements.txt": object(), "poetry.lock": object()}, rows, refused)

    assert [k["capability"]["id"] for k in kept] == ["CAP-requirements"]
    assert refused == {"osv-scanner": {"no_eligible_file": {"count": 1, "example_path": "poetry.lock"},
                                       "path_outside_snapshot": {"count": 1,
                                                                 "example_path": "outside/requirements.txt"}}}
