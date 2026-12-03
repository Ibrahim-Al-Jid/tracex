"""A run's findings and evidence are read through their own project and their own run.

The list, one finding and the evidence page were read by ``api/routes_extra.py`` and are read by
``modules/findings/service.py`` now. These pin the scoping that move had to keep: a scan shows its own run's findings,
and a finding that belongs to another project's run is not found through it.
"""

from __future__ import annotations

from tests.test_pagination import _run, env  # noqa: F401  the API world and the run seeder this module drives


def _project(client, headers, name: str) -> tuple[str, str]:
    pid = client.post("/v1/projects", json={"name": name}, headers=headers).json()["id"]
    aid = client.post(f"/v1/projects/{pid}/assets", json={"identifier": "repo"}, headers=headers).json()["id"]
    return pid, aid


def test_a_scan_shows_its_own_runs_findings_and_no_others(env) -> None:  # noqa: F811
    eng, _, login = env
    client, headers = login("a")
    pid_a, aid_a = _project(client, headers, "a")
    pid_b, aid_b = _project(client, headers, "b")
    scan_a = _run(eng, pid_a, aid_a, 3)
    scan_b = _run(eng, pid_b, aid_b, 5)

    a = client.get(f"/v1/projects/{pid_a}/scans/{scan_a}/findings?limit=200").json()["items"]
    b = client.get(f"/v1/projects/{pid_b}/scans/{scan_b}/findings?limit=200").json()["items"]
    assert len(a) == 3 and len(b) == 5
    assert not {i["finding_id"] for i in a} & {i["finding_id"] for i in b}
    assert all(i["evidence"] for i in a)  # the evidence of the page came with it

    # A finding of the other project's run is not found through this scan.
    assert client.get(f"/v1/projects/{pid_a}/scans/{scan_a}/findings/{b[0]['finding_id']}").status_code == 404
    # Nor is it reachable by asking for this scan under the other project.
    assert client.get(f"/v1/projects/{pid_b}/scans/{scan_a}/findings").status_code == 404


def test_the_evidence_page_holds_only_its_own_runs_evidence(env) -> None:  # noqa: F811
    eng, _, login = env
    client, headers = login("a")
    pid_a, aid_a = _project(client, headers, "a")
    pid_b, aid_b = _project(client, headers, "b")
    scan_a = _run(eng, pid_a, aid_a, 3)
    scan_b = _run(eng, pid_b, aid_b, 5)

    a = client.get(f"/v1/projects/{pid_a}/scans/{scan_a}/evidence?limit=200").json()["items"]
    b = client.get(f"/v1/projects/{pid_b}/scans/{scan_b}/evidence?limit=200").json()["items"]
    assert len(a) == 3 and len(b) == 5
    assert not {e["id"] for e in a} & {e["id"] for e in b}
    assert set(a[0]) == {"id", "locator", "content_digest", "source_kind"}
