"""The validation families: which family a weakness uses, and where that answer lives.

The record declares the family; the predicates are code (``deterministic/adjudicate/validation.py``); and
``catalog/families.json`` carries the family definitions plus a mirror of the mapping generated from the records by
``scripts/generate_families.py``. These tests keep the three in step: the record is the source, the mirror must equal it,
a family with no predicates is refused, and a weakness with no family is refused rather than quietly unjudgeable. The
other half is the "done means" line: every weakness record declares a family, and the family it declares is the one the
policy applies to its candidates.
"""
from __future__ import annotations

import json
import subprocess
import sys
import uuid
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from tracex.core.limits import repo_root
from tracex.deterministic.adjudicate import validation
from tracex.deterministic.catalog import load_registry
from tracex.modules.findings.service import record_candidate

#: The family each shipped weakness is judged by, record by record. A swap of two records' families keeps the counts
#: below identical and changes what validates for both, so the mapping is pinned here and not only the totals.
SHIPPED_MAPPING: dict[str, str] = {
    "WK-001": "rule", "WK-002": "advisory", "WK-003": "rule", "WK-014": "rule", "WK-015": "rule",
    "WK-016": "rule", "WK-017": "rule", "WK-018": "rule", "WK-019": "rule", "WK-020": "package_setting",
    "WK-021": "package_setting", "WK-022": "package_setting", "WK-023": "package_setting",
    "WK-025": "redacted_secret", "WK-026": "iac_setting", "WK-027": "iac_setting", "WK-028": "iac_setting",
    "WK-029": "iac_setting", "WK-030": "iac_setting", "WK-031": "iac_setting", "WK-033": "iac_setting",
    "WK-034": "iac_setting", "WK-035": "redacted_secret", "WK-036": "redacted_secret",
    "WK-037": "redacted_secret", "WK-038": "redacted_secret", "WK-039": "iac_setting",
    "WK-041": "route_observation", "WK-042": "route_observation", "WK-043": "route_observation",
    "WK-044": "route_observation", "WK-045": "route_observation", "WK-046": "route_observation",
    "WK-047": "route_observation", "WK-048": "route_observation", "WK-049": "route_observation",
    "WK-050": "route_observation", "WK-051": "route_observation", "WK-052": "route_observation",
    "WK-053": "route_observation", "WK-054": "rule", "WK-055": "rule", "WK-056": "rule", "WK-057": "rule",
    "WK-058": "rule", "WK-059": "rule", "WK-060": "rule", "WK-061": "rule", "WK-085": "rule",
    "WK-086": "rule",
}

#: The families the shipped records use, and how many each. A family that moved shows up here as a different count, so
#: the answer to "what does this weakness get judged by" cannot change without a test saying so.
SHIPPED_FAMILY_COUNTS = {"rule": 18, "route_observation": 13, "iac_setting": 9, "redacted_secret": 5,
                         "package_setting": 4, "advisory": 1}


def _records() -> dict[str, dict]:
    """Every weakness record the engine loads, read the way the engine reads it.

    The records moved into the engine folder with the rest of the detection knowledge, so this asks the registry for
    them instead of naming a directory: the test then follows the product, and a later move cannot leave it reading an
    empty folder and passing.
    """
    return dict(load_registry().weaknesses)


def _write(root: Path, doc: dict | str) -> Path:
    path = root / validation.FAMILIES_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(doc if isinstance(doc, str) else json.dumps(doc))
    return path


def _record(root: Path, weakness_id: str, family: str | None, category: str = "injection") -> Path:
    """A weakness record in the tree, so the loader has the thing it reads the family from."""
    directory = root / validation.WEAKNESSES_DIR
    directory.mkdir(parents=True, exist_ok=True)
    record: dict[str, object] = {"id": weakness_id, "category": category}
    if family is not None:
        record["family"] = family
    path = directory / f"{weakness_id}.json"
    path.write_text(json.dumps(record))
    return path


def _tree(root: Path, families: dict[str, str], mirror: dict[str, str], records: list[tuple[str, str | None]]) -> None:
    _write(root, {"families": families, "weaknesses": mirror})
    for weakness_id, family in records:
        _record(root, weakness_id, family)


