"""A maintenance warning names the object it is about (ERR-43).

``JsonFormatter.format`` serialises ``record.fields``, which is the wrapper ``worker/main.py`` uses everywhere. A key
passed as ``extra={"key": ...}`` never reaches the line, so an operator reading the log of a pass that keeps failing on
one object cannot tell which object it is. The warnings are read back through the real formatter here, not through a
mock, because the defect was the formatter's contract rather than the call.
"""

from __future__ import annotations

import io
import json
import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import text
from tests.test_raw_diagnostics import TOOL_TEXT, _tool_run

from helpers import make_world
from tracex.core.limits import load_limits
from tracex.engine import checkpoints
from tracex.infrastructure.observability.logging import JsonFormatter
from tracex.infrastructure.storage.objects import LocalObjectStore, ObjectUnavailable
from tracex.modules.maintenance import service as maintenance


class Capture:
    """A handler that keeps what the real formatter emitted for ``tracex.maintenance``."""

    def __init__(self) -> None:
        self.stream = io.StringIO()
        self.handler = logging.StreamHandler(self.stream)
        self.handler.setFormatter(JsonFormatter())
        self.logger = logging.getLogger("tracex.maintenance")

    def __enter__(self) -> Capture:
        self.logger.addHandler(self.handler)
        self.logger.setLevel(logging.INFO)
        return self

    def __exit__(self, *_exc: object) -> None:
        self.logger.removeHandler(self.handler)

    def lines(self) -> list[dict[str, object]]:
        return [json.loads(line) for line in self.stream.getvalue().splitlines() if line.strip()]


class Unavailable:
    """A store that cannot delete, so the warning under test is the one that fires."""

    def delete_version(self, _key: str, _version: str) -> None:
        raise ObjectUnavailable("object store call failed: SlowDown")

    def list_keys(self, _prefix: str) -> list[str]:
        return []


def test_a_raw_diagnostic_that_could_not_be_removed_is_named_in_the_line(engine, tmp_path) -> None:
    world = make_world(engine, with_artifact_version=True)
    run_id = _tool_run(engine, world)
    store = LocalObjectStore(tmp_path / "obj")
    with engine.begin() as c:
        checkpoints.store_raw_output(c, store, project_id=world["project_id"], run_id=world["run_id"],
                                     tool_run_id=run_id, tool_id="semgrep", raw_output=TOOL_TEXT)
        ref = c.execute(text("SELECT raw_output_ref FROM tool_runs WHERE id=:i"), {"i": run_id}).scalar_one()
    key = ref.split("@", 1)[0]
    later = datetime.now(UTC) + timedelta(seconds=load_limits().raw_diagnostic_ttl_seconds + 60)

    with Capture() as captured:
        maintenance.expire_raw_diagnostics(engine, Unavailable(), load_limits(), later)  # type: ignore[arg-type]

    line = [row for row in captured.lines() if "could not be removed" in str(row.get("msg"))]
    assert line, captured.stream.getvalue()
    assert line[-1]["key"] == key
    with engine.connect() as c:
        assert c.execute(text("SELECT object_ref FROM pending_object_deletions")).scalar_one() == ref

    # A fresh pass has no owner row to select. Its queued task must still find only the original version.
    newer = store.put(key, b"new diagnostic")
    assert maintenance.expire_raw_diagnostics(engine, store, load_limits(), later) == 0
    with engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM pending_object_deletions")).scalar_one() == 0
    assert store.get(key, newer.version) == b"new diagnostic"


def test_the_reference_is_committed_before_the_diagnostic_object_is_deleted(engine, tmp_path) -> None:
    """IMP-35: the row lock is not held across a store call, and the deletion follows the commit that clears the row."""
    from sqlalchemy import event

    world = make_world(engine, with_artifact_version=True)
    run_id = _tool_run(engine, world)
    store = LocalObjectStore(tmp_path / "obj")
    with engine.begin() as c:
        checkpoints.store_raw_output(c, store, project_id=world["project_id"], run_id=world["run_id"],
                                     tool_run_id=run_id, tool_id="semgrep", raw_output=TOOL_TEXT)
    later = datetime.now(UTC) + timedelta(seconds=load_limits().raw_diagnostic_ttl_seconds + 60)
    events: list[str] = []

    class Recording:
        def delete_version(self, key: str, version: str) -> None:
            events.append("delete")
            store.delete_version(key, version)

        def list_keys(self, prefix: str) -> list[str]:
            return store.list_keys(prefix)

    event.listen(engine, "commit", lambda _conn: events.append("commit"))
    assert maintenance.expire_raw_diagnostics(engine, Recording(), load_limits(), later) == 1  # type: ignore[arg-type]

    assert events.index("commit") < events.index("delete")
    with engine.begin() as c:
        assert c.execute(text("SELECT raw_output_ref FROM tool_runs WHERE id=:i"), {"i": run_id}).scalar() is None
