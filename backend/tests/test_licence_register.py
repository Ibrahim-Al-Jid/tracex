"""The licence register as a gate (rebuild plan section 4).

``catalog/licence-register.json`` holds one row per tool and per rule base, and each row names the rule ids it supplies.
The build fails when a tool appears in ``catalog/tools`` without a row, when a row's licence is ``unknown``, when a row
says ``permitted`` without a licence source, when a rule id in the tree is supplied by no row, when one is supplied by
two, and when a capability sits above ``planned`` on a rule base that is not cleared.

The register sits at the catalog root rather than inside ``catalog/tools``: the tool-definition directory holds tool
definitions, and the sandbox suite reads every file in it as one.

The failures are computed by functions that take a register, rather than asserted inline, so each one can be run
against a mutated copy: every failure below is shown firing on the register with one thing broken, not assumed from
reading the code.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from tracex.core.limits import repo_root
from tracex.deterministic.catalog import load_registry

ROOT = repo_root()
REGISTER = ROOT / "catalog/licence-register.json"
TOOLS = ROOT / "catalog/tools"

#: Every field a row carries. A row missing one is a row a reviewer cannot argue with.
FIELDS = ("tool_id", "version", "licence", "licence_source", "use", "obligation", "decision", "reason",
          "confirmed_on", "provides")

#: The states that claim a rule is proved, and therefore need the licence behind it cleared.
PROVEN_STATES = frozenset({"implemented", "integrated", "functionally_verified", "supported"})

UNKNOWN_LICENCES = ("", "unknown", "noassertion", "none")


def rows() -> list[dict]:
    return json.loads(REGISTER.read_text())


def _definitions() -> list[dict]:
    """Every tool definition in catalog/tools, which holds definitions and nothing else."""
    return [json.loads(path.read_text()) for path in TOOLS.glob("*.json")]


def _supplied(register: list[dict]) -> dict[str, list[str]]:
    """rule id -> the rows that claim to supply it. The row that matters is the corpus, not the engine."""
    out: dict[str, list[str]] = {}
    for row in register:
        for rule_id in row.get("provides") or []:
            out.setdefault(rule_id, []).append(row["tool_id"])
    return out


def violations(register: list[dict]) -> dict[str, list[str]]:
    """The three failures the plan names, plus the field check, computed from a register passed in."""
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


def provenance_violations(register: list[dict]) -> dict[str, list[str]]:
    """Every rule id the catalogue knows, and the rows that answer for it: none is a gap, two is an ambiguity."""
    supplied = _supplied(register)
    known = sorted(load_registry().rules)
    return {
        "no_row": [rule_id for rule_id in known if rule_id not in supplied],
        "ambiguous": sorted(rule_id for rule_id, owners in supplied.items() if len(owners) > 1),
        "orphan": sorted(rule_id for rule_id in supplied if rule_id not in known),
    }


def corpus_violations(register: list[dict]) -> list[str]:
    """Capabilities above ``planned`` whose rule base is not cleared. The row that matters is the corpus."""
    supplied = _supplied(register)
    by_tool = {row["tool_id"]: row for row in register}
    bad: list[str] = []
    for capability in load_registry().capabilities.values():
        if capability["support_state"] not in PROVEN_STATES:
            continue
        owners = supplied.get(capability["rule_id"]) or []
        if len(owners) != 1:
            bad.append(f"{capability['id']}: rule {capability['rule_id']} is supplied by {len(owners)} rows")
        elif by_tool[owners[0]]["decision"] != "permitted":
            bad.append(f"{capability['id']}: its rule base {owners[0]} is {by_tool[owners[0]]['decision']}")
    return bad


def test_the_register_has_no_violations() -> None:
    found = {name: bad for name, bad in violations(rows()).items() if bad}
    assert found == {}, found


def test_a_tool_definition_without_a_row_is_caught() -> None:
    """The first failure, shown on the register with the gitleaks row removed."""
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


def test_a_row_that_does_not_say_what_it_supplies_is_caught() -> None:
    """Provenance is a field, so a row without it is a row whose rules nobody answered for."""
    mutated = [dict(row) for row in rows()]
    mutated[0].pop("provides")
    assert violations(mutated)["incomplete"] == [mutated[0]["tool_id"]]


def test_every_rule_id_in_the_tree_is_supplied_by_exactly_one_row() -> None:
    registry = load_registry()
    assert registry.errors == [], registry.errors[:3]
    assert provenance_violations(rows()) == {"no_row": [], "ambiguous": [], "orphan": []}


def test_a_rule_id_with_no_row_is_caught() -> None:
    mutated = [dict(row) for row in rows()]
    for row in mutated:
        row["provides"] = [rule_id for rule_id in row["provides"] if rule_id != "ic.pypi.install-hook"]
    assert provenance_violations(mutated)["no_row"] == ["ic.pypi.install-hook"]


def test_a_rule_id_claimed_by_two_rows_is_caught_as_ambiguous() -> None:
    """Two corpora claiming one rule is a licence question nobody can answer from the register."""
    mutated = [dict(row) for row in rows()]
    for row in mutated:
        if row["tool_id"] == "tracex-semgrep-rules":
            row["provides"] = [*row["provides"], "ic.pypi.install-hook"]
    assert provenance_violations(mutated)["ambiguous"] == ["ic.pypi.install-hook"]


def test_a_corpus_naming_a_rule_the_catalogue_does_not_have_is_caught() -> None:
    """A row claiming a rule that is not in the tree is a decision about something that is not here."""
    mutated = [dict(row) for row in rows()]
    for row in mutated:
        if row["tool_id"] == "patched-codes-semgrep-rules":
            row["provides"] = ["patched-codes.some-rule-that-was-never-imported"]
    assert provenance_violations(mutated)["orphan"] == ["patched-codes.some-rule-that-was-never-imported"]


def test_the_corpus_gate_is_clean() -> None:
    assert corpus_violations(rows()) == []


def test_a_blocked_corpus_stops_the_capability_that_runs_its_rule() -> None:
    """The check the plan says stops the catalogue becoming unusable: the gate follows the rule to its corpus."""
    mutated = [dict(row) for row in rows()]
    for row in mutated:
        if row["tool_id"] == "tracex-semgrep-rules":
            row["decision"] = "blocked"
    found = corpus_violations(mutated)
    assert found, "blocking the corpus that supplies every tracex rule left every capability proved"
    assert all("tracex-semgrep-rules" in line for line in found), found
    assert any("CAP-WK-001" in line for line in found), found


def test_the_engine_row_does_not_answer_for_a_rule_it_does_not_supply() -> None:
    """Semgrep the engine supplies no rules of its own, so blocking it must not clear or condemn the catalogue's."""
    mutated = [dict(row) for row in rows()]
    for row in mutated:
        if row["tool_id"] == "semgrep":
            row["decision"] = "blocked"
    assert corpus_violations(mutated) == []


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


def test_the_register_is_a_list_at_the_catalog_root() -> None:
    """The tool-definition directory holds definitions; the sandbox suite reads every file in it as one."""
    assert isinstance(json.loads(REGISTER.read_text()), list)
    assert Path(REGISTER).parent == ROOT / "catalog"
    assert not (TOOLS / "licence-register.json").exists()
    registry = load_registry()
    assert set(registry.tools) == {doc["id"] for doc in _definitions()}
