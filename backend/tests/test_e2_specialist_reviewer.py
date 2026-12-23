"""E2.1: a tree with a lockfile that makes AGT-002 execute, and the reviewer AGT-003 review the claim that needs it.

The model is a scripted fake: no network, no key, no spend. The tools are real, so the dependency specialist has an
observation to be planned on: osv-scanner reads the lockfile against the pinned offline snapshot. Without the analyzers
the test skips (``NEEDS_OSV_TOOLS``) rather than passing on a run where "AGT-002 did not run" is true for want of a tool.

What the fixture has to carry, and why. AGT-002's own profile forbids it from proposing candidates
(``may_propose_candidates: false`` in ``agents/profiles/dependency/profile.json``), so the claim the conditional
reviewer is asked about cannot come from it: a dependency specialist interprets the advisory matches it was shown and
nothing else. The tree therefore carries what the two agents need - a lockfile so AGT-002 has input, and one
configuration finding AGT-001 can raise a claim on - and the claim the reviewer reviews is AGT-001's, left at
``needs_review`` because the capability behind it is still ``implemented``.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

import pytest

from sqlalchemy import text
from tests.test_api_flow import env, zip_bytes  # noqa: F401
from tests.test_d6_recovery import NEEDS_OSV_TOOLS
from tests.test_foundation_units import NOW
from tests.test_pipeline_e2e import _zip_dir
from tests.test_r15_closeout import _agent_rows, _run, _seam
from tests.test_status_contract import _scan

from tracex.infrastructure.jobs import leases

REPO = Path(__file__).resolve().parents[2]
CONFIG_FIXTURE = REPO / "catalog" / "checks" / "CAP-WK-001-express-session" / "fixtures" / "positive" / "app.js"
LOCKFILE_FIXTURE = REPO / "catalog" / "checks" / "CAP-WK-002-npm-lockfile" / "fixtures" / "positive"


def _tree(tmp_path: Path, *, secure: str = "false") -> Path:
    """The configuration file AGT-001 can read and the vulnerable lockfile AGT-002 is planned on, in one tree.

    ``secure`` changes the one literal the WK-001 predicate reads, so the same tree can be handed to the pipeline with
    the setting that supports a claim and with the setting that does not.
    """
    out = tmp_path / "e2"
    out.mkdir()
    source = CONFIG_FIXTURE.read_bytes()
    if secure != "false":
        assert b"secure: false" in source
        source = source.replace(b"secure: false", b"secure: " + secure.encode())
    (out / "app.js").write_bytes(source)
    for f in sorted(LOCKFILE_FIXTURE.iterdir()):
        (out / f.name).write_bytes(f.read_bytes())
    return out


class MissingPromptMarker(RuntimeError):
    """A marker the stub reads is absent from the prompt.

    That is a prompt change, not an empty tree, and it has to fail loudly: a stub that read it as "nothing to say"
    would let a renamed marker make this test pass for the wrong reason.
    """


#: One observation line as the prompt renders it: ``- ref=E-... weakness="WK-001" rule="..." file="app.js" lines=4-4``.
OBSERVATION = re.compile(
    r'^- ref=(?P<ref>E-[0-9a-f]{12}) weakness="(?P<weakness>[^"]+)" rule="(?P<rule>[^"]+)" '
    r'file="(?P<file>[^"]+)" lines=(?P<start>\d+)-(?P<end>\d+)$', re.M)
SOURCE_OPEN = re.compile(r'^<<<SOURCE-[0-9a-f]+ path=(?P<path>[^ ]+) lines=(?P<start>\d+)-(?P<end>\d+)>>>$', re.M)
SOURCE_CLOSE = re.compile(r'^<<<END-SOURCE-[0-9a-f]+>>>$', re.M)
SOURCE_LINE = re.compile(r'^\s*(?P<n>\d+)\| (?P<text>.*)$', re.M)

#: What a weakness's evidence predicate amounts to as a literal test on the source the prompt shows. A weakness with no
#: entry here is one this stub cannot raise a claim for, which is the honest answer rather than a guess.
PREDICATES = {"WK-001": lambda text: "secure: false" in text}


def _observations(body: str) -> list[dict[str, str]]:
    if "OBSERVATIONS" not in body:
        raise MissingPromptMarker("OBSERVATIONS")
    return [m.groupdict() for m in OBSERVATION.finditer(body)]


def _sources(body: str) -> dict[str, dict[int, str]]:
    if "SOURCE-" not in body:
        raise MissingPromptMarker("SOURCE")
    blocks: dict[str, dict[int, str]] = {}
    for m in SOURCE_OPEN.finditer(body):
        rest = body[m.end():]
        close = SOURCE_CLOSE.search(rest)
        if close is None:
            raise MissingPromptMarker("END-SOURCE")
        blocks[m.group("path")] = {int(x.group("n")): x.group("text")
                                   for x in SOURCE_LINE.finditer(rest[:close.start()])}
    return blocks


def _agt001(body: str) -> dict:
    """The candidate is derived from the observation and the source line the prompt carries, not from a constant."""
    sources = _sources(body)
    candidates = []
    for o in _observations(body):
        text = sources.get(o["file"], {}).get(int(o["start"]))
        predicate = PREDICATES.get(o["weakness"])
        if text is None or predicate is None or not predicate(text):
            continue
        candidates.append({
            "weakness_id": o["weakness"],
            "claim": f"{o['rule']} matches the setting at {o['file']}:{o['start']}",
            "evidence_refs": [o["ref"]],
            "locator": {"path": o["file"], "start_line": int(o["start"]), "end_line": int(o["end"])},
            "rationale": text.strip(),
        })
    return {"disposition": "candidates", "candidates": candidates}


def _agt002(body: str) -> dict:
    """An abstention with interpretations is the dependency specialist's whole vocabulary: it may not propose."""
    refs = [o["ref"] for o in _observations(body)] or sorted(set(re.findall(r"E-[0-9a-f]{12}", body)))
    return {"disposition": "abstain", "interpretations": [
        {"evidence_ref": r, "text": "the lockfile resolves this package to the version the advisory names"}
        for r in refs[:1]]}


