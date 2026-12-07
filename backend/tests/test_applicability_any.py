"""The "any" language token: a check that reads every file, planned by a planner that only knew language names.

Both secrets capabilities declare `languages: ["any"]` because a secret can be in any file. Before this token existed
in `file_matches`, a Python file never matched and both checks were recorded skipped on every run: the tool was wired
and never applied.
"""

from __future__ import annotations

from tracex.core.limits import repo_root
from tracex.intelligence.tools.applicability import file_matches
from tracex.intelligence.tools.registry import ANY_LANGUAGE
from tracex.intelligence.tools.registry import load_registry
from tracex.modules.ingestion.snapshot import SnapshotFile


def _file(path: str, language: str | None) -> SnapshotFile:
    return SnapshotFile(path=path, digest="0" * 64, size=1, language=language)


def test_the_records_spell_the_sentinel_the_way_the_registry_declares_it() -> None:
    # One definition, so the token cannot drift between the records, the resolver and the validation.
    reg = load_registry(repo_root())
    for cap in reg.capabilities.values():
        for name in cap["languages"]:
            assert name == ANY_LANGUAGE or name not in (ANY_LANGUAGE.upper(), "ANY", "Any"), cap["id"]


def test_any_matches_every_language_and_a_file_with_no_language() -> None:
    cap = {"languages": [ANY_LANGUAGE], "applicability": {}}
    for f in (_file("app/settings.py", "python"), _file("web/app.tsx", "typescript"),
              _file("Dockerfile", None), _file("notes.txt", "text")):
        assert file_matches(cap, f) is True, f.path


def test_any_still_honours_the_path_exclusions() -> None:
    cap = {"languages": [ANY_LANGUAGE], "applicability": {}}
    assert file_matches(cap, _file("node_modules/left-pad/index.js", "javascript")) is False
    assert file_matches(cap, _file("web/app.min.js", "javascript")) is False


def test_a_language_list_that_names_no_any_does_not_match_a_different_language() -> None:
    cap = {"languages": ["python"], "applicability": {}}
    assert file_matches(cap, _file("app/settings.py", "python")) is True
    assert file_matches(cap, _file("web/app.tsx", "typescript")) is False


def test_the_shipped_secrets_checks_declare_any_and_apply_to_a_python_file() -> None:
    reg = load_registry(repo_root())
    for cap_id in ("CAP-WK-025-aws-access-token", "CAP-WK-025-generic-api-key"):
        cap = reg.capabilities[cap_id]
        assert cap["languages"] == [ANY_LANGUAGE]
        assert file_matches(cap, _file("app/settings.py", "python")) is True
