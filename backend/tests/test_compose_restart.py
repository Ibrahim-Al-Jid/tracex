"""Every long-running service comes back, and a crash loop is visible (ERR-44).

Docker's default restart policy is ``no``. The ``api`` and ``maintenance`` services were the two without one: a
crashed API left the web container proxying to a dead upstream, and a dead maintenance container stopped the retention
windows while the stack still looked up. Adding the policy alone turns a visible outage into a restart loop nobody
sees, because the alert watcher reads the jobs table only, so the maintenance service also needs a healthcheck that
can tell a running pass from a container that is up and doing nothing.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))
LONG_RUNNING = ("api", "maintenance", "worker", "alerts")


def test_every_long_running_service_restarts() -> None:
    for name in LONG_RUNNING:
        assert COMPOSE["services"][name].get("restart") == "unless-stopped", name


def test_the_maintenance_service_reports_whether_passes_are_running() -> None:
    service = COMPOSE["services"]["maintenance"]
    healthcheck = service["healthcheck"]
    command = " ".join(healthcheck["test"])
    assert "TRACEX_MAINTENANCE_HEARTBEAT" in command
    assert "getmtime" in command, "the check reads the age of the stamp, not just whether it exists"
    assert service["environment"]["TRACEX_MAINTENANCE_HEARTBEAT_STALE_SECONDS"]
    # Three intervals by default, so one slow pass is not a failure but a stopped loop is.
    environment = service["environment"]
    interval = int(re.search(r":-(\d+)\}", environment["TRACEX_MAINTENANCE_INTERVAL_SECONDS"]).group(1))
    stale = int(re.search(r":-(\d+)\}", environment["TRACEX_MAINTENANCE_HEARTBEAT_STALE_SECONDS"]).group(1))
    assert stale == interval * 3


def test_the_pass_stamps_the_file_the_healthcheck_reads(tmp_path) -> None:
    from datetime import UTC, datetime

    from tracex.worker import maintenance

    path = tmp_path / "heartbeat"
    assert not path.exists()
    maintenance.write_heartbeat(path, datetime(2026, 12, 20, 12, 0, tzinfo=UTC))
    assert path.read_text(encoding="utf-8") == "2026-12-20T12:00:00+00:00"
    assert maintenance.heartbeat_path().name == "maintenance-heartbeat"
