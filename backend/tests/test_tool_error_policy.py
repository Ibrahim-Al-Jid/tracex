"""Which entries in a tool's ``errors`` list fail the scan, and which are only a coverage limitation.

Only the (tool, type, level) triples in ``NON_FATAL_TOOL_ERRORS`` are limitations; everything else stays fatal, and a
tool that crashes is still a failure whatever its errors list says.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from tracex.core.limits import load_limits
from tracex.deterministic.dispatch import runner
from tracex.deterministic.dispatch.failure import ToolFailure
from tracex.deterministic.dispatch.normalizers import _tool_error_notes

RUNNER = """
import json, pathlib, sys
req = json.loads(pathlib.Path(sys.argv[sys.argv.index("--request") + 1]).read_text())
out = pathlib.Path(req["output_dir"])
(out / "out.json").write_text(json.dumps({"results": [], "paths": {"scanned": ["a.js"]}, "errors": ERRORS}))
print(json.dumps(STATUS))
"""
OK = {"status": "ok", "tool_version": "1.0", "elapsed_ms": 1, "cpu_ms": 1, "output_bytes": 2}


def _run(tmp_path: Path, errors: list, outcome: dict):
    runner_dir = tmp_path / "sandbox" / "runner"
    runner_dir.mkdir(parents=True)
    (runner_dir / "runner.py").write_text(RUNNER.replace("ERRORS", repr(errors)).replace("STATUS", repr(outcome)))
    reg = SimpleNamespace(tools={"semgrep": {"profile": "semgrep-json", "rule_pack": "configuration",
                                             "output_file": "out.json"}})
    return runner.run_registered_tool(reg, "semgrep", tmp_path, tmp_path, load_limits(), repo=tmp_path,
                                          targets=["a.js"], should_stop=lambda: False)


def test_a_warn_level_partial_parsing_is_a_limitation_not_a_failure() -> None:
    notes = _tool_error_notes("semgrep", [{"level": "warn", "type": ["PartialParsing", [{"path": "/work/src/server.ts"}]],
                                           "path": "/work/src/server.ts"}])
    assert len(notes) == 1 and "server.ts" in notes[0] and "/work/src/" not in notes[0] and "PartialParsing" in notes[0]


def test_a_warn_level_timeout_is_a_limitation_and_duplicates_collapse() -> None:
    entry = {"level": "warn", "type": "Timeout", "path": "/work/src/docs/swagger-ui-bundle.js"}
    assert len(_tool_error_notes("semgrep", [entry, dict(entry)])) == 1


@pytest.mark.parametrize("errors", [
    [{"level": "error", "type": "PartialParsing", "path": "a.js"}],      # same type, fatal level
    [{"level": "warn", "type": "SyntaxError", "path": "a.js"}],          # other type at the allowed level
    [{"level": "warn", "type": "PartialParsing", "path": "a.js"}, {"level": "error", "type": "Timeout"}],  # one bad entry
    [{"type": "Timeout", "path": "a.js"}],                               # no level
    [{"level": "warn", "path": "a.js"}],                                 # no type
    ["something went wrong"],                                            # not an object
    {"level": "warn", "type": "Timeout"},                                # not a list
])
def test_everything_else_stays_fatal_and_names_the_tool(errors) -> None:
    with pytest.raises(ToolFailure) as caught:
        _tool_error_notes("semgrep", errors)
    assert caught.value.status == "tool_reported_errors" and caught.value.tool == "semgrep"


def test_a_flow_check_that_could_not_parse_a_file_names_it_as_a_limitation() -> None:
    """The flow checker parses Python itself, so an unparsed file is a file it did not read, and the report says which."""
    notes = _tool_error_notes("flow-checks", [{"level": "warn", "type": "PartialParsing", "path": "/work/src/pkg/bad.py"}])
    assert len(notes) == 1 and "pkg/bad.py" in notes[0] and "/work/src/" not in notes[0]
    assert "could not be fully parsed" in notes[0]


@pytest.mark.parametrize("entry", [
    {"level": "error", "type": "PartialParsing", "path": "/work/src/a.py"},
    {"level": "warn", "type": "SyntaxError", "path": "/work/src/a.py"},
    {"level": "warn", "type": "Timeout", "path": "/work/src/a.py"},
])
def test_the_flow_check_has_no_other_non_fatal_entry(entry) -> None:
    with pytest.raises(ToolFailure):
        _tool_error_notes("flow-checks", [entry])


def test_the_allowed_entries_are_per_tool() -> None:
    with pytest.raises(ToolFailure):
        _tool_error_notes("osv-scanner", [{"level": "warn", "type": "Timeout", "path": "a"}])


def test_a_run_with_a_warn_entry_returns_its_findings_and_the_note(tmp_path: Path) -> None:
    result = _run(tmp_path, [{"level": "warn", "type": "Timeout", "path": "/work/src/big.js"}], OK)
    assert result.status == "ok" and result.scanned_paths == ["a.js"] and len(result.notes) == 1


def test_a_run_with_an_error_level_entry_fails(tmp_path: Path) -> None:
    with pytest.raises(ToolFailure) as caught:
        _run(tmp_path, [{"level": "error", "type": "Timeout", "path": "big.js"}], OK)
    assert caught.value.status == "tool_reported_errors"


def test_a_tool_crash_is_not_swallowed_by_a_clean_looking_errors_list(tmp_path: Path) -> None:
    crashed = {"status": "tool_failed", "tool_version": "1.0", "elapsed_ms": 1, "cpu_ms": 1, "output_bytes": 2, "exit_code": 2}
    with pytest.raises(ToolFailure) as caught:
        _run(tmp_path, [{"level": "warn", "type": "Timeout", "path": "big.js"}], crashed)
    assert caught.value.status != "tool_reported_errors" and caught.value.tool == "semgrep"
