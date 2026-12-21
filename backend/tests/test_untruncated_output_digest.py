"""The digest of a tool run's output before it was scrubbed and cut (IMP-21).

``tool_runs.untruncated_output_digest`` is what a person checks a disputed finding against once the record kept beside
it is the redacted, bounded one. This pins the writer rather than the column: the digest is taken from the bytes the
tool wrote, at the point they are read and before ``record_of`` replaces secret shapes and cuts the record at the byte
limit, and the row carries it while ERR-18's ``output_digest`` - the digest of the bytes that were stored - stays null.

The three cases are separate on purpose. One is a run where the scrub changes the record and the cut does not bite, one
where the cut bites and the scrub is incidental, and one where the only difference between the text and the file is the
line endings the reader translates, so neither half of "before the scrub and the cut" is carried by the other.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

from alembic import command
from sqlalchemy import create_engine, text
from tests.conftest import alembic_config, run_attempt
from tests.helpers import make_world
from tests.test_pipeline_e2e import _setup

from tracex.core.limits import load_limits
from tracex.deterministic.catalog import load_registry
from tracex.deterministic.dispatch import cache, runner
from tracex.deterministic.dispatch.runner import ToolResult, merge_results
from tracex.engine.run import process_job
from tracex.engine.stages import static as static_stage
from tracex.infrastructure.storage.objects import LocalObjectStore

STUB = """
import json, pathlib, sys
req = json.loads(pathlib.Path(sys.argv[sys.argv.index("--request") + 1]).read_text())
out = pathlib.Path(req["output_dir"])
(out / "out.json").write_bytes(pathlib.Path({payload!r}).read_bytes())
print(json.dumps({{"status": "ok", "tool_version": "1.0", "elapsed_ms": 1, "cpu_ms": 1, "output_bytes": 2}}))
"""


def _run(tmp_path: Path, payload: bytes, *, limit: int | None = None) -> ToolResult:
    """Run the real tool path over a stub runner that copies ``payload`` out as the tool's own output file."""
    repo = tmp_path / "repo"
    (repo / "sandbox" / "runner").mkdir(parents=True)
    body = tmp_path / "payload.json"
    body.write_bytes(payload)
    (repo / "sandbox" / "runner" / "runner.py").write_text(STUB.format(payload=str(body)))
    reg = SimpleNamespace(tools={"semgrep": {"profile": "semgrep-json", "rule_pack": "configuration",
                                             "output_file": "out.json"}})
    limits = load_limits() if limit is None else load_limits().model_copy(
        update={"analyzer_max_output_bytes": limit})
    return runner.run_registered_tool(reg, "semgrep", tmp_path, tmp_path, limits,  # type: ignore[arg-type]
                                      repo=repo, targets=["a.js"], should_stop=lambda: False)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def test_the_digest_is_of_the_output_before_the_scrub(tmp_path: Path) -> None:
    """The record loses the key; the digest still names the output that carried it."""
    payload = b'{"results": [], "paths": {"scanned": []}, "echo": "key AKIAIOSFODNN7EXAMPLE here"}'
    result = _run(tmp_path, payload)
    assert result.raw_output is not None
    assert "AKIAIOSFODNN7EXAMPLE" not in result.raw_output, "the record is scrubbed"
    assert "[REDACTED]" in result.raw_output
    assert result.untruncated_output_digest == _sha(payload)
    assert result.untruncated_output_digest != _sha(result.raw_output.encode())


def test_the_digest_is_of_the_output_before_the_cut(tmp_path: Path) -> None:
    """The record is cut at the limit; the digest is still of the whole output, which is longer than the record."""
    limit = 240
    # Exactly at the limit, so the sandbox passes the file on; the scrub then replaces a six-character value with a
    # ten-character marker, which puts the record over the limit and makes the cut bite.
    head = '{"results": [], "paths": {"scanned": []}, "t": "token=abc123", "pad": "'
    tail = '"}'
    payload = (head + "x" * (limit - len(head) - len(tail)) + tail).encode()
    assert len(payload) == limit, "the sandbox refuses an output file over the limit rather than passing it on"
    result = _run(tmp_path, payload, limit=limit)
    assert result.raw_output is not None
    assert result.raw_output.endswith(f"[truncated at {limit} bytes]"), result.raw_output[-60:]
    assert len(result.raw_output.encode()) > limit, "the record carries the marker on top of the cut"
    assert result.untruncated_output_digest == _sha(payload)
    assert result.untruncated_output_digest != _sha(result.raw_output.encode())


