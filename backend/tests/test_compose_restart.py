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


def test_local_mail_delivery_is_configured_only_for_the_api() -> None:
    services = COMPOSE["services"]
    env = services["api"]["environment"]
    assert "http://localhost:8080/reset/confirm" in env["TRACEX_RESET_LINK_BASE"]
    assert env["TRACEX_DEV_LOG_RESET_TOKEN"].endswith(":-false}")
    for setting in ("HOST", "PORT", "USERNAME", "PASSWORD", "STARTTLS", "SSL", "TIMEOUT_SECONDS"):
        key = f"TRACEX_SMTP_{setting}"
        assert key in env[key]
        assert all(key not in svc.get("environment", {}) for name, svc in services.items() if name != "api")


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

    from pydantic import SecretStr

    from tracex.core.settings import Settings
    from tracex.worker import maintenance

    path = tmp_path / "heartbeat"
    assert not path.exists()
    assert maintenance.write_heartbeat(path, datetime(2026, 12, 20, 12, 0, tzinfo=UTC)) is True
    assert path.read_text(encoding="utf-8") == "2026-12-20T12:00:00+00:00"
    settings = Settings(session_secret=SecretStr("s" * 40), object_store_dir=tmp_path / "data" / "objects")
    assert maintenance.heartbeat_path(settings) == tmp_path / "data" / maintenance.HEARTBEAT_FILENAME


def test_a_configured_heartbeat_path_wins(monkeypatch, tmp_path) -> None:
    from pydantic import SecretStr

    from tracex.core.settings import Settings
    from tracex.worker import maintenance

    monkeypatch.setenv(maintenance.HEARTBEAT_PATH_ENV, str(tmp_path / "configured"))
    settings = Settings(session_secret=SecretStr("s" * 40), object_store_dir=tmp_path / "data" / "objects")

    assert maintenance.heartbeat_path(settings) == tmp_path / "configured"


def test_a_heartbeat_that_cannot_be_written_is_logged_and_not_raised(tmp_path) -> None:
    """The runner may deny the directory. A pass that has done its work must not exit non-zero over the stamp."""
    from datetime import UTC, datetime

    from tracex.worker import maintenance

    blocked = tmp_path / "readonly"
    blocked.mkdir()
    blocked.chmod(0o500)
    try:
        assert maintenance.write_heartbeat(blocked / "heartbeat", datetime.now(UTC)) is False
    finally:
        blocked.chmod(0o700)
