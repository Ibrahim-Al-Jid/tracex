"""One path in production purges a project, and the tree says which.

``worker/purge.py`` ran the same ``purge_due_projects`` the maintenance pass runs, was not a compose service, and told
an operator to schedule it — so the tree offered two ways to run one destructive job and no statement of which one
production used. The maintenance pass is the scheduled path; it purges with the same function and takes the same
``--limit``, so a manual pass is that entrypoint, not a second one.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "backend" / "src" / "tracex"


def test_there_is_no_second_purge_entrypoint() -> None:
    assert not (SRC / "worker" / "purge.py").exists()


def test_the_maintenance_pass_is_the_one_that_purges() -> None:
    maintenance = (SRC / "worker" / "maintenance.py").read_text(encoding="utf-8")
    service = (SRC / "modules" / "maintenance" / "service.py").read_text(encoding="utf-8")
    assert "from tracex.modules.maintenance.service import" in maintenance
    assert "purge_due_projects" in service


def test_the_deploy_schedules_the_maintenance_pass_and_nothing_else() -> None:
    compose = (ROOT / "compose.yaml").read_text(encoding="utf-8")
    runs = set(re.findall(r"python -m tracex\.worker\.[a-z_]+", compose))
    assert "python -m tracex.worker.maintenance" in runs
    assert not {run for run in runs if "purge" in run}