def test_the_shipped_file_parses_and_reports_no_errors() -> None:
    assert validation.FAMILIES.mapping


def test_the_shipped_mapping_is_the_one_the_records_declare() -> None:
    records = _records()
    assert {wid: record["family"] for wid, record in records.items()} == validation.FAMILIES.mapping


def test_every_weakness_is_judged_by_the_family_this_repository_means_it_to(tmp_path: Path) -> None:
    """Pinned weakness by weakness: a swap of two records' families passes the counts and changes what validates."""
    assert validation.FAMILIES.mapping == SHIPPED_MAPPING


def test_the_shipped_records_use_the_families_adjudication_has() -> None:
    counts = Counter(validation.FAMILIES.mapping.values())
    assert dict(counts) == SHIPPED_FAMILY_COUNTS, dict(counts)
    assert set(counts) <= set(validation.FAMILY_PREDICATES_BY_FAMILY)


def test_every_weakness_record_has_a_family() -> None:
    records = _records()
    assert records
    missing = sorted(wid for wid, record in records.items() if not record.get("family"))
    assert not missing, "every weakness record declares the family it is judged by: " + repr(missing)


def test_the_generated_file_is_what_regenerating_it_would_write() -> None:
    """The mirror is an artefact: if the records and the committed file disagree, this fails rather than a review."""
    done = subprocess.run([sys.executable, str(repo_root() / "scripts" / "generate_families.py"), "--check"],
                          capture_output=True, text=True, check=False,
                          env={"PATH": "/usr/bin:/bin:/usr/local/bin", "HOME": str(repo_root())})
    assert done.returncode == 0, done.stdout + done.stderr


def test_a_tree_without_the_file_refuses_to_start(tmp_path: Path) -> None:
    # Both images copy catalog/, so a missing file is a broken tree, not a mode: no table is substituted for it.
    _record(tmp_path, "WK-001", "rule")
    with pytest.raises(validation.FamiliesUnavailable, match="missing"):
        validation.load_families(tmp_path)


def test_a_file_that_is_not_json_refuses_to_start(tmp_path: Path) -> None:
    _write(tmp_path, "{not json")
    _record(tmp_path, "WK-001", "rule")
    with pytest.raises(validation.FamiliesUnavailable, match=validation.FAMILIES_FILE.name):
        validation.load_families(tmp_path)


def test_a_family_with_no_predicates_in_code_refuses_to_start(tmp_path: Path) -> None:
    _tree(tmp_path, {"rule": "r", "vibes": "v"}, {"WK-001": "rule"}, [("WK-001", "rule")])
    with pytest.raises(validation.FamiliesUnavailable, match="vibes"):
        validation.load_families(tmp_path)


def test_a_record_naming_a_family_the_file_does_not_declare_refuses_to_start(tmp_path: Path) -> None:
    _tree(tmp_path, {"rule": "r"}, {"WK-001": "advisory"}, [("WK-001", "advisory")])
    with pytest.raises(validation.FamiliesUnavailable, match="WK-001"):
        validation.load_families(tmp_path)


def test_a_record_with_no_family_refuses_to_start(tmp_path: Path) -> None:
    _tree(tmp_path, {"rule": "r"}, {"WK-001": "rule"}, [("WK-001", None)])
    with pytest.raises(validation.FamiliesUnavailable, match="family None, which has no predicates in code"):
        validation.load_families(tmp_path)


def test_a_file_with_no_weaknesses_block_refuses_to_start(tmp_path: Path) -> None:
    _write(tmp_path, {"families": {"rule": "r"}})
    _record(tmp_path, "WK-001", "rule")
    with pytest.raises(validation.FamiliesUnavailable, match="no weaknesses block"):
        validation.load_families(tmp_path)


def test_a_file_with_no_families_block_refuses_to_start(tmp_path: Path) -> None:
    _write(tmp_path, {"weaknesses": {"WK-001": "rule"}})
    _record(tmp_path, "WK-001", "rule")
    with pytest.raises(validation.FamiliesUnavailable, match="no families block"):
        validation.load_families(tmp_path)


