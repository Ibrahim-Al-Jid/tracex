"""The connection-URI rule (WK-038): what it reads, what it leaves alone, and the config every secrets check ships.

The rule cases run the pinned gitleaks binary over a temporary tree, because the rule is a regex the tool evaluates and a
copy of it in Python would prove nothing about what the tool does. They skip where the binary is absent, like the other
tool cases. The config test needs no binary: it reads the records and the files.
"""
from __future__ import annotations

import json
import subprocess
import tomllib

import pytest

from tests.conftest import TOOL_ROOT
from tests.tool_requirements import tool_reason

from tracex.core.limits import repo_root
from tracex.deterministic.catalog import load_registry

REPO = repo_root()
CAP = REPO / "catalog/checks/CAP-WK-038-connection-uri-password"
CONFIG = CAP / "rules/gitleaks.toml"
needs_gitleaks = pytest.mark.skipif(not (TOOL_ROOT / "bin" / "gitleaks").exists(),
                                    reason=tool_reason("gitleaks"))


def _scan(tree, config: str = str(CONFIG)) -> list[dict]:
    report = tree / "report.json"
    subprocess.run([str(TOOL_ROOT / "bin" / "gitleaks"), "detect", "--source", str(tree), "--config", config,
                    "--report-format", "json", "--report-path", str(report), "--no-git", "--redact",
                    "--exit-code", "0", "--log-level", "error"], check=True, capture_output=True)
    rows = json.loads(report.read_text(encoding="utf-8") or "[]")
    report.unlink()
    return [(row["RuleID"], row["File"].rsplit("/", 1)[-1], row["StartLine"]) for row in rows]


def _tree(tmp_path, **files: str):
    for name, body in files.items():
        (tmp_path / name).write_text(body, encoding="utf-8")
    return tmp_path


@needs_gitleaks
@pytest.mark.parametrize("uri", [
    "postgres://user:S3cr3t-Pg-1@db.internal:5432/app",
    "postgresql://user:S3cr3t-Pg-1@db.internal:5432/app",
    "mysql://user:S3cr3t-My-1@db.internal:3306/app",
    "mariadb://user:S3cr3t-Ma-1@db.internal:3306/app",
    "mongodb://user:S3cr3t-Mo-1@db.internal:27017/app",
    "mongodb+srv://user:S3cr3t-Ms-1@cluster.example.net/app",
    "redis://user:S3cr3t-Rd-1@cache.internal:6379/0",
    "redis://:S3cr3t-Rd-2@cache.internal:6379/0",
    "rediss://user:S3cr3t-Rd-3@cache.internal:6380/0",
    "amqp://user:S3cr3t-Am-1@broker.internal:5672/vhost",
    "amqps://user:S3cr3t-Am-2@broker.internal:5671/vhost",
    "mssql://user:S3cr3t-Ms-2@sql.internal:1433/app",
    "oracle://user:S3cr3t-Or-1@oracle.internal:1521/app",
    "postgres://user:P%40ss%2Fw0rd-2026@db.internal:5432/app",
])
def test_a_scheme_with_a_literal_password_is_reported(tmp_path, uri: str) -> None:
    tree = _tree(tmp_path, **{"settings.py": f'DSN = "{uri}"\n'})
    assert _scan(tree) == [("connection-uri-password", "settings.py", 1)]


@needs_gitleaks
@pytest.mark.parametrize("name,body", [
    (".env", "DATABASE_URL=postgres://app_user:S3cr3t-Env-1@db.internal:5432/app\n"),
    ("application.yml", "spring:\n  datasource:\n    url: mysql://app_user:S3cr3t-Yml-1@db.internal:3306/app\n"),
    ("compose.yaml", "services:\n  db:\n    environment:\n      DATABASE_URL: postgres://app_user:S3cr3t-Cmp-1@db:5432/app\n"),
    ("settings.py", 'DATABASES = {"default": "postgresql://app_user:S3cr3t-Py-1@db.internal:5432/app"}\n'),
    ("config.json", '{"dsn": "mongodb://app_user:S3cr3t-Json-1@db.internal:27017/app"}\n'),
])
def test_the_file_shapes_are_read(tmp_path, name: str, body: str) -> None:
    tree = _tree(tmp_path, **{name: body})
    found = _scan(tree)
    assert len(found) == 1 and found[0][0] == "connection-uri-password" and found[0][1] == name


