"""The pinned scanners, dispatched over the trees the catalogue already ships (IMP-14).

A version string in a record is not evidence that a binary ran. These cases start the pinned binary through the real
sandbox runner and read what it reported the way the pipeline reads it: the rule a finding maps to, the file and line it
names, the config the run was given, and silence on the tree that is written to be clean for the same check.

The trees are the capability fixtures, reused rather than restated here, so this file adds no synthetic material of its
own and nothing in it has to be kept in step with a fixture by hand.

A binary that is absent is a failure here, never a skip. A skipped case reads as a passing one in a green run, and
`docs/records/ci-failures/2026-12-07-tool-tests-that-never-ran.md` is this repository's own record of what that cost. The
rule below is what keeps this file from repeating it, and `test_a_missing_binary_fails_with_the_reason` holds the rule
itself, so the failure is tested rather than only intended.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

import pytest
from tests.tool_requirements import DEFAULT_TOOL_ROOT, tool_reason

from tracex.core.limits import load_limits, repo_root
from tracex.deterministic.catalog import load_registry
from tracex.deterministic.dispatch.runner import ToolResult, run_registered_tool
from tracex.deterministic.plan import assemble_rule_dir

ROOT = repo_root()
#: Where the analyzer binaries are installed, read from the same variable the application reads.
TOOL_ROOT = Path(os.environ.get("TRACEX_ANALYZER_TOOL_ROOT", str(DEFAULT_TOOL_ROOT)))

#: The two capabilities whose trees these cases run over: one per scanner, both already in the catalogue.
SECRETS_CHECK = "CAP-WK-025-aws-access-token"
DOCKERFILE_CHECK = "CAP-WK-030-dockerfile-do-not-pass-secrets"


def _require(tool_id: str, root: Path | None = None) -> None:
    """Fail, naming what is missing, when the pinned binary or the sandbox this case needs is not on this host.

    The reason comes from `tests/tool_requirements.py`, the same helper every other test that needs an analyzer uses, so
    the message names the one thing that is absent and the command that installs it. It is raised as a failure and not
    as a skip on purpose: a case that cannot run has to be visible as a case that did not run.

    The helper answers whether the file is there. This answers whether the runner will be able to start it: it resolves
    the tool through the pinned root's own bin directory, so a file that exists but carries no executable permission is
    caught here, with the tool and the root named, instead of inside the run as an unrelated failure.
    """
    tool_root = root if root is not None else TOOL_ROOT
    reason = tool_reason(tool_id, bubblewrap=True, root=tool_root)
    if reason:
        pytest.fail(f"this regression dispatches the pinned {tool_id} binary and cannot run: {reason}")
    if shutil.which(tool_id, path=str(tool_root / "bin")) is None:
        pytest.fail(f"this regression dispatches the pinned {tool_id} binary and cannot run: "
                    f"{tool_root / 'bin' / tool_id} is not an executable file")


def _copy_tree(source: Path, dest: Path) -> Path:
    """One fixture tree under a scratch directory, as the snapshot the dispatcher is pointed at."""
    assert source.is_dir(), f"the fixture tree this case runs over is missing: {source}"
    for path in sorted(source.rglob("*")):
        if path.is_file():
            target = dest / path.relative_to(source)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
    return dest


def _dispatch(tool_id: str, check_id: str, kind: str) -> ToolResult:
    """Run one pinned tool over one of a capability's trees, with that check's own config, as the pipeline does."""
    reg = load_registry(ROOT)
    _require(tool_id)
    with tempfile.TemporaryDirectory(prefix="tx-regression-") as scratch:
        work = Path(scratch)
        snapshot = _copy_tree(ROOT / "catalog" / "checks" / check_id / "fixtures" / kind, work / "src")
        rules = assemble_rule_dir(reg, [check_id], work / "rules", repo=ROOT)
        return run_registered_tool(reg, tool_id, snapshot, TOOL_ROOT, load_limits(), repo=ROOT,
                                   rules_dir=rules, checks=[check_id])


def test_a_missing_binary_fails_with_the_reason(tmp_path: Path) -> None:
    """The failure mode itself: an absent binary is a failure that names it, and it is never a skip.

    The requirement is checked with the tool root pointed at an empty directory, so this case needs no binary of its own
    and holds the rule whether or not the analyzers are installed.
    """
    with pytest.raises(pytest.fail.Exception) as raised:
        _require("trivy", root=tmp_path)
    assert not isinstance(raised.value, pytest.skip.Exception)
    assert str(tmp_path) in str(raised.value)
    # A root that exists but holds no binary names the binary alone, so the message is the fact and not a guess.
    (tmp_path / "bin").mkdir()
    with pytest.raises(pytest.fail.Exception) as raised_again:
        _require("trivy", root=tmp_path)
    assert "trivy is not in" in str(raised_again.value)
    # A file that is there and cannot be executed is the case the helper's existence check cannot see, and the one the
    # run would otherwise fail on for a reason that names nothing.
    (tmp_path / "bin" / "trivy").write_text("", encoding="utf-8")
    with pytest.raises(pytest.fail.Exception) as raised_unusable:
        _require("trivy", root=tmp_path)
    assert "trivy" in str(raised_unusable.value) and str(tmp_path) in str(raised_unusable.value)
    assert "is not an executable file" in str(raised_unusable.value)


def test_the_pinned_secrets_scanner_finds_the_finding_in_its_positive_tree() -> None:
    """The binary the record pins reports the rule the capability ships, at the path and line a reader would open."""
    reg = load_registry(ROOT)
    result = _dispatch("gitleaks", SECRETS_CHECK, "positive")
    cap = reg.capabilities[SECRETS_CHECK]
    assert result.tool_version == reg.tools["gitleaks"]["version"]
    assert [observation["rule_id"] for observation in result.observations] == [cap["rule_id"]]
    found = result.observations[0]
    assert found["locator"]["path"] == "settings.py"
    assert found["locator"]["start_line"] == 5 and found["locator"]["end_line"] == 5
    # The finding names where and which rule, and carries no content from the file it matched.
    assert found["payload"] == {}
    # The tool reports what it found and not what it read: None, not an empty list, which would claim it read nothing.
    assert result.scanned_paths is None
    # The config the sandbox bound is the check's own copy, resolved from the record that ships it.
    assert result.config_path == f"catalog/checks/{SECRETS_CHECK}/rules/gitleaks.toml"


def test_the_pinned_secrets_scanner_is_quiet_on_its_clean_tree() -> None:
    """The quiet control for the same capability: the binary runs, completes, and reports nothing."""
    result = _dispatch("gitleaks", SECRETS_CHECK, "clean")
    assert result.status == "ok"
    assert result.observations == []


def test_the_pinned_misconfiguration_scanner_maps_the_finding_in_its_positive_tree() -> None:
    """The upstream check id reaches the capability's rule id, with the line the check read."""
    reg = load_registry(ROOT)
    result = _dispatch("trivy", DOCKERFILE_CHECK, "positive")
    cap = reg.capabilities[DOCKERFILE_CHECK]
    assert result.tool_version == reg.tools["trivy"]["version"]
    # The upstream id is what the tool names and the rule id is what the capability ships: both have to appear, because
    # the mapping between them is the thing a version change can break.
    assert cap["trivy_check_id"] in result.checks_seen
    mine = [observation for observation in result.observations if observation["rule_id"] == cap["rule_id"]]
    assert mine, [observation["rule_id"] for observation in result.observations]
    assert mine[0]["locator"]["path"] == "Dockerfile"
    assert mine[0]["locator"]["start_line"] == 2 and mine[0]["locator"]["end_line"] == 2
    assert mine[0]["payload"]["check"] == cap["trivy_check_id"]
    assert result.config_path == f"catalog/checks/{DOCKERFILE_CHECK}/rules/.trivyignore"


def test_the_pinned_misconfiguration_scanner_is_quiet_on_the_corrected_tree() -> None:
    """The quiet control: on the tree carrying the corrected form, the capability's rule is not reported."""
    reg = load_registry(ROOT)
    result = _dispatch("trivy", DOCKERFILE_CHECK, "fixed")
    assert result.status == "ok"
    assert [observation for observation in result.observations
            if observation["rule_id"] == reg.capabilities[DOCKERFILE_CHECK]["rule_id"]] == []