def test_the_declared_families_are_readable_without_the_records(tmp_path: Path) -> None:
    """The generator needs the definitions alone, before it walks the records it is about to write a mirror of."""
    _write(tmp_path, {"families": {"rule": "r", "advisory": "a"}, "weaknesses": {"WK-001": "rule"}})
    assert validation.declared_families(tmp_path) == {"rule": "r", "advisory": "a"}
    with pytest.raises(validation.FamiliesUnavailable, match="missing"):
        validation.declared_families(tmp_path / "nowhere")


def test_a_tree_without_the_records_folder_refuses_to_start(tmp_path: Path) -> None:
    _write(tmp_path, {"families": {"rule": "r"}, "weaknesses": {"WK-001": "rule"}})
    with pytest.raises(validation.FamiliesUnavailable, match="is missing from"):
        validation.load_families(tmp_path)


def test_a_record_file_that_will_not_parse_refuses_to_start(tmp_path: Path) -> None:
    _tree(tmp_path, {"rule": "r"}, {"WK-001": "rule"}, [("WK-001", "rule")])
    (tmp_path / validation.WEAKNESSES_DIR / "WK-001.json").write_text("{not json")
    with pytest.raises(validation.FamiliesUnavailable, match=r"WK-001\.json"):
        validation.load_families(tmp_path)


def test_a_record_with_no_id_refuses_to_start(tmp_path: Path) -> None:
    _tree(tmp_path, {"rule": "r"}, {"WK-001": "rule"}, [("WK-001", "rule")])
    (tmp_path / validation.WEAKNESSES_DIR / "unnamed.json").write_text(json.dumps({"category": "injection",
                                                                                   "family": "rule"}))
    with pytest.raises(validation.FamiliesUnavailable, match="no id"):
        validation.load_families(tmp_path)


def test_a_tree_where_no_record_declares_a_family_refuses_to_start(tmp_path: Path) -> None:
    _tree(tmp_path, {"rule": "r"}, {"WK-001": "rule"}, [])
    (tmp_path / validation.WEAKNESSES_DIR).mkdir(parents=True, exist_ok=True)
    with pytest.raises(validation.FamiliesUnavailable, match="no weakness record declares a family"):
        validation.load_families(tmp_path)


def test_a_mirror_that_disagrees_with_the_records_refuses_to_start(tmp_path: Path) -> None:
    """The file is generated, so a hand-edit of it is caught here and not only by the build check."""
    _tree(tmp_path, {"rule": "r", "advisory": "a"}, {"WK-001": "advisory"}, [("WK-001", "rule")])
    with pytest.raises(validation.FamiliesUnavailable, match="out of date"):
        validation.load_families(tmp_path)


def test_one_bad_record_refuses_the_whole_file_rather_than_applying_half_of_it(tmp_path: Path) -> None:
    _tree(tmp_path, {"rule": "r"}, {"WK-001": "rule", "WK-002": "nonsense"},
          [("WK-001", "rule"), ("WK-002", "nonsense")])
    with pytest.raises(validation.FamiliesUnavailable) as raised:
        validation.load_families(tmp_path)
    assert "WK-002" in str(raised.value)


@pytest.mark.parametrize("family", ["rule", "advisory", "none"])
def test_every_declared_family_has_a_predicate_entry(family: str) -> None:
    assert family in validation.FAMILY_PREDICATES_BY_FAMILY

# --- one weakness at a time, from here down

@dataclass(frozen=True)
class Case:
    """One weakness, the capability behind it, and the observation a reviewed check would produce for it."""

    weakness_id: str
    family: str
    capability: str
    rule_id: str | None = None
    advisory: dict[str, str] | None = None

    def subject(self, support_state: str) -> validation.Subject:
        capability = {"id": self.capability, "support_state": support_state}
        if self.advisory is not None:
            observation = {"kind": "dependency_advisory", "capability": capability,
                           "locator": {"path": "requirements.txt", "start_line": 1, "end_line": 1, **self.advisory}}
        else:
            observation = {"kind": "rule_match", "capability": capability, "rule_id": self.rule_id,
                           "locator": {"path": "app.js", "start_line": 3, "end_line": 3}}
        return validation.Subject(
            weakness_id=self.weakness_id,
            observations=(observation,),
            line_counts={"app.js": 10, "requirements.txt": 10},
            eligible_paths=frozenset({"app.js", "requirements.txt"}),
            rule_refs=frozenset({self.rule_id} if self.rule_id else ()),
        )

    def check(self) -> None:
        """The family the data names is the family the policy applies, and the ceiling still holds.

        With the capability ``implemented`` the candidate stops at E2 and needs review; with it ``supported`` the same
        candidate reaches E3. That is the whole job of a family: it decides the last step, and it can only take it when
        the capability behind the observation is supported.
        """
        assert validation.FAMILIES.mapping[self.weakness_id] == self.family, validation.FAMILIES.mapping[self.weakness_id]
        held = validation.evaluate(self.subject("implemented"))
        assert (held.state, held.level) == ("needs_review", "E2"), (held.state, held.level, held.rationale)
        promoted = validation.evaluate(self.subject("supported"))
        assert (promoted.state, promoted.level) == ("validated", "E3"), (promoted.state, promoted.level, promoted.rationale)