def test_the_digest_is_of_the_bytes_the_tool_wrote_not_the_text_this_process_read(tmp_path: Path) -> None:
    """Reading the text translates line endings, so a digest over the text would follow the reader, not the output."""
    payload = b'{\r\n  "results": [],\r\n  "paths": {"scanned": []}\r\n}\r\n'
    result = _run(tmp_path, payload)
    assert result.untruncated_output_digest == _sha(payload)
    assert result.untruncated_output_digest != _sha(payload.replace(b"\r\n", b"\n"))
    # The text is still read the way reading a file as text reads it, so the record itself is unchanged by this.
    assert result.raw_output is not None and "\r" not in result.raw_output


def test_a_merged_run_records_no_digest_because_there_is_no_single_output() -> None:
    """One row per tool, several invocations: naming one digest would say the tool wrote something it did not."""
    one = ToolResult("trivy", "0.77.0", "ok", 1, 1, 10, raw_output="a", untruncated_output_digest=_sha(b"a"))
    two = ToolResult("trivy", "0.77.0", "ok", 1, 1, 10, raw_output="b", untruncated_output_digest=_sha(b"b"))
    merged = merge_results([one, two])
    assert merged.raw_output is None
    assert merged.untruncated_output_digest is None


def test_the_row_carries_the_digest_and_leaves_the_stored_bytes_digest_null(fresh_db_url, tmp_path, monkeypatch):
    """The writer: what the static stage commits is the digest of the tool's output, beside ERR-18's column, null."""
    eng, _w, store, job = _setup(fresh_db_url, tmp_path, "positive")
    digest = _sha(b'{"results": []}')

    def one_tool(reg, tool_id, *_a, **_k):  # type: ignore[no-untyped-def]
        return ToolResult(tool_id, reg.tools[tool_id]["version"], "ok", 1, 1, 15, scanned_paths=[],
                          raw_output='{"results": []}', untruncated_output_digest=digest)

    monkeypatch.setattr(static_stage, "run_registered_tool", one_tool)
    process_job(run_attempt(eng, job, store))
    with eng.connect() as c:
        rows = c.execute(text("SELECT tool_id, output_digest, untruncated_output_digest FROM tool_runs")).all()
    assert rows, "the static stage committed no tool run"
    assert ("semgrep", None, digest) in rows, rows
    assert {row.output_digest for row in rows} == {None}, "ERR-18's digest of the stored bytes is not written here"
    # A tool that produced no output at all has no output to name: its row stays null rather than borrowing a digest.
    assert {row.untruncated_output_digest for row in rows if row.tool_id != "semgrep"} <= {None}


def test_a_cached_result_keeps_no_copy_of_the_digest(fresh_db_url, tmp_path) -> None:
    """The digest is on the tool run's row and nowhere else: the cache payload is a second place it could surface."""
    command.upgrade(alembic_config(fresh_db_url), "head")
    eng = create_engine(fresh_db_url)
    w = make_world(eng)
    store = LocalObjectStore(tmp_path / "obj")
    doc = cache.inputs(load_registry(), "semgrep", project_id=w["project_id"], artifact_digest="a" * 64,
                       limits=load_limits(), targets=["a.js"])
    assert doc is not None
    result = ToolResult("semgrep", "1.2.3", "ok", 120, 90, 456, [], ["a.js"],
                        untruncated_output_digest=_sha(b"the tool output"))
    assert cache.store_result(eng, store, w["project_id"], doc, result, datetime(2026, 1, 1, tzinfo=UTC))
    hit = cache.lookup(eng, store, w["project_id"], doc, datetime(2026, 1, 1, tzinfo=UTC))
    assert hit is not None and hit.untruncated_output_digest is None
    with eng.connect() as c:
        row = c.execute(text("SELECT output_ref, versions FROM cache_entries")).one()
    assert b"untruncated_output_digest" not in store.get(row.output_ref, row.versions["object_version"])
    eng.dispose()
