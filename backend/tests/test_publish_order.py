"""The order a report is built in is the observations' content, not the row order the database returned (ERR-17 follow-up).

A secret's and a check's identity is the file it was found in (ERR-17), so two observations on one file share an
identity and land in one cluster. The cluster takes its span from the first observation it holds, and the report's
snippet is cut from that span, so whichever observation comes first decides what a reader sees. The committed rows
arrive ordered by ``created_at`` and then by the row id, and the id is a fresh UUID on every run: two observations
written in the same transaction tie, and the tie is broken differently in each run. The same snapshot then publishes
two different snippets, which is what tool-e2e caught on the AWS S3 public-ACL fixture.

These cases pin the order to what the observations say, so a re-run of the same snapshot publishes the same block.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from tracex.engine.checkpoints import publishable_observations
from tracex.modules.findings.identity import cluster_candidates_apart

CAP = {"id": "CAP-WK-039-aws-s3-no-public-access-with-acl", "tool_id": "trivy", "rule_id": "trivy.aws-0087",
       "weakness_id": "WK-039", "applicability": {}, "languages": ["terraform"]}


def _reg() -> Any:
    return SimpleNamespace(capabilities={CAP["id"]: CAP})


def _plan() -> Any:
    return SimpleNamespace(capabilities={CAP["id"]: SimpleNamespace(eligible=["main.tf"])})


def _row(start: int, end: int, row_id: str) -> Any:
    """One trivy observation: the identity is the file, so both rows share it whatever span they report."""
    return SimpleNamespace(
        rule_id="trivy.aws-0087", tool_id="trivy",
        locator={"path": "main.tf", "start_line": start, "end_line": end},
        payload={"check": "AWS-0087", "severity": "HIGH"}, tool_run_id="run", kind="rule_match",
        identity="main.tf", id=row_id)


#: The two spans the fixture's two trivy checks report on the same file, in the order the row id decided.
ACL = _row(4, 7, "0f8a1c2e-0000-4000-8000-000000000001")
KEY = _row(6, 6, "0f8a1c2e-0000-4000-8000-000000000002")


def test_the_publishable_order_does_not_depend_on_the_row_order() -> None:
    files = {"main.tf": object()}
    one = publishable_observations(_reg(), _plan(), files, [ACL, KEY])
    other = publishable_observations(_reg(), _plan(), files, [KEY, ACL])

    assert [(o["locator"]["start_line"], o["locator"]["end_line"]) for o in one] == [(4, 7), (6, 6)]
    assert one == other


def test_the_cluster_span_and_so_the_snippet_is_the_same_either_way() -> None:
    files = {"main.tf": object()}
    spans = []
    for rows in ([ACL, KEY], [KEY, ACL]):
        (cluster,) = cluster_candidates_apart(publishable_observations(_reg(), _plan(), files, rows), [], None)
        spans.append((cluster.start_line, cluster.end_line))

    assert spans == [(4, 7), (4, 7)]
