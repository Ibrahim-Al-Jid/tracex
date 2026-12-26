"""E2.2: the record of a two-agent run, and the reader that refuses one that is missing a fact or overstates itself.

The record is one markdown page and one JSON document that have to agree, carrying the connection, the model, the
cost, the fixture and the exact commit. Four of those are required by name and each has its own rejection case here
rather than one combined check, because a test that fails on "something is missing" does not tell a reviewer which
fact a run forgot.

The sample under ``backend/tests/fixtures/run-record/`` is synthetic: it was produced offline from an invented tree,
and the reader refuses any record that calls a synthetic sample evidence by letting it carry a claim.
"""

from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("run_record", REPO / "scripts" / "run_record.py")
record = importlib.util.module_from_spec(SPEC)  # type: ignore[arg-type]
SPEC.loader.exec_module(record)  # type: ignore[union-attr]

FIXTURES = REPO / "backend" / "tests" / "fixtures" / "run-record"
SAMPLE = FIXTURES / "sample-two-agents"
TREE = FIXTURES / "synthetic-tree"


def sample() -> dict:
    """The committed sample record, as a fresh copy so a test can break one field of it."""
    return copy.deepcopy(json.loads(SAMPLE.with_suffix(".json").read_text(encoding="utf-8")))


def failures(one: dict) -> list[str]:
    return record.problems(one)


def test_the_sample_record_reads_clean() -> None:
    """The committed sample is well formed and its page agrees with its document, field by field."""
    assert record.check(SAMPLE.with_suffix(".md")) == []


def test_the_sample_is_marked_synthetic_and_its_page_says_so_at_the_top() -> None:
    """A reviewer who opens the page sees that it is not evidence before reading a single field."""
    page = SAMPLE.with_suffix(".md").read_text(encoding="utf-8")
    lines = page.splitlines()
    assert lines[2] == record.SYNTHETIC_BANNER
    assert "not evidence of a live run" in lines[2]


def test_a_missing_connection_name_is_refused() -> None:
    """The connection is one of the four required facts, and it fails on its own name."""
    one = sample()
    one["connection"]["name"] = ""
    assert any(f.startswith("Connection:") for f in failures(one)), failures(one)


def test_a_missing_model_is_refused() -> None:
    """The model is required, and a provider with no model named is not a model."""
    one = sample()
    one["model"]["models"] = []
    assert any(f.startswith("Model:") for f in failures(one)), failures(one)
    one["model"]["provider"] = ""
    assert any(f.startswith("Model:") for f in failures(one)), failures(one)


def test_a_missing_fixture_is_refused() -> None:
    """The fixture is required: a run against nothing is not a run anyone can repeat."""
    one = sample()
    one["fixture"] = {}
    assert any(f.startswith("Fixture:") for f in failures(one)), failures(one)
    one["fixture"] = {"path": "backend/tests/fixtures/run-record/synthetic-tree", "sha256": "not-a-digest"}
    assert any(f.startswith("Fixture:") for f in failures(one)), failures(one)


def test_a_missing_or_short_commit_is_refused() -> None:
    """The exact commit is required, and a branch name or a short sha is not the exact commit."""
    for sha in ("", "bd2ffc3", "main"):
        one = sample()
        one["commit"]["sha"] = sha
        assert any(f.startswith("Commit:") for f in failures(one)), (sha, failures(one))


def test_a_run_where_only_one_agent_executed_is_refused() -> None:
    """Both agents have to appear as executed; a skipped reviewer is a partial pipeline, not a quiet pass."""
    one = sample()
    one["agents"][1]["state"] = "skipped"
    found = failures(one)
    assert any(f.startswith("Agents: AGT-003") for f in found), found
    one = sample()
    one["agents"] = [{"id": "AGT-002", "state": "executed"}]
    assert any("AGT-003 is not in the record" in f for f in failures(one)), failures(one)


def test_a_partial_run_cannot_carry_a_claim() -> None:
    """The plan's line: no claim if the run was partial."""
    one = sample()
    one["run"]["status"] = "partial"
    assert not any(f.startswith("Claims:") for f in failures(one)), failures(one)
    one["claims"] = ["E2.2"]
    assert any(f.startswith("Claims: the run is partial") for f in failures(one)), failures(one)