def _agt003(body: str) -> dict:
    refs = sorted(set(re.findall(r"E-[0-9a-f]{12}", body)))
    return {"verdict": "uncertain",
            "rationale": f"the shown lines for {refs[0]} do not settle it" if refs else "the shown lines do not settle it"}


def _script(agent: str, body: str) -> str:
    """AGT-001 raises the claim, AGT-002 reads the advisory facts, AGT-003 answers the claim and leaves it unresolved."""
    reply = {"AGT-002": _agt002, "AGT-003": _agt003}.get(agent, _agt001)(body)
    return json.dumps(reply)


@NEEDS_OSV_TOOLS
def test_a_lockfile_tree_makes_agt002_execute_and_agt003_review_the_candidate(env, tmp_path):  # noqa: F811
    """Fails if the dependency specialist is skipped on a tree that carries its lockfile, if the reviewer is skipped
    while a claim it is meant to answer is unresolved, and if that claim stops coming out ``needs_review``."""
    eng, store, a, ha, pid, sid = _scan(env, _zip_dir(_tree(tmp_path)), "key-e2-1-0001")
    with eng.begin() as c:
        job = leases.claim_next(c, "w1", NOW, 60)
    calls: Counter = Counter()
    assert _run(eng, job, store, _seam(_script, calls)) == "completed"
    # The precondition, before anything about the plan: the real osv-scanner ran and produced an observation. Without
    # it, "AGT-002 did not run" would hold for want of input and every assertion below would be about a different run.
    with eng.connect() as c:
        observed = c.execute(text("SELECT count(*) FROM observations o JOIN tool_runs t ON t.id=o.tool_run_id "
                                  "WHERE t.tool_id='osv-scanner'")).scalar_one()
    assert observed >= 1, "osv-scanner produced no observation, so AGT-002 was never going to be planned"
    # Both were called, once each: the dependency specialist on its advisory matches, the reviewer on the one claim.
    assert (calls["AGT-002"], calls["AGT-003"]) == (1, 1), dict(calls)
    st = a.get(f"/v1/projects/{pid}/scans/{sid}/status").json()
    by = {x["agent_id"]: x for x in st["agents"]}
    assert (by["AGT-002"]["state"], by["AGT-002"]["model_calls"]) == ("completed", 1)
    assert (by["AGT-003"]["state"], by["AGT-003"]["model_calls"]) == ("completed", 1)
    rows = {r.agent_id: r for r in _agent_rows(eng)}
    assert (rows["AGT-002"].state, rows["AGT-002"].reason) == ("completed", None)
    assert (rows["AGT-003"].state, rows["AGT-003"].reason) == ("completed", None)
    # The claim the reviewer answered is published, and it is still unresolved: needs_review, by the reviewer's method.
    rep = a.get(f"/v1/projects/{pid}/scans/{sid}/report").json()
    claimed = [f for f in rep["findings"] if f["origin"] == "agent"]
    assert len(claimed) == 1, [f["origin"] for f in rep["findings"]]
    assert claimed[0]["validation_state"] == "needs_review"
    assert claimed[0]["validation"]["method"] == "conditional_reviewer"
    with eng.connect() as c:
        decisions = c.execute(text("SELECT method, status FROM validation_decisions")).all()
    assert ("conditional_reviewer", "needs_review") in [(d.method, d.status) for d in decisions]
    # The decision has to belong to the claim that was published. A reviewer that answered a different candidate
    # would satisfy everything above and none of what follows, which is the point of asking for it here.
    with eng.connect() as c:
        agent_candidates = c.execute(text("SELECT id, weakness_id FROM candidates WHERE origin = 'agent'")).all()
        reviewer_rows = c.execute(text("SELECT candidate_id, status FROM validation_decisions "
                                      "WHERE method = 'conditional_reviewer'")).all()
    assert len(agent_candidates) == 1, agent_candidates
    assert len(reviewer_rows) == 1, reviewer_rows
    assert reviewer_rows[0].candidate_id == agent_candidates[0].id
    assert (reviewer_rows[0].status, agent_candidates[0].weakness_id) == ("needs_review", "WK-001")
    # The fixture's own contribution, stated rather than left to the seam: the two files it carries are positives for
    # the checks they come from, so the rule path raises findings on them with no model in the loop.
    with eng.connect() as c:
        rule_weaknesses = {w for (w,) in c.execute(text("SELECT DISTINCT weakness_id FROM candidates "
                                                        "WHERE origin = 'rule'"))}
    assert {"WK-001", "WK-002"} <= rule_weaknesses, rule_weaknesses