# --- WK-001: a session cookie setting that turns Secure off

WK_001 = Case("WK-001", "rule", "CAP-WK-001-express-session", rule_id="tracex.wk-001.session-cookie-secure-false")


def test_wk_001_uses_its_family_and_still_needs_a_supported_capability() -> None:
    WK_001.check()

# --- WK-002: a resolved version that matches a pinned advisory

WK_002 = Case(
    "WK-002",
    "advisory",
    "CAP-WK-002-npm-lockfile",
    advisory={"package": "left-pad", "version": "1.0.0", "ecosystem": "npm", "advisory_id": "GHSA-0000-0000-0000"},
)


def test_wk_002_uses_its_family_and_still_needs_a_supported_capability() -> None:
    WK_002.check()

# --- WK-003: an install-time lifecycle script or an unpinned range in package.json

WK_003 = Case(
    "WK-003",
    "rule",
    "CAP-WK-003-npm-lifecycle-script",
    rule_id="ic.npm.lifecycle-script",
)


def test_wk_003_uses_its_family_and_still_needs_a_supported_capability() -> None:
    WK_003.check()

# --- WK-014: a session cookie setting that turns HttpOnly off

WK_014 = Case(
    "WK-014",
    "rule",
    "CAP-WK-014-express-session-httponly",
    rule_id="tracex.wk-014.session-cookie-httponly-false",
)


def test_wk_014_uses_its_family_and_still_needs_a_supported_capability() -> None:
    WK_014.check()

# --- WK-015: a development error handler or debug mode enabled

WK_015 = Case(
    "WK-015",
    "rule",
    "CAP-WK-015-errorhandler-unconditional",
    rule_id="tracex.wk-015.errorhandler-unconditional",
)


def test_wk_015_uses_its_family_and_still_needs_a_supported_capability() -> None:
    WK_015.check()

# --- WK-016: a CORS policy that allows any origin with credentials

WK_016 = Case(
    "WK-016",
    "rule",
    "CAP-WK-016-cors-any-origin-credentials",
    rule_id="tracex.wk-016.cors-any-origin-with-credentials",
)


def test_wk_016_uses_its_family_and_still_needs_a_supported_capability() -> None:
    WK_016.check()

# --- WK-017: a dependency taken from a git, URL or path source

WK_017 = Case(
    "WK-017",
    "rule",
    "CAP-WK-017-npm-non-registry-dependency",
    rule_id="ic.npm.non-registry-dependency",
)


def test_wk_017_uses_its_family_and_still_needs_a_supported_capability() -> None:
    WK_017.check()

# --- WK-018: a lockfile entry resolved over http:// or git://

WK_018 = Case(
    "WK-018",
    "rule",
    "CAP-WK-018-npm-insecure-lockfile-source",
    rule_id="ic.npm.insecure-lockfile-source",
)


def test_wk_018_uses_its_family_and_still_needs_a_supported_capability() -> None:
    WK_018.check()

# --- WK-019: an .npmrc that turns TLS checking off or points at http://

WK_019 = Case(
    "WK-019",
    "rule",
    "CAP-WK-019-npm-insecure-npmrc",
    rule_id="ic.npm.insecure-npmrc",
)


def test_wk_019_uses_its_family_and_still_needs_a_supported_capability() -> None:
    WK_019.check()