@needs_gitleaks
@pytest.mark.parametrize("body", [
    'DSN = "postgres://svc_reader@db.internal:5432/app"\n',                       # a user name with no password
    'DSN = "postgres://svc_reader:@db.internal:5432/app"\n',                      # an empty password
    'DSN = "redis://cache.internal:6379/0"\n',                                    # no userinfo at all
    'DSN = "postgres://${DB_USER}:${DB_PASSWORD}@db.internal:5432/app"\n',        # interpolated
    'DSN = f"postgres://{user}:{password}@db.internal:5432/app"\n',               # interpolated by the language
    'DSN = "postgres://USER:PASSWORD@db.internal:5432/app"\n',                    # a documented placeholder
    'DSN = "mysql://user:password@db.internal:3306/app"\n',                       # the same, in lower case
    'DSN = "postgres://user:changeme@db.internal:5432/app"\n',                    # a placeholder word
    'DSN = "postgres://user:xxxxxxxx@db.internal:5432/app"\n',                    # one repeated character
    'DSN = "jdbc:postgresql://db.internal:5432/app?user=u&password=p"\n',         # not a URI with userinfo
    'HOST = "db.internal"\nUSER = "svc_reader"\nPASSWORD = "S3cr3t-Split-1"\n',   # separate fields
])
def test_a_shape_that_is_not_a_literal_password_is_quiet(tmp_path, body: str) -> None:
    assert _scan(_tree(tmp_path, **{"settings.py": body})) == []


@needs_gitleaks
def test_the_fixtures_are_what_the_record_says(tmp_path) -> None:
    assert _scan(CAP / "fixtures/positive") == [("connection-uri-password", ".env", 2)]
    assert _scan(CAP / "fixtures/partial") == [("connection-uri-password", "settings.py", 4)]
    for kind in ("clean", "fixed", "near_miss"):
        assert _scan(CAP / "fixtures" / kind) == [], kind


def test_this_check_ships_its_own_config_and_leaves_the_shared_pack_alone() -> None:
    """This check declares a config of its own, and the copies the other secrets checks ship stay byte-identical.

    The runner refuses a run whose covered checks ship different gitleaks.toml digests, and running one run per distinct
    config is a change on their side. Until it lands the two configs are separate files with separate digests, which is
    what this test holds: this check's copy is not the pack, and the pack is untouched by it.
    """
    reg = load_registry(REPO)
    assert [e for e in reg.errors if e.startswith("CAP-WK-038")] == []
    mine = reg.capabilities["CAP-WK-038-connection-uri-password"]["rules"]["gitleaks.toml"]
    others = sorted(cap_id for cap_id, cap in reg.capabilities.items()
                    if cap["tool_id"] == "gitleaks" and cap_id != "CAP-WK-038-connection-uri-password")
    assert others, "no other secrets check ships a config, so this test would prove nothing"
    pack = {reg.capabilities[cap_id]["rules"]["gitleaks.toml"] for cap_id in others}
    assert len(pack) == 1, {cap_id: reg.capabilities[cap_id]["rules"] for cap_id in others}
    assert mine not in pack
    on_disk = {(REPO / "catalog/checks" / cap_id / "rules/gitleaks.toml").read_text(encoding="utf-8")
               for cap_id in others}
    assert len(on_disk) == 1
    assert (CAP / "rules/gitleaks.toml").read_text(encoding="utf-8") not in on_disk
    # The default ruleset stays on and this check adds the one rule it reads, which is what the record's limitation
    # about other rules' findings describes.
    parsed = tomllib.loads((CAP / "rules/gitleaks.toml").read_text(encoding="utf-8"))
    assert parsed["extend"]["useDefault"] is True
    assert [rule["id"] for rule in parsed["rules"]] == ["connection-uri-password"]


def test_the_rule_is_declared_by_the_tool_and_the_weakness() -> None:
    reg = load_registry(REPO)
    assert reg.tools["gitleaks"]["builtin_rules"]["gitleaks.connection-uri-password"] == "WK-038"
    assert reg.weaknesses["WK-038"]["rule_refs"] == ["gitleaks.connection-uri-password"]
    assert reg.weaknesses["WK-038"]["cwe"] == ["CWE-798"]
    assert reg.capabilities["CAP-WK-038-connection-uri-password"]["evidence_requirements"] == [
        "secret_path_rule_and_line_never_the_value"]