def test_a_synthetic_sample_cannot_carry_a_claim() -> None:
    """A sample verifies the format. The moment it claims a requirement it is overstating what happened."""
    one = sample()
    one["claims"] = ["E2.2"]
    assert any(f.startswith("Claims: a synthetic sample is not evidence") for f in failures(one)), failures(one)


def test_a_live_record_that_is_complete_can_carry_its_claim() -> None:
    """The reader is not refusing everything: the shape a real run produces passes with its claim on it."""
    one = sample()
    one["kind"] = "live"
    one["claims"] = ["E2.2"]
    assert failures(one) == [], failures(one)


def test_a_page_that_disagrees_with_its_document_fails_by_field_name(tmp_path: Path) -> None:
    """The two forms exist to be compared. An edited page is a record that cannot be trusted."""
    one = sample()
    page, found = record.write_record(one, tmp_path / "sample.md", title="two agents on one review")
    assert found == []
    text = page.read_text(encoding="utf-8")
    page.write_text(text.replace("- Connection: synthetic (no connection was used)",
                                 "- Connection: a different connection"), encoding="utf-8")
    found = record.check(page)
    assert any(f.startswith("Connection: the page says") for f in found), found


def test_a_page_that_drops_a_field_fails(tmp_path: Path) -> None:
    """A page missing a line is missing the fact that line carried, even when the document still has it."""
    one = sample()
    page, _ = record.write_record(one, tmp_path / "sample.md", title="two agents on one review")
    kept = [line for line in page.read_text(encoding="utf-8").splitlines() if not line.startswith("- Fixture:")]
    page.write_text("\n".join(kept) + "\n", encoding="utf-8")
    assert any(f.startswith("Fixture: the page does not carry") for f in record.check(page)), record.check(page)


def test_a_page_without_its_document_is_refused(tmp_path: Path) -> None:
    """Half a record is not a record."""
    one = sample()
    page, _ = record.write_record(one, tmp_path / "sample.md", title="two agents on one review")
    page.with_suffix(".json").unlink()
    assert any("JSON document beside the page is missing" in f for f in record.check(page)), record.check(page)


def test_the_harness_derives_the_agents_the_model_and_the_cost_from_the_report() -> None:
    """What the run's own report carries is read from it rather than typed into the record by hand."""
    report = json.loads((FIXTURES / "synthetic-report.json").read_text(encoding="utf-8"))
    one = record.from_report(report, connection="synthetic (no connection was used)", fixture=TREE,
                             commit=("bd2ffc3b7ae70fcbe5e34b79f810d833fa73e582", "Merge #396 into main"),
                             kind="synthetic", cost={"currency": "USD", "amount": "0"}, claims=[])
    assert [(a["id"], a["state"]) for a in one["agents"]] == [("AGT-002", "executed"), ("AGT-003", "executed")]
    assert one["model"] == {"provider": "synthetic", "models": ["synthetic/scripted-model"], "calls": 2}
    assert one["cost"] == {"currency": "USD", "amount": "0", "charged_tokens": 0}
    assert one["fixture"]["sha256"] == record.digest(TREE)
    assert record.problems(one) == [], record.problems(one)


def test_the_harness_refuses_to_write_a_record_it_would_then_reject(tmp_path: Path) -> None:
    """Nothing half-formed reaches a page: the writer validates before it writes."""
    one = sample()
    one["connection"]["name"] = ""
    with pytest.raises(ValueError, match="Connection"):
        record.write_record(one, tmp_path / "sample.md", title="two agents on one review")
    assert list(tmp_path.iterdir()) == []


def test_the_fixture_digest_follows_the_fixture_contents(tmp_path: Path) -> None:
    """A record ties the run to what it read: same path, edited file, different digest."""
    tree = tmp_path / "tree"
    tree.mkdir()
    (tree / "app.js").write_text("one\n", encoding="utf-8")
    before = record.digest(tree)
    (tree / "app.js").write_text("two\n", encoding="utf-8")
    assert record.digest(tree) != before
    assert record.digest(tree) == record.digest(tree)


def test_a_text_commit_is_refused_by_field_name_rather_than_crashing() -> None:
    """A record written before the format can carry a string where an object belongs, and the reader names the field.

    The Dec 6 intake record in `docs/records/live-runs/` does exactly this. Reading it as an object raised
    AttributeError, so a maintainer running the reader got a traceback instead of the field the record is missing, and
    the reader's whole purpose is to say which field a run forgot.
    """
    one = sample()
    one["commit"] = "a text commit where the format wants the sha and the subject"
    found = failures(one)
    assert any(f.startswith("Commit: expected an object, found str") for f in found), found


