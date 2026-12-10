"""A coverage record says which config file shaped the check's verdict, or that none did.

The dispatcher resolves a tool's config per check that declares it and refuses rather than falling back to a shared
path. This is the other half of that guarantee: the resolution is written where a reader of a report can see it,
because a digest of a pack cannot be read back into a path. A check ships its own copy, so the map is keyed by check.

NULL means the check's tool reads no config file. It is not "not recorded": a row written before the column existed is
the only other thing NULL can mean, and those rows are not backfilled with a path nobody can prove.
"""
from __future__ import annotations

import json
from pathlib import Path

from tracex.deterministic.catalog import load_registry, record_path
from tracex.modules.ingestion.snapshot import SnapshotFile
from tracex.modules.reviews.coverage import compute_coverage

ROOT = Path(__file__).parents[2]
CAP = json.loads(record_path(ROOT, "CAP-WK-001-express-session").read_text())
FILES = [SnapshotFile("app.js", "0" * 64, 1, "javascript")]
CONFIG = "catalog/checks/CAP-WK-025-aws-access-token/rules/gitleaks.toml"


def test_a_check_whose_tool_runs_with_a_config_carries_its_path() -> None:
    records = compute_coverage({CAP["id"]: CAP}, FILES, {"app.js"}, tool_configs={CAP["id"]: CONFIG})
    assert [r.config_path for r in records] == [CONFIG]


def test_a_check_whose_tool_reads_no_config_carries_none() -> None:
    records = compute_coverage({CAP["id"]: CAP}, FILES, {"app.js"})
    assert [r.config_path for r in records] == [None]
    # A config recorded for another check does not attach to this one by accident.
    records = compute_coverage({CAP["id"]: CAP}, FILES, {"app.js"},
                               tool_configs={"CAP-WK-025-aws-access-token": CONFIG})
    assert [r.config_path for r in records] == [None]


def test_the_path_is_recorded_per_check_and_only_for_the_check_that_shipped_it() -> None:
    """Two checks, one config: the record follows the check that ran under it, not the tool or the run."""
    other = dict(CAP, id="CAP-WK-001-express-session-copy", rule_id=CAP["rule_id"])
    records = compute_coverage({CAP["id"]: CAP, other["id"]: other}, FILES, {"app.js"},
                               tool_configs={CAP["id"]: CONFIG})
    by_id = {r.check_id: r for r in records}
    assert by_id[CAP["id"]].config_path == CONFIG
    assert by_id[other["id"]].config_path is None


def test_a_framework_record_never_carries_a_config() -> None:
    records = compute_coverage({CAP["id"]: CAP}, FILES, {"app.js"}, modules={"koa"},
                               tool_configs={CAP["id"]: CONFIG})
    framework = [r for r in records if r.check_id.startswith("framework:")]
    assert framework and all(r.config_path is None for r in framework)


def test_the_column_exists_and_is_nullable() -> None:
    """A report published before the column existed must still read, so the column cannot be NOT NULL."""
    from tracex.infrastructure.database.schema import coverage_records

    column = coverage_records.c["config_path"]
    assert column.nullable is True
    assert column.type.python_type is str


def test_the_tool_that_ships_a_config_declares_it_and_its_checks_carry_it() -> None:
    """The registry shape the column depends on: a tool names its config, and every check that runs it ships the file.

    The end-to-end case - the resolved path landing on a real run's coverage record - is in
    `backend/tests/test_secrets_checks.py`, which needs the sandbox and the binary.
    """
    reg = load_registry(ROOT)
    with_config = sorted(t["id"] for t in reg.tools.values() if t.get("config_file"))
    # Two tools read a config file, and both take it from the check that runs them: gitleaks its TOML allowlist,
    # trivy its ignore file. A tool that read one from a path inside a pack would not need this, and that is the shape
    # the column exists to make impossible.
    assert with_config == ["gitleaks", "trivy"]
    for tool_id, name in (("gitleaks", "gitleaks.toml"), ("trivy", ".trivyignore")):
        covering = [c for c in reg.capabilities.values() if c["tool_id"] == tool_id]
        assert covering and all(name in c["rules"] for c in covering), tool_id
