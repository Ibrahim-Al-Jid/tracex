"""The Dockerfile reader and its two checks (WK-028, WK-029), dockerfile-checks tool version 1.

The reader is standard-library Python that runs in the sandbox, so it is tested here directly, and every fixture tree the
two records declare is read through it, so the records and the code are compared rather than described.

What these cases cannot show is the tool running through the pipeline: the tool has no normalizer under
dispatch/normalizers, which the run side owns, so a run that plans it fails with no_normalizer. Everything here is unit
level, plus the registry reading the records.
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

from tracex.core.limits import repo_root
from tracex.deterministic.catalog import load_registry

REPO = repo_root()
MODULE = REPO / "sandbox/checks/dockerfile_checks.py"
_spec = importlib.util.spec_from_file_location("dockerfile_checks", MODULE)
dc = importlib.util.module_from_spec(_spec)  # type: ignore[arg-type]
_spec.loader.exec_module(dc)  # type: ignore[union-attr]

FIXTURES_028 = REPO / "catalog/checks/CAP-WK-028-dockerfile-remote-add/fixtures"
FIXTURES_029 = REPO / "catalog/checks/CAP-WK-029-dockerfile-download-execute/fixtures"
SHARED_CLEAN = REPO / "catalog/fixtures/clean/dockerfile/Dockerfile"


def _lines(text: str) -> list[int]:
    return [hit["start"] for hit in dc.check_dockerfile_add("Dockerfile", text)]


def _run_lines(text: str) -> list[int]:
    return [hit["start"] for hit in dc.check_dockerfile_run("Dockerfile", text)]


# --- WK-028: a remote ADD ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("source", [
    "https://example.com/app.tar.gz", "http://example.com/app.tar.gz", "ftp://example.com/app.tar.gz",
    "git@github.com:example/repo.git", "git://example.com/repo.git", "ssh://git@example.com/repo.git",
    "https://example.com/release.zip", "https://example.com/archive.tar.xz", "https://example.com/x.tar.zst",
])
def test_a_remote_source_is_reported(source: str) -> None:
    assert _lines(f"FROM python:3.12-slim\nADD {source} /app/\n") == [2]


@pytest.mark.parametrize("source", [
    "app.tar.gz", "./src", "../vendor/x.tgz", "config.yaml", "vendor/tool.tgz", "$SOURCE", "${SOURCE}",
])
def test_a_local_or_variable_source_is_quiet(source: str) -> None:
    assert _lines(f"FROM python:3.12-slim\nADD {source} /app/\n") == []


@pytest.mark.parametrize("instruction", ["ADD", "add", "Add", "aDd"])
def test_the_keyword_is_matched_in_any_case(instruction: str) -> None:
    assert _lines(f"FROM python:3.12-slim\n{instruction} https://example.com/app.tar.gz /app/\n") == [2]


@pytest.mark.parametrize("flags", [
    "--chown=1000:1000", "--chmod=755", "--link", "--checksum=sha256:" + "0" * 64, "--keep-git-dir=true",
    "--exclude=*.log", "--chown=1000:1000 --chmod=755 --link",
])
def test_a_flag_before_the_source_does_not_hide_it(flags: str) -> None:
    assert _lines(f"FROM python:3.12-slim\nADD {flags} https://example.com/app.tar.gz /app/\n") == [2]


def test_a_continuation_is_one_instruction_reported_at_its_first_line() -> None:
    text = ('FROM python:3.12-slim\n'
            'ADD --chmod=755 \\\n'
            '    https://example.com/archive.tar.xz \\\n'
            '    /opt/archive/\n'
            'RUN echo done\n')
    assert _lines(text) == [2]


def test_a_commented_out_instruction_is_a_comment() -> None:
    text = ('FROM python:3.12-slim\n'
            '# ADD https://example.com/app.tar.gz /app/\n'
            '  # ADD git@github.com:example/repo.git /src\n'
            'RUN echo done\n')
    assert _lines(text) == []


def test_a_download_only_run_is_not_this_check() -> None:
    assert _lines('FROM python:3.12-slim\nRUN curl -fsSL -o /tmp/x https://example.com/x\n') == []


def test_two_remote_sources_in_one_instruction_are_one_finding() -> None:
    text = "FROM python:3.12-slim\nADD https://example.com/a.tar.gz https://example.com/b.tar.gz /app/\n"
    assert _lines(text) == [2]


def test_the_json_array_form_is_not_read() -> None:
    assert _lines('FROM python:3.12-slim\nADD ["https://example.com/a.tar.gz", "/app/"]\n') == []


def test_the_rule_id_is_the_one_the_tool_record_declares() -> None:
    found = dc.check_dockerfile_add("Dockerfile", "FROM x\nADD https://example.com/a.tar.gz /app/\n")
    assert [hit["check_id"] for hit in found] == ["df.dockerfile.remote-add"]


def test_the_positive_fixture_reports_every_remote_instruction_it_holds() -> None:
    text = (FIXTURES_028 / "positive/Dockerfile").read_text(encoding="utf-8")
    assert _lines(text) == [11, 14, 17, 20, 23]


def test_the_near_miss_and_fixed_fixtures_are_quiet() -> None:
    for kind in ("near_miss", "fixed"):
        assert _lines((FIXTURES_028 / kind / "Dockerfile").read_text(encoding="utf-8")) == [], kind


# --- WK-029: a build step that downloads and executes --------------------------------------------------------------

@pytest.mark.parametrize("command", [
    "curl -fsSL https://example.com/install.sh | bash",
    "curl -sSfL https://example.com/install.sh | sh",
    "wget -qO- https://example.com/setup.py | python3",
    "curl -fsSL https://example.com/x.js | node",
    'sh -c "$(curl -fsSL https://example.com/install.sh)"',
    'bash -c "$(wget -qO- https://example.com/install.sh)"',
    "bash <(curl -fsSL https://example.com/install.sh)",
    "curl -fsSL -o /tmp/install.sh https://example.com/install.sh && chmod +x /tmp/install.sh && /tmp/install.sh",
    "wget -q -O /tmp/install.sh https://example.com/install.sh && sh /tmp/install.sh",
    "curl -fsSLO https://example.com/i.sh && ./i.sh",
    "curl -fsSL https://example.com/i.sh -o i.sh && sh i.sh",
    "curl -fsSL -o ./i.sh https://example.com/i.sh && bash i.sh",
    "wget -qO i.sh https://example.com/i.sh && ./i.sh",
])
def test_a_download_that_is_executed_is_reported(command: str) -> None:
    assert _run_lines(f"FROM python:3.12-slim\nRUN {command}\n") == [2]


@pytest.mark.parametrize("command", [
    "curl -fsSL -o /tmp/app.tar.gz https://example.com/app.tar.gz",
    "wget -q -O /tmp/note.txt https://example.com/note.txt",
    "curl -fsSL https://example.com/app.tar.gz | tar -xz -C /opt",
    "curl -fsSL https://example.com/app.tar.gz | unzip -d /opt -",
    "curl -fsSL https://example.com/app.tar.gz | sha256sum -c -",
    "curl -fsSL -o /tmp/app.tar.gz https://example.com/app.tar.gz && tar -xzf /tmp/app.tar.gz -C /opt",
    "curl -fsSL -o /tmp/note.txt https://example.com/note.txt && cat /tmp/note.txt",
    "curl -fsSLO https://example.com/app.tar.gz && tar -xzf app.tar.gz -C /opt",
    "curl -fsSLO https://example.com/i.sh",
    "curl -fsSL -o ./i.sh https://example.com/i.sh && cat i.sh",
    "python3 -m pip install requests",
    "echo https://example.com/install.sh",
])
def test_a_download_that_is_not_executed_is_quiet(command: str) -> None:
    assert _run_lines(f"FROM python:3.12-slim\nRUN {command}\n") == []


def test_a_checksum_verification_of_the_file_gates_the_execution() -> None:
    command = ('curl -fsSL -o /tmp/install.sh https://example.com/install.sh '
               '&& echo "' + "9f" * 32 + '  /tmp/install.sh" | sha256sum -c - '
               '&& chmod +x /tmp/install.sh && /tmp/install.sh')
    assert _run_lines(f"FROM python:3.12-slim\nRUN {command}\n") == []


def test_a_verification_that_runs_after_the_execution_gates_nothing() -> None:
    command = ('curl -fsSL -o /tmp/install.sh https://example.com/install.sh '
               '&& chmod +x /tmp/install.sh && /tmp/install.sh '
               '&& echo "' + "9f" * 32 + '  /tmp/install.sh" | sha256sum -c -')
    assert _run_lines(f"FROM python:3.12-slim\nRUN {command}\n") == [2]


def test_a_checksum_of_another_file_gates_nothing() -> None:
    command = ('curl -fsSL -o /tmp/install.sh https://example.com/install.sh '
               '&& echo "' + "9f" * 32 + '  /tmp/other.sh" | sha256sum -c - '
               '&& chmod +x /tmp/install.sh && /tmp/install.sh')
    assert _run_lines(f"FROM python:3.12-slim\nRUN {command}\n") == [2]


def test_a_download_and_an_execution_in_separate_instructions_are_not_connected() -> None:
    text = ("FROM python:3.12-slim\n"
            "RUN curl -fsSL -o /tmp/install.sh https://example.com/install.sh\n"
            "RUN chmod +x /tmp/install.sh && /tmp/install.sh\n")
    assert _run_lines(text) == []


def test_a_continuation_is_one_instruction_reported_at_its_first_line_for_run() -> None:
    text = ("FROM python:3.12-slim\n"
            "RUN curl -fsSL -o /tmp/install.sh https://example.com/install.sh \\\n"
            "    && chmod +x /tmp/install.sh \\\n"
            "    && /tmp/install.sh\n")
    assert _run_lines(text) == [2]


def test_the_rule_id_is_the_one_the_tool_record_declares_for_run() -> None:
    found = dc.check_dockerfile_run("Dockerfile", "FROM x\nRUN curl -fsSL https://example.com/i.sh | sh\n")
    assert [hit["check_id"] for hit in found] == ["df.dockerfile.fetch-and-execute"]


def test_the_029_fixtures_are_what_the_record_says() -> None:
    assert _run_lines((FIXTURES_029 / "positive/Dockerfile").read_text(encoding="utf-8")) == [9, 12, 15, 20, 23]
    for kind in ("near_miss", "fixed"):
        assert _run_lines((FIXTURES_029 / kind / "Dockerfile").read_text(encoding="utf-8")) == [], kind


# --- the shared clean tree, and the record ------------------------------------------------------------------------

def test_the_shared_clean_dockerfile_is_quiet_for_both_checks() -> None:
    """The clean fixture both records point at: no copy in either folder, and neither rule fires on it."""
    text = SHARED_CLEAN.read_text(encoding="utf-8")
    assert _lines(text) == []
    assert _run_lines(text) == []


def test_the_tool_runs_as_a_script_and_writes_the_documented_shape(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "Dockerfile").write_text(
        "FROM python:3.12-slim\n"
        "ADD https://example.com/app.tar.gz /app/\n"
        "RUN curl -fsSL https://example.com/install.sh | sh\n", encoding="utf-8")
    (tmp_path / "src" / "notes.txt").write_text("ADD https://example.com/not-read /app/\n", encoding="utf-8")
    dest = tmp_path / "out.json"
    assert subprocess.run([sys.executable, str(MODULE), str(tmp_path / "src"), str(dest)]).returncode == 0
    report = json.loads(dest.read_text(encoding="utf-8"))
    assert sorted(report) == ["parse_errors", "results", "scanned"]
    assert report["scanned"] == ["Dockerfile"]
    assert [(r["check_id"], r["path"], r["start"], r["end"]) for r in report["results"]] == [
        ("df.dockerfile.remote-add", "Dockerfile", 2, 2),
        ("df.dockerfile.fetch-and-execute", "Dockerfile", 3, 3),
    ]
    assert report["parse_errors"] == []


def test_the_tool_record_declares_the_module_and_both_rules() -> None:
    reg = load_registry(REPO)
    assert reg.errors == [], reg.errors
    tool = reg.tools["dockerfile-checks"]
    assert tool["version"] == "1"
    assert tool["builtin_rules"] == {"df.dockerfile.remote-add": "WK-028",
                                     "df.dockerfile.fetch-and-execute": "WK-029"}
    assert tool["derive_ro_binds"] == "sandbox/checks/dockerfile_checks.py"
    assert tool["extra_ro_binds"] == [["sandbox/checks/dockerfile_checks.py", "/work/checks/dockerfile_checks.py"]]
    assert tool["output_file"] == "dockerfile-checks.json"
    assert tool["argv"][1] == "/work/checks/dockerfile_checks.py"


@pytest.mark.parametrize("cap_id,wid,rule", [
    ("CAP-WK-028-dockerfile-remote-add", "WK-028", "df.dockerfile.remote-add"),
    ("CAP-WK-029-dockerfile-download-execute", "WK-029", "df.dockerfile.fetch-and-execute"),
])
def test_the_two_records_match_the_tool_and_the_schema(cap_id: str, wid: str, rule: str) -> None:
    reg = load_registry(REPO)
    cap = reg.capabilities[cap_id]
    assert cap["tool_id"] == "dockerfile-checks" and cap["tool_version"] == "1"
    assert cap["rule_id"] == rule and cap["weakness_id"] == wid
    assert cap["languages"] == ["dockerfile"]
    assert cap["applicability"]["requires_any_file_named"] == ["Dockerfile"]
    assert sorted(cap["fixtures"]) == ["clean", "fixed", "near_miss", "positive"]
    assert cap["fixtures"]["clean"] == "catalog/fixtures/clean/dockerfile"
    folder = REPO / "catalog/checks" / cap_id
    assert not (folder / "rules").exists(), "a built-in rule has no rule file"
    assert not (folder / "fixtures" / "clean").exists(), "the clean tree is the shared one, not a copy"
    assert reg.weaknesses[wid]["rule_refs"] == [rule]
    assert reg.weaknesses[wid]["capability_refs"] == [cap_id]
