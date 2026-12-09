"""What a failed tool run is allowed to say about itself: numbers, never the tool's own words.

The Semgrep flake is diagnosed from these facts, so they have to carry the two numbers that separate the shapes (the
class of stderr and the child's own exit code) while keeping every rule file and repository path out of the log.
"""
from __future__ import annotations

import pytest

from tracex.intelligence.tools import execution
from tracex.intelligence.tools.dispatcher import (
    STDERR_CLASSES,
    core_exit,
    failure_facts,
    stderr_class,
)

SEMGREP_CORE_EXIT = "Semgrep failed: semgrep-core exited with 137 while scanning /work/src/app.js"
SEMGREP_CODE = ("Traceback (most recent call last):\n  ...\n"
                "subprocess.CalledProcessError: Command 'x' returned non-zero exit status 2\nexited with code 2")


@pytest.mark.parametrize(("stderr", "expected"), [
    (SEMGREP_CORE_EXIT, 137),
    (SEMGREP_CODE, 2),
    ("Semgrep ran fine and found nothing", None),
    ("semgrep-core exited with a signal", None),  # no integer, so no fact
    ("exited with code 999", None),  # three digits at most: 999 is not an exit code we would record as one
    (None, None),
    (b"semgrep-core exited with 2", None),  # bytes are not text we parse
])
def test_the_child_exit_code_is_read_as_an_integer_or_not_at_all(stderr, expected) -> None:
    assert core_exit(stderr) == expected


@pytest.mark.parametrize("phrase", [
    "rpc subprocess failed",
    "semgrep-core exited with 2",
    "unexpected output from semgrep-core",
    "fatal error: something",
    "can't start new thread",
    "timed out waiting for semgrep-core",
])
def test_every_shape_we_have_seen_matches_a_class(phrase: str) -> None:
    assert stderr_class(phrase) != 0, f"{phrase!r} matches no class, so a red run would report 0 again"


def test_the_facts_carry_the_numbers_and_nothing_else() -> None:
    outcome = {"exit_code": 2, "elapsed_ms": 24090, "peak_rss_kb": 20040, "uid_tasks": 48,
               "stderr_tail": SEMGREP_CORE_EXIT + "\nrule: /work/rules/aws.yaml in /work/src/app.js",
               "limits": {"memory_bytes": 8589934592}}
    facts = failure_facts(outcome)
    assert facts == {"exit_code": 2, "elapsed_ms": 24090, "peak_rss_kb": 20040, "uid_tasks": 48, "core_exit": 137,
                     "stderr_class": STDERR_CLASSES.index(r"semgrep-core exited with") + 1, "memory_limit": 8589934592}
    assert all(type(value) is int for value in facts.values())
    assert not any("/work/" in str(value) for value in facts.values())


def test_a_run_whose_stderr_names_no_code_carries_no_core_exit() -> None:
    facts = failure_facts({"exit_code": 2, "elapsed_ms": 1, "stderr_tail": "something we cannot classify"})
    assert "core_exit" not in facts and facts["stderr_class"] == 0


def test_the_word_after_core_exited_with_is_kept_short_and_nothing_else_is() -> None:
    from tracex.intelligence.tools.dispatcher import ToolFailure, core_exit_word, failure_words

    assert core_exit_word("rpc subprocess failed: semgrep-core exited with signal 9 while reading /work/secret.js") == ("signal", 9)
    assert core_exit_word("semgrep-core exited with SIGKILL") == ("sigkill", None)
    assert core_exit_word("semgrep-core exited with 137") is None  # a number is core_exit's job
    assert core_exit_word("nothing here") is None and core_exit_word(None) is None
    # a long run of letters is cut off by the bound, not carried through
    assert core_exit_word("semgrep-core exited with " + "a" * 40) is None
    assert failure_words({"stderr_tail": "semgrep-core exited with signal 9"}) == {"core_exit_word": "signal"}
    assert failure_facts({"stderr_tail": "semgrep-core exited with signal 9"})["core_exit_arg"] == 9
    assert ToolFailure("failed", words={"core_exit_word": "bad word/../x", "other": 5}).words == {}  # type: ignore[dict-item]


def test_a_failed_tool_run_logs_its_numbers_where_the_tool_is_run(caplog, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import json
    import subprocess

    import pytest

    from tracex.core.limits import load_limits, repo_root
    from tracex.intelligence.tools import dispatcher
    from tracex.intelligence.tools.dispatcher import ToolFailure
    from tracex.intelligence.tools.registry import load_registry

    class _Proc:
        returncode = 0

        def communicate(self, *a, **k):  # noqa: ANN002, ANN003
            return json.dumps({"status": "failed", "exit_code": 2, "elapsed_ms": 5, "peak_rss_kb": 7, "uid_tasks": 3,
                               "stderr_tail": "semgrep-core exited with signal 9 on /work/secret.js"}) + "\n", ""

    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: _Proc())
    monkeypatch.setattr(execution, "_poll_process", lambda proc, *a, **k: proc.communicate())
    reg = load_registry()
    caplog.set_level("ERROR")
    with pytest.raises(ToolFailure):
        dispatcher.run_registered_tool(reg, "semgrep",
                                       repo_root() / "engine" / "checks" / "CAP-WK-014-express-session-httponly"
                                       / "fixtures" / "positive",
                                       repo_root(), load_limits(), targets=["app.js"])
    line = next(r.getMessage() for r in caplog.records if r.getMessage().startswith("tool failed:"))
    assert "'exit_code': 2" in line and "'core_exit_arg': 9" in line and "core_exit_word': 'signal'" in line
    assert "secret" not in line and "/work/" not in line


def test_the_shape_after_core_exited_with_is_numbers_only() -> None:
    from tracex.intelligence.tools.dispatcher import core_exit_shape

    assert core_exit_shape("x semgrep-core exited with") == {"core_exit_after_len": 0, "core_exit_after_class": 0}
    assert core_exit_shape("semgrep-core exited with: /work/secret.js")["core_exit_after_class"] == 3
    assert core_exit_shape("semgrep-core exited with\nmore") == {"core_exit_after_len": 5, "core_exit_after_class": 2}
    assert core_exit_shape("no phrase") == {} and core_exit_shape(None) == {}