def test_a_weakness_recorded_as_a_family_with_no_predicates_cannot_reach_validated(monkeypatch: pytest.MonkeyPatch) -> None:
    """``none`` is a recorded answer, not a hole: it has to fail the way a missing entry does.

    Without this, a weakness written down as ``none`` would pass every predicate it was given (there are none) and
    validate on a supported capability alone, which is the opposite of what recording it as ``none`` means.
    """
    monkeypatch.setitem(validation.FAMILY_PREDICATES, "WK-999", ())
    subject = WK_001.subject("supported")
    recorded_none = validation.Subject(weakness_id="WK-999", observations=subject.observations, line_counts=subject.line_counts,
                                   eligible_paths=subject.eligible_paths, rule_refs=subject.rule_refs)
    decision = validation.evaluate(recorded_none)
    assert (decision.state, decision.level) == ("needs_review", "E2"), decision.rationale
    assert "family_predicates_defined" in [p.name for p in decision.predicates if p.state != "pass"]


def test_a_weakness_recorded_as_none_does_not_read_as_waiting_for_predicates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``none`` is deliberate, so its sentence is not "yet": nothing is coming for it."""
    monkeypatch.setitem(validation.FAMILIES.mapping, "WK-997", "none")
    subject = WK_001.subject("supported")
    recorded_none = validation.Subject(weakness_id="WK-997", observations=subject.observations, line_counts=subject.line_counts,
                                   eligible_paths=subject.eligible_paths, rule_refs=subject.rule_refs)
    rationale = " ".join(p.detail for p in validation.evaluate(recorded_none).predicates)
    assert "recorded with no validation predicates" in rationale, rationale
    assert "yet" not in rationale, rationale


def test_a_weakness_the_policy_has_never_heard_of_cannot_reach_validated() -> None:
    subject = WK_001.subject("supported")
    unknown = validation.Subject(weakness_id="WK-998", observations=subject.observations, line_counts=subject.line_counts,
                             eligible_paths=subject.eligible_paths, rule_refs=subject.rule_refs)
    assert (validation.evaluate(unknown).state, validation.evaluate(unknown).level) == ("needs_review", "E2")


# --- the version a decision was decided under

class _RecordingConn:
    """Stands in for a connection: keeps the parameters of every validation decision it is asked to write."""

    def __init__(self) -> None:
        self.decisions: list[dict[str, object]] = []

    def execute(self, statement: object, params: dict[str, object]) -> _RecordingConn:
        if "INSERT INTO validation_decisions" in str(statement):
            self.decisions.append(params)
        return self

    def scalar_one(self) -> uuid.UUID:
        return uuid.uuid4()


def test_a_decision_stored_under_the_old_version_still_reads_back_with_it() -> None:
    """The version is stored with the decision and not recomputed on the way out.

    Bumping the policy must not relabel decisions already recorded: a report has to be able to say which policy decided
    each finding, and a row written under ``validation-policy-1`` has to keep saying so after the bump. This walks the
    row parameters the way the pipeline writes them, so a recomputed version would fail here.
    """
    stored = validation.Decision("needs_review", "E2", "deterministic_rule", (), (), "decided then",
                             policy_version="validation-policy-1")
    conn = _RecordingConn()
    record_candidate(  # type: ignore[arg-type]
        conn, project_id=uuid.uuid4(), run_id=uuid.uuid4(), scope_id=uuid.uuid4(), weakness_id="WK-001",
        evidence_ids=[], status=stored.state, candidate_rationale="the check saw it", decision_rationale=stored.rationale,
        policy_version=stored.policy_version, decisions=[stored])
    assert validation.POLICY_VERSION == "validation-policy-3"
    assert validation.Decision("needs_review", "E2", "m", (), (), "r").policy_version == validation.POLICY_VERSION
    assert [row["v"] for row in conn.decisions] == ["validation-policy-1"]
    assert conn.decisions[0]["s"] == "needs_review"
    assert conn.decisions[0]["l"] == "E2"
    assert conn.decisions[0]["ra"] == "decided then"


@pytest.mark.parametrize(
    ("weakness", "tool", "kind"),
    [("WK-020", "internal-checks", "rule_match"), ("WK-035", "gitleaks", "secret_match"),
     ("WK-039", "trivy", "misconfiguration"), ("WK-028", "dockerfile-checks", "rule_match"),
     ("WK-041", "flow-checks", "rule_match")],
)
def test_new_families_bind_source_rule_and_span(weakness: str, tool: str, kind: str) -> None:
    rule = "reviewed-check"
    cap = {"id": "test-capability", "weakness_id": weakness, "tool_id": tool,
           "rule_id": rule, "support_state": "supported"}
    observation = {"capability": cap, "weakness_id": weakness, "tool_id": tool, "rule_id": rule, "kind": kind,
                   "locator": {"path": "test.txt", "start_line": 2, "end_line": 2}, "payload": {}}

    def decision(**changes: object) -> validation.Decision:
        return validation.evaluate(validation.Subject(
            weakness, ({**observation, **changes},), {"test.txt": 3}, frozenset({"test.txt"}), frozenset({rule}),
        ))

    assert decision().level == "E3"
    assert decision(tool_id="wrong-tool").level == "E2"
    assert decision(rule_id="unreviewed-check").level == "E2"
    assert decision(capability={**cap, "rule_id": "different-rule"}).level == "E2"
    assert decision(locator={"path": "test.txt"}).level == "E2"
    assert decision(locator={"path": "test.txt", "start_line": 2, "end_line": 4}).level == "E0"
    assert decision(capability={**cap, "support_state": "implemented"}).level == "E2"
    if kind == "secret_match":
        assert decision(payload={"metadata": "nonempty"}).level == "E2"


# --- the generator, which has to work while the tree is wrong -------------------------------------------

def _generator() -> Any:
    """The script as a module, so a test can point it at a temporary tree instead of this repository."""
    import importlib.util

    path = repo_root() / "scripts" / "generate_families.py"
    spec = importlib.util.spec_from_file_location("generate_families_under_test", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _mini_tree(root: Path, records: dict[str, str], mirror: dict[str, str] | None = None) -> None:
    for weakness_id, family in records.items():
        _record(root, weakness_id, family)
    if mirror is not None:
        _write(root, {"version": 1, "note": "n", "families": {}, "weaknesses": mirror})


def test_the_generator_reports_a_stale_tree_and_writes_the_file_that_fixes_it(tmp_path: Path) -> None:
    """The state the generator exists for: a record changed and the published file not regenerated.

    The generator cannot import the module that loads the published table, because that module refuses to load a table
    that disagrees with the records - so the tool would die in the one state it is for. This drives the real entrypoint
    with the tree stale and asserts both halves: the check refuses, and the write repairs it.
    """
    _mini_tree(tmp_path, {"WK-001": "rule", "WK-002": "advisory"}, mirror={"WK-001": "advisory", "WK-002": "advisory"})
    generator = _generator()
    generator.repo_root = lambda: tmp_path  # type: ignore[assignment]
    assert generator.main(["--check"]) == 1
    assert generator.main([]) == 0
    assert json.loads((tmp_path / "catalog" / "families.json").read_text())["weaknesses"] == {"WK-001": "rule",
                                                                                             "WK-002": "advisory"}
    assert generator.main(["--check"]) == 0


def test_the_generator_writes_a_file_that_is_missing_altogether(tmp_path: Path) -> None:
    """A deleted table is regenerated, not reported missing: everything it needs is in the records and in code."""
    _mini_tree(tmp_path, {"WK-001": "rule"})
    generator = _generator()
    generator.repo_root = lambda: tmp_path  # type: ignore[assignment]
    assert generator.main(["--check"]) == 1
    assert generator.main([]) == 0
    written = json.loads((tmp_path / "catalog" / "families.json").read_text())
    assert written["weaknesses"] == {"WK-001": "rule"}
    assert set(written["families"]) == set(validation.FAMILY_PREDICATES_BY_FAMILY)


def test_the_generator_refuses_a_record_naming_a_family_no_predicate_implements(tmp_path: Path) -> None:
    _mini_tree(tmp_path, {"WK-001": "vibes"})
    generator = _generator()
    generator.repo_root = lambda: tmp_path  # type: ignore[assignment]
    assert generator.main(["--check"]) == 1
    assert not (tmp_path / "catalog" / "families.json").exists()