def test_a_record_with_no_agents_is_refused_by_field_name_rather_than_crashing(tmp_path: Path) -> None:
    """A document that cannot be rendered is judged, not rendered: the reader answers the missing field.

    The other pre-format record in `docs/records/live-runs/` has no `agents` at all. The page comparison called
    `render()` first, which raised KeyError on the absent list before any field could be named.
    """
    one = sample()
    del one["agents"]
    found = failures(one)
    assert any("is not in the record at all" in f for f in found), found

    page = tmp_path / "2026-12-06-sample.md"
    page.write_text(SAMPLE.with_suffix(".md").read_text(encoding="utf-8"), encoding="utf-8")
    page.with_suffix(".json").write_text(json.dumps(one), encoding="utf-8")
    checked = record.check(page)
    assert any(f.startswith("Agents:") for f in checked), checked


def test_the_landed_e2_2_record_pair_reads_clean() -> None:
    """The record this work landed in docs/records/live-runs/ is one the reader accepts, page and document both.

    A format proved only by a fixture under backend/tests/ is a format proved by a file the reader was written beside.
    This reads the pair that was actually committed: if the page and the document have drifted since it was written, or
    if a field the format requires was never filled in, the reader names the field and this fails.
    """
    landed = REPO / "docs" / "records" / "live-runs" / "2026-12-25-e2-2-two-agents.md"
    document = landed.with_suffix(".json")
    assert landed.is_file(), f"{landed} is not in the tree"
    assert document.is_file(), f"{document} is not in the tree"
    # The three facts this item asks the test to assert, here rather than in the CI step beside it: the record says it is
    # a live run, the commit it names is a commit this repository holds, and the fixture digest is the digest of the bytes
    # at the recorded path. `check` on its own would accept a synthetic record too, because both kinds are valid.
    #
    # Resolving the commit needs the object to be in the clone, and it is: the backend-tests job checks out with
    # `fetch-depth: 0` in .github/workflows/ci.yml, so this is not the traceability job that has to fetch one commit by
    # name. If that checkout is ever made shallow, this fails with the reason named rather than passing on less. There is
    # no skip and no early return: a commit this repository does not hold has to fail here.
    assert json.loads(document.read_text(encoding="utf-8"))["kind"] == "live"
    assert record.check(landed, verify_objects=True) == [], record.check(landed, verify_objects=True)


def _written(tmp_path: Path, record_dict: dict) -> Path:
    """A page and its document, written where a check can read them, so the object checks run on a real pair."""
    page = tmp_path / "sample-two-agents.md"
    page.write_text(SAMPLE.with_suffix(".md").read_text(encoding="utf-8"), encoding="utf-8")
    page.with_suffix(".json").write_text(json.dumps(record_dict), encoding="utf-8")
    return page


def test_a_record_naming_a_commit_this_repository_does_not_hold_is_refused(tmp_path: Path) -> None:
    """Verifying objects means resolving the commit, not trusting forty hexadecimal characters.

    Off by default, because a shallow clone cannot answer and an unanswerable check must not call a record wrong; with
    the flag on, a commit that is not in this repository is named as the field that is wrong.
    """
    one = sample()
    one["commit"]["sha"] = "0" * 40
    page = _written(tmp_path, one)
    plain = record.check(page)
    assert not any("is not a commit in this repository" in f for f in plain), plain
    found = record.check(page, verify_objects=True)
    assert any(f.startswith("Commit:") and "is not a commit in this repository" in f for f in found), found


def test_a_record_whose_fixture_digest_matches_no_bytes_is_refused(tmp_path: Path) -> None:
    """The recorded digest is recomputed against the tree it names, so a digest nobody checked is caught."""
    one = sample()
    one["fixture"]["sha256"] = "f" * 64
    page = _written(tmp_path, one)
    found = record.check(page, verify_objects=True)
    assert any(f.startswith("Fixture:") and "not the digest of the bytes" in f for f in found), found


def test_a_fixture_that_is_not_in_the_tree_is_named_rather_than_passed(tmp_path: Path) -> None:
    one = sample()
    one["fixture"]["path"] = "a/tree/that/is/not/here"
    page = _written(tmp_path, one)
    found = record.check(page, verify_objects=True)
    assert any("is not in this tree" in f for f in found), found
