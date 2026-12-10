"""The licence register as a gate (rebuild plan section 4).

``catalog/tools/licence-register.json`` holds one row per tool and per rule base. The build fails when a tool appears
in ``catalog/tools`` without a row, when a row's licence is ``unknown``, or when a row says ``permitted`` without a
licence source. A capability cannot reach ``implemented`` while the licence behind its rule is uncleared.

The three failures are computed by :func:`violations` rather than asserted inline, so the same function the register is
held to can be run against a mutated copy: each failure below is shown firing on the register with one thing broken,
not assumed from reading the code.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from tracex.core.limits import repo_root
from tracex.deterministic.catalog import load_registry

ROOT = repo_root()
REGISTER = ROOT / "catalog/tools/licence-register.json"
TOOLS = ROOT / "catalog/tools"

#: Every field a row carries. A row missing one is a row a reviewer cannot argue with.
FIELDS = ("tool_id", "version", "licence", "licence_source", "use", "obligation", "decision", "reason", "confirmed_on")

#: The states that claim a rule is proved, and therefore need the licence behind it cleared.
PROVEN_STATES = frozenset({"implemented", "integrated", "functionally_verified", "supported"})

UNKNOWN_LICENCES = ("", "unknown", "noassertion", "none")


def rows() -> list[dict[str, str]]:
    return json.loads(REGISTER.read_text())


def _definitions() -> list[dict[str, str]]:
    """Every tool definition in catalog/tools. The register lives there too and is a list, so it is skipped by shape."""
    docs = [json.loads(path.read_text()) for path in TOOLS.glob("*.json")]
    return [doc for doc in docs if isinstance(doc, dict)]


def violations(register: list[dict[str, str]]) -> dict[str, list[str]]:
    """The three failures the plan names, as lists of tool ids, computed from a register passed in."""
    registered = {row["tool_id"] for row in register}
    defined = {doc["id"] for doc in _definitions()}
    return {
        "no_row": sorted(defined - registered),
        "unknown_licence": sorted(row["tool_id"] for row in register
                                  if row["licence"].strip().lower() in UNKNOWN_LICENCES),
        "no_source": sorted(row["tool_id"] for row in register
                            if row["decision"] == "permitted" and not row["licence_source"].strip()),
        "incomplete": sorted(row["tool_id"] for row in register
                             if [field for field in FIELDS if not str(row.get(field, "")).strip()]
                             or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", row.get("confirmed_on", ""))),
        "undecided": sorted(row["tool_id"] for row in register if row["decision"] not in ("permitted", "blocked")),
    }


def test_the_register_has_no_violations() -> None:
    found = {name: bad for name, bad in violations(rows()).items() if bad}
    assert found == {}, found


def test_a_tool_definition_without_a_row_is_caught() -> None:
    """The first failure, shown on the register with the ast-grep row removed."""
    without = [row for row in rows() if row["tool_id"] != "ast-grep"]
    # ast-grep has no tool definition yet, so removing its row must be caught by the adapter rule instead; the row
    # removed here is one the definitions do carry.
    without = [row for row in rows() if row["tool_id"] != "gitleaks"]
    assert violations(without)["no_row"] == ["gitleaks"]


def test_an_unknown_licence_is_caught_even_when_a_reason_is_given() -> None:
    """The second failure: ``unknown`` is not a licence, whatever the row says about it."""
    mutated = [dict(row) for row in rows()]
    mutated[0]["licence"] = "unknown"
    assert violations(mutated)["unknown_licence"] == [mutated[0]["tool_id"]]


def test_a_permitted_row_without_a_source_is_caught() -> None:
    """The third failure: permitted without a place the identifier was read is an assumption, not a decision."""
    mutated = [dict(row) for row in rows()]
    mutated[0]["licence_source"] = ""
    assert violations(mutated)["no_source"] == [mutated[0]["tool_id"]]


def test_a_row_missing_a_field_or_a_date_is_caught() -> None:
    mutated = [dict(row) for row in rows()]
    mutated[0]["reason"] = ""
    assert violations(mutated)["incomplete"] == [mutated[0]["tool_id"]]
    mutated = [dict(row) for row in rows()]
    mutated[0]["confirmed_on"] = "December 2026"
    assert violations(mutated)["incomplete"] == [mutated[0]["tool_id"]]


def test_a_proved_capability_needs_a_cleared_licence_behind_its_rule() -> None:
    """The check the plan says stops the catalogue becoming unusable: no rung above planned on an uncleared rule base."""
    register = {row["tool_id"]: row for row in rows()}
    registry = load_registry()
    assert registry.errors == [], registry.errors[:3]
    for capability in registry.capabilities.values():
        if capability["support_state"] not in PROVEN_STATES:
            continue
        tool = register.get(capability["tool_id"])
        assert tool is not None, f"{capability['id']} runs {capability['tool_id']}, which has no licence row"
        assert tool["decision"] == "permitted", f"{capability['id']} runs {capability['tool_id']}, which is {tool['decision']}"


def test_the_register_and_the_policy_file_do_not_disagree_about_a_tool() -> None:
    """``configs/licence-policy.json`` predates this register. Two files disagreeing about a licence is how a gate lies."""
    policy = json.loads((ROOT / "configs/licence-policy.json").read_text())["tools"]
    register = {row["tool_id"]: row for row in rows()}
    for tool_id, entry in policy.items():
        if tool_id not in register:
            continue
        stated = str(entry.get("licence", "")).lower()
        ours = register[tool_id]["licence"].lower()
        if "tracex-authored" in stated:
            # The policy describes our own code in words; the register names it the way SPDX does for a private licence.
            assert ours.startswith("licenseref-"), f"{tool_id}: the register calls our own licence {ours!r}"
            continue
        marker = re.split(r"[ (]", stated)[0]
        assert marker and (marker in ours or ours in stated), (
            f"{tool_id}: policy says {entry.get('licence')!r}, the register says {register[tool_id]['licence']!r}")


def test_every_shipped_adapter_names_a_permitted_row() -> None:
    """An adapter without a cleared tool is a converter for something nobody may run."""
    from tracex.deterministic.adapters import ADAPTERS

    register = {row["tool_id"]: row for row in rows()}
    for tool_id in ADAPTERS:
        assert tool_id in register, f"an adapter ships for {tool_id} with no licence row"
        assert register[tool_id]["decision"] == "permitted", tool_id


def test_every_permitted_row_gives_a_reason_a_reviewer_can_argue_with() -> None:
    for row in rows():
        assert len(row["reason"]) >= 40, f"{row['tool_id']} gives no reason"
        assert row["obligation"].strip(), row["tool_id"]


def test_the_register_lives_beside_the_definitions_without_being_one() -> None:
    """The register is a list, not a tool definition, and the registry loader must still load every tool around it."""
    assert isinstance(json.loads(REGISTER.read_text()), list)
    registry = load_registry()
    assert set(registry.tools) == {doc["id"] for doc in _definitions()}
    assert Path(REGISTER).parent == TOOLS