@NEEDS_OSV_TOOLS
def test_the_candidate_disappears_when_the_fixture_stops_carrying_the_setting(env, tmp_path):  # noqa: F811
    """The other side of the derivation: the same tree with one literal changed, and the claim is gone."""
    eng, store, a, ha, pid, sid = _scan(env, _zip_dir(_tree(tmp_path, secure="true")), "key-e2-1-0002")
    with eng.begin() as c:
        job = leases.claim_next(c, "w1", NOW, 60)
    calls: Counter = Counter()
    assert _run(eng, job, store, _seam(_script, calls)) == "completed"
    rep = a.get(f"/v1/projects/{pid}/scans/{sid}/report").json()
    assert [f for f in rep["findings"] if f["origin"] == "agent"] == []
    assert [f for f in rep["findings"] if f["origin"] == "rule"], "the rule path still has to run on this tree"
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM validation_decisions WHERE method = 'conditional_reviewer'")
                         ).scalar_one() == 0


def test_the_stub_refuses_a_body_whose_markers_are_gone():
    """A renamed marker has to break this test, not quietly become "nothing to say"."""
    with pytest.raises(MissingPromptMarker):
        _agt001("TASK x\n- ref=E-23648a50c90e weakness=\"WK-001\" rule=\"r\" file=\"app.js\" lines=4-4\n")
    with pytest.raises(MissingPromptMarker):
        _agt001("TASK x\nOBSERVATIONS\n- ref=E-23648a50c90e weakness=\"WK-001\" rule=\"r\" "
                "file=\"app.js\" lines=4-4\n")
    # Present and empty is a tree with nothing to claim, and that is not an error.
    empty = ("TASK x\nOBSERVATIONS\nWEAKNESS RECORDS\n"
             "<<<SOURCE-abc path=app.js lines=1-1>>>\n     1| const app = 1;\n<<<END-SOURCE-abc>>>\n")
    assert _agt001(empty)["candidates"] == []
