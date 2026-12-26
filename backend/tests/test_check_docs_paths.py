"""scripts/check_docs_paths.py fails on a document that names a repository path that does not exist.

The check is the guard every later move relies on, so it is tested both ways: it must fail on a broken path, and it must
pass on this tree as it stands. The cases below are the ones that decide whether the check survives contact with the
docs: a root path, the `tests/` shorthand, a package-relative path, a route, a placeholder, a fenced example, a link,
and a document that records what happened.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("check_docs_paths", ROOT / "scripts" / "check_docs_paths.py")
assert spec and spec.loader
docs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(docs)


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    """A small tree with one document in it, and the folders the document is allowed to name."""
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "adr").mkdir()
    (tmp_path / "docs" / "adr" / "README.md").write_text("# decisions\n")
    (tmp_path / "backend" / "tests").mkdir(parents=True)
    (tmp_path / "backend" / "tests" / "test_api_flow.py").write_text("")
    (tmp_path / "catalog").mkdir()
    (tmp_path / "catalog" / "tools").mkdir()
    return tmp_path


def write(tree: Path, name: str, body: str) -> Path:
    path = tree / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body)
    return path


def run(tree: Path) -> int:
    return docs.main(["--root", str(tree)])


def test_a_named_path_that_exists_passes(tree: Path) -> None:
    write(tree, "docs/README.md", "The decisions are in `docs/adr/README.md` and the tools in `catalog/tools`.\n")
    assert run(tree) == 0


def test_a_named_path_that_does_not_exist_fails(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # `rules/configuration` is a made-up path, not one this repository ever had: it starts at a root the check reads
    # (`rules` is one of them), and the rule-pack folder it names went with the pack layout. It stays on the document's
    # third line, one line of prose above it, because the assertion below reports that line number.
    write(tree, "docs/README.md", "The decisions are in `docs/adr/README.md`.\n\nThe rules live in `rules/configuration`.\n")
    assert run(tree) == 1
    out = capsys.readouterr().out
    assert "docs/README.md:3: rules/configuration" in out
    assert "1 stale reference(s) in 1 file(s)" in out


def test_a_bare_prose_document_path_must_exist(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # A page that tells the reader where to look next names a document whether or not it put backticks around it. The
    # reference this rule was added for was exactly that: prose pointing at a document that did not exist, which the
    # link rule and the code-span rule could not see.
    write(tree, "docs/README.md", "The decisions are in `docs/adr/README.md`.\n\nThe verification is in docs/foundation/docker.md.\n")
    assert run(tree) == 1
    out = capsys.readouterr().out
    assert "docs/README.md:3: docs/foundation/docker.md" in out


def test_a_bare_prose_document_path_that_exists_passes(tree: Path) -> None:
    write(tree, "docs/foundation/known-gaps.md", "# gaps\n")
    write(tree, "docs/README.md", "The verification is in docs/foundation/known-gaps.md.\n")
    assert run(tree) == 0


def test_a_folder_or_a_module_named_in_prose_is_not_read(tree: Path) -> None:
    # Only a document path ending in .md is read this way. A sentence about a folder, a module or a script is not a
    # claim that a file exists, and a check that treated it as one would be switched off within a week.
    write(tree, "docs/README.md", "Everything under docs/ is a claim, the engine folder too, and scripts/image_scan.sh runs the scan.\n")
    assert run(tree) == 0

def test_a_root_that_no_longer_exists_still_fails(tree: Path) -> None:
    """`apps` stays a root after the rename to `frontend`, so a document left pointing at it fails."""
    (tree / "frontend").mkdir()
    write(tree, "docs/README.md", "The screens are in `frontend/src`, the old ones in `apps/web/src`.\n")
    assert run(tree) == 1


def test_the_tests_shorthand_resolves_under_backend(tree: Path) -> None:
    write(tree, "docs/README.md", "Covered by `tests/test_api_flow.py` and `tests/test_api_flow.py::test_a_scan`.\n")
    assert run(tree) == 0


def test_a_package_relative_path_a_route_and_a_model_id_are_not_read(tree: Path) -> None:
    write(tree, "docs/README.md",
          "`modules/reviews/pipeline.py`, `/v1/projects`, `/auth/login` and `openai/gpt-5.4-mini` are not claims about "
          "this tree.\n")
    assert run(tree) == 0


def test_a_placeholder_is_not_a_path(tree: Path) -> None:
    write(tree, "docs/README.md",
          "`rules/<slug>.yml`, `fixtures/{id}/positive.json`, `backend/tests/*.py` and `docs/...` are templates.\n")
    assert run(tree) == 0


def test_a_document_named_in_a_source_comment_must_exist(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A comment names the layout like a document does: six headers cited a deleted document and nothing read them."""
    write(tree, "backend/src/app.py", '"""App."""\n# The slice is described in docs/adr/README.md.\n')
    assert run(tree) == 0
    write(tree, "backend/src/app.py", '"""App."""\n# The slice is described in docs/foundation/phase-boundary.md.\n')
    assert run(tree) == 1
    assert "docs/foundation/phase-boundary.md" in capsys.readouterr().out


def test_a_document_named_in_a_source_docstring_must_exist(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write(tree, "backend/src/app.py", '"""The record is docs/records/live-runs/gone.md."""\n')
    assert run(tree) == 1
    assert "docs/records/live-runs/gone.md" in capsys.readouterr().out


def test_a_source_file_name_a_url_and_a_placeholder_are_not_read(tree: Path) -> None:
    """A command example, a link and a template are not claims about this tree, and reading them fails on correct files."""
    write(tree, "backend/src/app.py",
          '"""Run `python scripts/corpus_near_miss.py` and see https://example.test/docs/none.md."""\n'
          "# catalog/checks/<id>/check.json is the record.\n")
    assert run(tree) == 0


def test_a_marker_in_a_module_docstring_exempts_its_comments(tree: Path) -> None:
    write(tree, "backend/src/app.py",
          '"""Examples of stale references: docs/foundation/docker.md.\n\ndocs-paths: historical\n"""\n')
    assert run(tree) == 0


def test_a_fenced_example_is_not_read(tree: Path) -> None:
    write(tree, "docs/README.md", "```\ntracex/\n├─ rules/\n└─ apps/web\n```\n\nAnd `docs/adr/README.md` above it.\n")
    assert run(tree) == 0


def test_a_relative_link_must_resolve(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write(tree, "docs/adr/README.md", "See [the map](../README.md) and [the plan](../plans/r1.md).\n")
    write(tree, "docs/README.md", "# map\n")
    assert run(tree) == 1
    out = capsys.readouterr().out
    assert "../plans/r1.md" in out
    assert "../README.md" not in out


def test_an_external_link_is_ignored(tree: Path) -> None:
    write(tree, "docs/README.md", "[GitHub](https://github.com/Ibrahim-Al-Jid/tracex) and [mail](mailto:a@b.test).\n")
    assert run(tree) == 0


def test_a_historical_record_keeps_its_paths_but_not_its_links(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write(tree, "CHANGELOG.md",
          "<!-- docs-paths: historical -->\n# Changelog\n\n- Deleted `rules/configuration` and `apps/web`.\n")
    assert run(tree) == 0
    write(tree, "CHANGELOG.md",
          "<!-- docs-paths: historical -->\n# Changelog\n\n- Moved to [the map](docs/missing.md).\n")
    assert run(tree) == 1
    assert "docs/missing.md" in capsys.readouterr().out


def test_a_marked_paragraph_keeps_its_paths_but_not_its_links(tree: Path,
                                                             capsys: pytest.CaptureFixture[str]) -> None:
    write(tree, "docs/page.md",
          "# A living page\n\nIt does a thing.\n\n<!-- docs-paths: historical -->\n"
          "This page folds `docs/gone/` into one document.\n")
    assert run(tree) == 0
    write(tree, "docs/page.md",
          "# A living page\n\nIt does a thing.\n\n<!-- docs-paths: historical -->\n"
          "This page folds `docs/gone/` into [the map](docs/missing.md).\n")
    assert run(tree) == 1
    assert "docs/missing.md" in capsys.readouterr().out


def test_a_marked_paragraph_does_not_exempt_the_next_one(tree: Path) -> None:
    write(tree, "docs/page.md",
          "# A living page\n\nIt does a thing.\n\n<!-- docs-paths: historical -->\n"
          "This page folds `docs/gone/`.\n\nWhat it holds now is `docs/also-gone/`.\n")
    assert run(tree) == 1


def test_a_page_that_only_mentions_the_marker_in_prose_is_not_a_record(tree: Path) -> None:
    """A page explaining the exemption is not exempt: the phrase in a sentence exempted the whole page, code spans and all."""
    write(tree, "docs/page.md",
          "# How the guard works\n\nA record opens with `<!-- docs-paths: historical -->` so its code spans are skipped.\n"
          "\nWhat it holds now is `docs/gone/`.\n")
    assert run(tree) == 1


def test_a_record_that_says_where_it_ends_has_its_later_paths_read(tree: Path,
                                                                  capsys: pytest.CaptureFixture[str]) -> None:
    """A record can grow a section about this tree: past the marker it closes, its code spans are claims again."""
    write(tree, "CHANGELOG.md",
          "<!-- docs-paths: historical -->\n# Changelog\n\n- Deleted `rules/configuration`.\n"
          "\n<!-- docs-paths: current -->\n\n## What this tree holds\n\nThe rules live in `rules/configuration`.\n")
    assert run(tree) == 1
    assert "CHANGELOG.md:10: rules/configuration" in capsys.readouterr().out
    write(tree, "CHANGELOG.md",
          "<!-- docs-paths: historical -->\n# Changelog\n\n- Deleted `rules/configuration`.\n"
          "\n<!-- docs-paths: current -->\n\n## What this tree holds\n\nThe decisions are in `docs/adr/README.md`.\n")
    assert run(tree) == 0


def test_the_summary_counts_the_records_that_say_where_they_end(tree: Path,
                                                               capsys: pytest.CaptureFixture[str]) -> None:
    write(tree, "CHANGELOG.md",
          "<!-- docs-paths: historical -->\n# Changelog\n\n- Deleted `rules/configuration`.\n"
          "\n<!-- docs-paths: current -->\n\nNothing here names a deleted path.\n")
    write(tree, "HISTORY.md", "<!-- docs-paths: historical -->\n# History\n\n- Deleted `apps/web`.\n")
    assert run(tree) == 0
    out = capsys.readouterr().out
    assert "2 historical record(s) exempt, 1 of them saying where the record ends" in out


def test_a_design_chapter_names_the_intended_layout(tree: Path) -> None:
    """A chapter's code spans are claims about this tree now: the exemption let a deleted test file sit in one."""
    write(tree, "TraceX_Blueprint/02-architecture.md", "The layout is `catalog/tools/` and `backend/tests/`.\n")
    assert run(tree) == 0


def test_a_design_chapter_naming_a_path_that_does_not_exist_fails(tree: Path) -> None:
    """The two paths the audit found in the chapters: a test file that was renamed and a document that never existed."""
    write(tree, "docs/blueprint/04-detection.md",
          "The sandbox is proved by `backend/tests/test_isolation_suite.py`.\n")
    assert run(tree) == 1
    write(tree, "docs/blueprint/04-detection.md", "The scan is documented in `image-scan.md`.\n")
    assert run(tree) == 1
    write(tree, "docs/blueprint/04-detection.md", "The sandbox is proved by `sandbox/tests/test_isolation.py`.\n")
    write(tree, "sandbox/tests/test_isolation.py", "")
    assert run(tree) == 0


def test_a_document_with_no_line_in_the_map_fails(tree: Path) -> None:
    """The map says it is every document in the folder, one line each; a page added without one was invisible."""
    write(tree, "docs/README.md", "- [a page](page.md)\n")
    write(tree, "docs/page.md", "A page.\n")
    assert docs.map_problems(tree) == []
    write(tree, "docs/unlisted.md", "A page nobody linked.\n")
    assert [p.reference for p in docs.map_problems(tree)] == ["docs/unlisted.md"]


def test_a_record_and_a_decision_are_covered_by_their_folder(tree: Path) -> None:
    """The two growing collections are listed by directory, which is what the map itself does."""
    write(tree, "docs/README.md", "- [records](records/)\n- [adr](adr/README.md)\n")
    assert docs.map_problems(tree) == []
    write(tree, "docs/records/2026-01-01-a-run.md", "A dated record.\n")
    write(tree, "docs/adr/README.md", "- [001 a decision](001-a-decision.md)\n")
    write(tree, "docs/adr/001-a-decision.md", "A decision.\n")
    assert run(tree) == 0


def test_a_line_number_or_a_pytest_id_does_not_hide_a_stale_path(tree: Path) -> None:
    write(tree, "docs/README.md", "`docs/adr/README.md:12` and `docs/adr/README.md::test_x` are fine; "
                                 "`docs/gone.md:12` is not.\n")
    assert run(tree) == 1


def test_this_tree_passes(capsys: pytest.CaptureFixture[str]) -> None:
    """Done means: the check fails on a deliberately broken path and passes on main."""
    assert docs.main([]) == 0
    out = capsys.readouterr().out
    assert "every repository path they name exists" in out
    # A deleted region takes its blocks with it and the check goes quiet rather than failing, so a tree that compares
    # nothing is caught here: the region closing and holding a block is checked in the tree, not only in a fixture.
    assert "record blocks compared: 0" not in out


def _repo(root: Path) -> Path:
    """A real git repository: the guard asks git what is tracked, so a test of that answer needs one."""
    import subprocess

    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.email", "t@example.test"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=root, check=True)
    return root


def _track(root: Path, *names: str) -> None:
    import subprocess

    subprocess.run(["git", "add", "--", *names], cwd=root, check=True)


def test_a_git_ignored_file_does_not_count_as_a_document(tmp_path: Path) -> None:
    """A cache the suite writes is not in the repository, so it cannot move the count."""
    root = _repo(tmp_path)
    write(root, ".gitignore", ".pytest_cache/\n")
    write(root, "docs/readme.md", "# docs\n")
    write(root, ".pytest_cache/README.md", "# pytest cache\n")
    _track(root, ".gitignore", "docs/readme.md")
    assert [p.relative_to(root).as_posix() for p in docs.markdown_files(root)] == ["docs/readme.md"]


def test_a_tracked_file_under_github_counts_as_a_document(tmp_path: Path) -> None:
    """Skipping dot-directories would have hidden these, and a contributor follows them."""
    root = _repo(tmp_path)
    write(root, ".github/ISSUE_TEMPLATE/bug.md", "# bug\n")
    write(root, ".github/pull_request_template.md", "# pr\n")
    _track(root, ".github")
    names = [p.relative_to(root).as_posix() for p in docs.markdown_files(root)]
    assert names == [".github/ISSUE_TEMPLATE/bug.md", ".github/pull_request_template.md"]


RECORD = {"id": "CAP-WK-999-example", "version": "1", "limitations": ["one"]}


def record_doc(tree: Path, shown: str, record: dict | None = None) -> Path:
    """A document whose current-record region shows one check, and the record it claims to show."""
    write(tree, "catalog/checks/CAP-WK-999-example/check.json",
          json.dumps(record if record is not None else RECORD, indent=2) + "\n")
    return write(tree, "docs/security.md",
                 "<!-- record-blocks: current -->\n\n### CAP-WK-999-example\n\n```json\n" + shown + "\n```\n\n"
                 "<!-- /record-blocks: current -->\n")


def test_a_record_block_that_matches_the_record_passes(tree: Path) -> None:
    record_doc(tree, json.dumps(RECORD, indent=2))
    assert run(tree) == 0


def test_a_record_block_missing_a_field_fails(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    record_doc(tree, json.dumps({"id": "CAP-WK-999-example", "version": "1"}, indent=2))
    assert run(tree) == 1
    assert "omits 'limitations'" in capsys.readouterr().out


def test_a_record_block_with_a_different_value_fails(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    record_doc(tree, json.dumps({"id": "CAP-WK-999-example", "version": "2", "limitations": ["one"]}, indent=2))
    assert run(tree) == 1
    assert "'version' differs from the record" in capsys.readouterr().out


def test_a_record_block_with_a_field_the_record_does_not_have_fails(tree: Path,
                                                                    capsys: pytest.CaptureFixture[str]) -> None:
    shown = dict(RECORD, rule_pack="secrets")
    record_doc(tree, json.dumps(shown, indent=2))
    assert run(tree) == 1
    assert "shows 'rule_pack', which the record does not have" in capsys.readouterr().out


def test_a_block_outside_the_region_is_not_read_as_the_record(tree: Path) -> None:
    write(tree, "catalog/checks/CAP-WK-999-example/check.json", json.dumps(RECORD, indent=2) + "\n")
    write(tree, "docs/security.md",
          "### CAP-WK-999-example\n\n```json\n{\"id\": \"CAP-WK-999-example\", \"rule_pack\": \"old\"}\n```\n")
    assert run(tree) == 0


def test_a_record_block_with_no_record_fails(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write(tree, "docs/security.md",
          "<!-- record-blocks: current -->\n\n### CAP-WK-999-example\n\n```json\n{}\n```\n\n"
          "<!-- /record-blocks: current -->\n")
    assert run(tree) == 1
    assert "no record at catalog/checks/<id>/check.json" in capsys.readouterr().out


def test_a_region_that_never_closes_fails(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write(tree, "docs/security.md", "<!-- record-blocks: current -->\n\n### CAP-WK-999-example\n")
    assert run(tree) == 1
    assert "never closed" in capsys.readouterr().out


def test_an_empty_region_fails(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write(tree, "docs/security.md",
          "<!-- record-blocks: current -->\n\n<!-- /record-blocks: current -->\n")
    assert run(tree) == 1
    assert "holds no record block" in capsys.readouterr().out


def run_strict(tree: Path) -> int:
    """The reference-level policy: a record's references are read one at a time instead of the page being skipped."""
    return docs.main(["--root", str(tree), "--strict-references"])


def git(tree: Path, *args: str) -> None:
    """Run git in the test tree, with an identity, so a commit works on a machine with no global config."""
    subprocess.run(["git", "-C", str(tree), "-c", "user.name=test", "-c", "user.email=test@example.invalid", *args],
                   check=True, capture_output=True)


def commit(tree: Path, message: str) -> None:
    git(tree, "add", "-A")
    git(tree, "commit", "-q", "-m", message)


def test_strict_references_fails_on_a_record_naming_a_path_no_branch_holds(
        tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The #260 class: a record the page-wide marker hides today, naming a path the history does not carry.

    The repository is real and readable, and it simply holds no deletion of that path, so this is the case of a history
    that answers nothing rather than a read that could not be performed. The unreadable case is a different test.
    """
    git(tree, "init", "-q")
    write(tree, "CHANGELOG.md", "<!-- docs-paths: historical -->\n# Changelog\n\n- Deleted `docs/gone.md`.\n")
    commit(tree, "a record naming a path no commit carries")
    assert run(tree) == 0
    assert run_strict(tree) == 1
    assert "CHANGELOG.md:4: docs/gone.md (named path does not exist: no removal proof)" in capsys.readouterr().out


def test_strict_references_passes_a_reference_the_history_proves_removed(
        tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The other side: a record naming a path the tree really held, and the commit that removed it."""
    git(tree, "init", "-q")
    write(tree, "docs/old.md", "# A page that will be removed\n")
    commit(tree, "add the page")
    git(tree, "rm", "-q", "docs/old.md")
    commit(tree, "remove the page")
    write(tree, "CHANGELOG.md", "<!-- docs-paths: historical -->\n# Changelog\n\n- Deleted `docs/old.md`.\n")
    commit(tree, "the record that names it")
    assert run_strict(tree) == 0
    out = capsys.readouterr().out
    assert "PROVED CHANGELOG.md:4: docs/old.md was removed in" in out
    assert "1 proved removed" in out


def test_a_removal_from_a_shallow_history_is_not_a_proof(tree: Path) -> None:
    """A clone with no history answers no commits for every path, and that must never read as a removal."""
    git(tree, "init", "-q")
    write(tree, "docs/old.md", "# gone later\n")
    commit(tree, "add the page")
    git(tree, "rm", "-q", "docs/old.md")
    commit(tree, "remove the page")
    write(tree, "CHANGELOG.md", "<!-- docs-paths: historical -->\n# Changelog\n\n- Deleted `docs/old.md`.\n")
    commit(tree, "the record that names it")
    shallow = tree / "shallow"
    subprocess.run(["git", "clone", "-q", "--depth", "1", f"file://{tree}", str(shallow)], check=True,
                   capture_output=True)
    assert run_strict(shallow) == 1


def test_strict_references_reads_no_bare_file_name(tree: Path) -> None:
    """A bare name with no directory and no declared base is prose, and it is not resolved by searching the tree."""
    write(tree, "docs/known-gaps.md", "# gaps\n")
    write(tree, "CHANGELOG.md", "<!-- docs-paths: historical -->\n# Changelog\n\n- See `known-gaps.md`.\n")
    assert run_strict(tree) == 0


def test_strict_references_reads_no_glob(tree: Path) -> None:
    write(tree, "CHANGELOG.md", "<!-- docs-paths: historical -->\n# Changelog\n\n- Every `TraceX_Blueprint/*.md`.\n")
    assert run_strict(tree) == 0


def test_strict_references_leaves_a_path_with_no_root_and_no_base_open(
        tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Not prose and not a pass: named, printed, and no verdict either way."""
    write(tree, "CHANGELOG.md",
          "<!-- docs-paths: historical -->\n# Changelog\n\n- Moved `foundation/phase-boundary.md`.\n")
    assert run_strict(tree) == 0
    out = capsys.readouterr().out
    assert "OPEN CHANGELOG.md:4: foundation/phase-boundary.md" in out
    assert "not classified" in out


def test_an_abbreviation_passes_only_when_one_file_starts_with_it(
        tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    git(tree, "init", "-q")
    write(tree, "docs/adr/033-redaction-and-model-request-scope.md", "# 33\n")
    write(tree, "CHANGELOG.md", "<!-- docs-paths: historical -->\n# Changelog\n\n- Decided in `docs/adr/033`.\n")
    commit(tree, "one decision")
    assert run_strict(tree) == 0
    assert "abbreviates the one file docs/adr/033-redaction-and-model-request-scope.md" in capsys.readouterr().out
    write(tree, "docs/adr/033-another-decision.md", "# 33 again\n")
    commit(tree, "a second decision with the same number")
    assert run_strict(tree) == 0
    assert "OPEN CHANGELOG.md:4: docs/adr/033 (abbreviates 2 files" in capsys.readouterr().out


def test_a_declared_tool_output_needs_all_three_legs(tree: Path) -> None:
    """Untracked, ignored and written by the build. Any one alone is not a tool output, and not a pass."""
    git(tree, "init", "-q")
    write(tree, "frontend/.gitignore", "out/\n")
    write(tree, ".github/workflows/ci.yml",
          "      - uses: actions/upload-artifact@v7\n        with:\n          path: frontend/out\n")
    write(tree, "CHANGELOG.md", "<!-- docs-paths: historical -->\n# Changelog\n\n- Wrote `frontend/out`.\n")
    commit(tree, "a build that writes frontend/out")
    assert run_strict(tree) == 0
    # Untracked and ignored, but nothing in the build says a tool writes it: not a declared output, so not a pass.
    write(tree, ".github/workflows/ci.yml", "name: ci\n")
    commit(tree, "a build that says nothing about it")
    assert run_strict(tree) == 1
    # Declared again, but no longer ignored: still not the form, and still not a pass.
    write(tree, ".github/workflows/ci.yml",
          "      - uses: actions/upload-artifact@v7\n        with:\n          path: frontend/out\n")
    write(tree, "frontend/.gitignore", "nothing-here/\n")
    commit(tree, "a build that writes it, and nothing ignoring it")
    assert run_strict(tree) == 1


def test_strict_references_does_not_change_the_ordinary_verdict(
        tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The flag is off in CI, so the ordinary path is the one that has to stay exactly as it was."""
    write(tree, "docs/README.md",
          "The decisions are in `docs/adr/README.md`.\n\nThe rules live in `rules/configuration`.\n")
    ordinary = run(tree)
    ordinary_out = capsys.readouterr().out
    strict = run_strict(tree)
    strict_out = capsys.readouterr().out
    assert ordinary == strict == 1
    assert ordinary_out.splitlines()[-1] == strict_out.splitlines()[-1]
    assert "docs/README.md:3: rules/configuration (named path does not exist)" in ordinary_out


def test_the_six_references_issue_260_names_resolve_in_this_tree() -> None:
    """The pass side, against the real tree: both files name `scripts/check_traceability.py`, which exists now."""
    for name in ("docs/records/live-runs/2026-12-07-traceability-rows.md",
                 "docs/records/live-runs/2026-12-07-traceability-check.md"):
        problems = docs.check_file(ROOT, ROOT / name, strict_references=True)
        assert [str(p) for p in problems if "check_traceability" in p.reference] == []


def head_sha(tree: Path) -> str:
    return subprocess.run(["git", "-C", str(tree), "rev-parse", "HEAD"], check=True,
                          capture_output=True, text=True).stdout.strip()


def boundary_tree(tree: Path) -> tuple[Path, str, str]:
    """A repository where a page existed and was then removed, and the two commits that did it."""
    git(tree, "init", "-q")
    write(tree, "docs/foundation/phase-boundary.md", "# a page\n")
    commit(tree, "add the page")
    added = head_sha(tree)
    git(tree, "rm", "-q", "docs/foundation/phase-boundary.md")
    commit(tree, "remove the page")
    return tree, added, head_sha(tree)


def test_a_declaration_binds_a_relative_reference_to_one_exact_target(
        tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The reference is a bare tail, the record declares what it means, and the removal is proved for that target."""
    _, _, removed = boundary_tree(tree)
    write(tree, "CHANGELOG.md",
          "<!-- docs-paths: historical -->\n# Changelog\n\n- Moved `foundation/phase-boundary.md`.\n"
          f"\n<!-- docs-paths: reference foundation/phase-boundary.md -> docs/foundation/phase-boundary.md removed-in {removed} -->\n")
    commit(tree, "the record and its declaration")
    assert run_strict(tree) == 0
    out = capsys.readouterr().out
    assert "PROVED CHANGELOG.md:4: foundation/phase-boundary.md was removed in" in out
    assert "0 left open" in out


def test_a_declaration_that_does_not_bind_to_the_reference_is_a_failure(tree: Path) -> None:
    """A declaration naming a target the reference is not the tail of declares nothing about it."""
    _, _, removed = boundary_tree(tree)
    write(tree, "docs/foundation/other.md", "# something else\n")
    commit(tree, "another page")
    write(tree, "CHANGELOG.md",
          "<!-- docs-paths: historical -->\n# Changelog\n\n- Moved `foundation/phase-boundary.md`.\n"
          f"\n<!-- docs-paths: reference foundation/phase-boundary.md -> docs/foundation/other.md removed-in {removed} -->\n")
    commit(tree, "the record and a declaration that does not bind")
    assert run_strict(tree) == 1


def test_a_declaration_whose_removal_is_not_proved_is_a_failure(tree: Path) -> None:
    """The commit has to be the removal: a commit that still holds the target proves nothing."""
    _, added, _ = boundary_tree(tree)
    write(tree, "CHANGELOG.md",
          "<!-- docs-paths: historical -->\n# Changelog\n\n- Moved `foundation/phase-boundary.md`.\n"
          f"\n<!-- docs-paths: reference foundation/phase-boundary.md -> docs/foundation/phase-boundary.md removed-in {added} -->\n")
    commit(tree, "the record and a declaration pointing at the wrong commit")
    assert run_strict(tree) == 1


def test_a_declaration_in_the_wrong_form_is_a_failure(tree: Path) -> None:
    """An abbreviated id does not name a commit, so the declaration is not one."""
    _, _, removed = boundary_tree(tree)
    write(tree, "CHANGELOG.md",
          "<!-- docs-paths: historical -->\n# Changelog\n\n- Moved `foundation/phase-boundary.md`.\n"
          f"\n<!-- docs-paths: reference foundation/phase-boundary.md -> docs/foundation/phase-boundary.md removed-in {removed[:12]} -->\n")
    commit(tree, "the record and a declaration with a short id")
    assert run_strict(tree) == 1


def test_a_declaration_naming_a_reference_the_record_lacks_is_a_failure(tree: Path) -> None:
    _, _, removed = boundary_tree(tree)
    write(tree, "CHANGELOG.md",
          "<!-- docs-paths: historical -->\n# Changelog\n\n- Nothing about that page.\n"
          f"\n<!-- docs-paths: reference foundation/phase-boundary.md -> docs/foundation/phase-boundary.md removed-in {removed} -->\n")
    commit(tree, "the record without the reference its declaration names")
    assert run_strict(tree) == 1


def test_a_declaration_binds_nothing_when_its_reference_occurs_twice(
        tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """One declaration, two occurrences: it cannot say which one it is about, so it approves neither."""
    _, _, removed = boundary_tree(tree)
    write(tree, "CHANGELOG.md", """<!-- docs-paths: historical -->
# Changelog

- Moved `foundation/phase-boundary.md`.
- And again `foundation/phase-boundary.md`.
""" + f"\n<!-- docs-paths: reference foundation/phase-boundary.md -> docs/foundation/phase-boundary.md removed-in {removed} -->\n")
    commit(tree, "the record naming it twice")
    assert run_strict(tree) == 0
    out = capsys.readouterr().out
    assert out.count("OPEN CHANGELOG.md:") == 2
    assert "the reference occurs 2 times in this record, so one declaration binds none" in out
    assert "PROVED CHANGELOG.md" not in out


# --- The approved-unverified form -------------------------------------------------------------------------------
#
# A reference the repository cannot verify is approved one occurrence at a time: the exact record, the literal
# reference, the reference line and its nearest nonblank neighbours above and below. The list is read from a trusted
# revision, never from the tree under review, so a change cannot approve itself. Two groups of tests: the window
# semantics that are accepted, and the cases that must fail.

APPROVALS = "docs/records/reviews/unverified-references.json"
REFERENCE = "rules/secrets/gitleaks.toml"
ABOVE = "- A line above the reference."
REFERENCE_LINE = "- Deleted `rules/secrets/gitleaks.toml` from the pack."
BELOW = "- A line below the reference."


def approvals_file(entries: list[dict[str, str]]) -> str:
    return json.dumps({"approved_unverified": entries}, indent=2) + "\n"


def window(record: str = "CHANGELOG.md", reference: str = REFERENCE, line: str = REFERENCE_LINE,
           above: str = ABOVE, below: str = BELOW) -> dict[str, str]:
    return {"record": record, "reference": reference, "line": line, "above": above, "below": below}


def record_body(extra_above: str = "", extra_below: str = "") -> str:
    """The record, with the reference on line 5 and its two neighbours on 4 and 6."""
    return ("<!-- docs-paths: historical -->\n# Changelog\n\n"
            f"{extra_above}{ABOVE}\n{REFERENCE_LINE}\n{BELOW}\n{extra_below}")


def approved_tree(tree: Path) -> Path:
    git(tree, "init", "-q")
    write(tree, "CHANGELOG.md", record_body())
    write(tree, APPROVALS, approvals_file([window()]))
    commit(tree, "the record and its approval")
    return tree


def run_approved(tree: Path, rev: str = "HEAD") -> int:
    return docs.main(["--root", str(tree), "--strict-references", "--unverified-base", rev])


def test_an_approved_reference_is_reported_unverified_and_never_verified(
        tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The whole point of the form: the label says approved, and it never says verified."""
    approved_tree(tree)
    assert run_approved(tree) == 0
    out = capsys.readouterr().out
    assert "UNVERIFIED CHANGELOG.md:5: rules/secrets/gitleaks.toml (approved unverified" in out
    assert "1 approved unverified, 0 verified, 0 unresolved" in out
    assert "PROVED CHANGELOG.md" not in out
    assert "PASS CHANGELOG.md:5" not in out


def test_an_unrelated_distant_edit_keeps_the_approval(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Why the window was chosen over the record's blob: these records are edited, and an edit elsewhere is not a move."""
    approved_tree(tree)
    write(tree, "CHANGELOG.md", record_body(extra_below="\n- An unrelated note further down the record.\n"))
    assert run_approved(tree) == 0
    assert "approved unverified" in capsys.readouterr().out


def test_moving_the_intact_window_keeps_the_approval(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Window relocation accepted: the reference, its line and its neighbours arrive together somewhere else."""
    approved_tree(tree)
    write(tree, "CHANGELOG.md",
          "<!-- docs-paths: historical -->\n# Changelog\n\n- Something else entirely.\n\n"
          f"{ABOVE}\n{REFERENCE_LINE}\n{BELOW}\n")
    assert run_approved(tree) == 0
    out = capsys.readouterr().out
    assert "UNVERIFIED CHANGELOG.md:7: rules/secrets/gitleaks.toml (approved unverified" in out


def test_a_neighbour_edit_breaks_the_approval(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    approved_tree(tree)
    write(tree, "CHANGELOG.md", record_body().replace(ABOVE, "- A line above the reference, reworded."))
    assert run_approved(tree) == 1
    assert ("the approval does not bind: the approval's window no longer matches this record"
            in capsys.readouterr().out)


def test_a_duplicated_window_is_ambiguous_and_approves_nothing(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    approved_tree(tree)
    write(tree, "CHANGELOG.md", record_body() + f"\n{ABOVE}\n{REFERENCE_LINE}\n{BELOW}\n")
    assert run_approved(tree) == 1
    assert "the approval does not bind: the approval's window matches 2 places in this record" in capsys.readouterr().out


def test_a_changed_reference_is_not_approved(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    approved_tree(tree)
    write(tree, "CHANGELOG.md", record_body().replace(REFERENCE, "rules/secrets/other.toml"))
    assert run_approved(tree) == 1
    out = capsys.readouterr().out
    assert "named path does not exist: no removal proof" in out
    assert "UNVERIFIED" not in out


def test_a_second_occurrence_needs_its_own_approval(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """One window approves one occurrence; the other occurrence inherits nothing and fails."""
    approved_tree(tree)
    write(tree, "CHANGELOG.md", record_body(extra_below=f"\n- Elsewhere, `{REFERENCE}` again.\n"))
    assert run_approved(tree) == 1
    out = capsys.readouterr().out
    assert "UNVERIFIED CHANGELOG.md:5: rules/secrets/gitleaks.toml (approved unverified" in out
    assert "CHANGELOG.md:8: rules/secrets/gitleaks.toml (named path does not exist: no removal proof)" in out


def test_without_a_readable_list_the_run_fails_closed(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    git(tree, "init", "-q")
    write(tree, "CHANGELOG.md", record_body())
    commit(tree, "the record, with no list")
    assert run_approved(tree) == 1
    out = capsys.readouterr().out
    assert f"FAIL {APPROVALS} cannot be read at HEAD" in out
    assert "UNVERIFIED" not in out


def test_the_base_copy_governs_and_not_the_working_tree(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A change that could extend the list would be approving itself, so the committed copy is the one that counts."""
    approved_tree(tree)
    write(tree, APPROVALS, approvals_file([]))
    assert run_approved(tree) == 0
    assert "approved unverified" in capsys.readouterr().out

    # The other direction: the base has no entry for this reference, and the working tree adding one changes nothing.
    git(tree, "init", "-q")
    write(tree, "CHANGELOG.md", record_body())
    write(tree, APPROVALS, approvals_file([window(reference="rules/secrets/another.toml",
                                                  line="- Deleted `rules/secrets/another.toml`.")]))
    commit(tree, "a list that approves something else")
    write(tree, APPROVALS, approvals_file([window()]))
    assert run_approved(tree) == 1
    assert "UNVERIFIED" not in capsys.readouterr().out


def test_a_malformed_entry_refuses_the_whole_list(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    git(tree, "init", "-q")
    write(tree, "CHANGELOG.md", record_body())
    broken = window()
    broken["why"] = "a reason the form does not carry"
    write(tree, APPROVALS, approvals_file([broken]))
    commit(tree, "a list with an entry the form does not accept")
    assert run_approved(tree) == 1
    assert "does not carry exactly record, reference, line, above, below" in capsys.readouterr().out


def test_a_reference_line_moved_so_its_neighbours_differ_fails(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    approved_tree(tree)
    write(tree, "CHANGELOG.md",
          "<!-- docs-paths: historical -->\n# Changelog\n\n- Something else entirely.\n"
          f"{REFERENCE_LINE}\n\n- A different line below.\n")
    assert run_approved(tree) == 1
    assert "the approval does not bind: the approval's window no longer matches this record" in capsys.readouterr().out


def test_an_unclassified_reference_fails_when_the_form_is_enabled(
        tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Unresolved decides the run: a reference nobody classified cannot print OPEN and still pass."""
    approved_tree(tree)
    write(tree, "CHANGELOG.md", record_body(extra_below="\n- A relative page, `live-runs/2026-12-06-x.md`.\n"))
    assert run_approved(tree) == 1
    out = capsys.readouterr().out
    assert "unresolved reference(s) left for a person" in out
    assert "ok:" not in out


# --- The quotation rule -------------------------------------------------------------------------------------------
#
# A note may quote a reference it is about, byte for byte. The quotation binds to one original occurrence in the same
# record - that line number, that token, carried once - and only while exactly one quotation names it. The original is
# still checked on its own line, and a quotation of an original that is unresolved and unapproved is an ordinary
# reference too. A heading, a marker or a copied sentence on its own suppresses nothing.

QUOTATION_HEADING = "## Note on line 5 (added 2026-12-26, nothing above it changed)"
OTHER_APPROVAL = [window(reference="rules/secrets/another.toml", line="- Deleted `rules/secrets/another.toml`.")]


def quoted_record(quote_line: str) -> str:
    return record_body(extra_below=f"\n{QUOTATION_HEADING}\n\n{quote_line}\n")


def test_a_byte_exact_quotation_of_an_approved_original_is_not_a_second_reference(
        tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    approved_tree(tree)
    write(tree, "CHANGELOG.md", quoted_record(f"Line 5 names `{REFERENCE}`."))
    assert run_approved(tree) == 0
    out = capsys.readouterr().out
    assert "1 approved unverified, 0 verified, 0 unresolved" in out
    assert out.count("UNVERIFIED") == 1


def test_an_ambiguous_quotation_is_an_ordinary_reference(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Two quotations in note syntax name the same original, so neither binds and both are read as references."""
    approved_tree(tree)
    write(tree, "CHANGELOG.md",
          quoted_record(f"Line 5 names `{REFERENCE}`.")
          + f"\n## Note on line 5 again (added 2026-12-26)\n\nLine 5 names `{REFERENCE}`.\n")
    assert run_approved(tree) == 1
    assert capsys.readouterr().out.count("named path does not exist: no removal proof") == 2


def test_a_new_path_inside_a_note_is_an_ordinary_reference(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    approved_tree(tree)
    write(tree, "CHANGELOG.md", quoted_record("The note names `rules/secrets/other.toml` instead."))
    assert run_approved(tree) == 1
    assert "rules/secrets/other.toml" in capsys.readouterr().out


def test_a_heading_alone_suppresses_nothing(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    git(tree, "init", "-q")
    write(tree, "CHANGELOG.md", record_body(extra_below=f"\n{QUOTATION_HEADING}\n"))
    write(tree, APPROVALS, approvals_file(OTHER_APPROVAL))
    commit(tree, "a heading with no quotation under it")
    assert run_approved(tree) == 1
    assert "named path does not exist: no removal proof" in capsys.readouterr().out


def test_a_quotation_of_an_unapproved_original_is_an_ordinary_reference(
        tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    git(tree, "init", "-q")
    write(tree, "CHANGELOG.md", quoted_record(f"Line 5 names `{REFERENCE}`."))
    write(tree, APPROVALS, approvals_file(OTHER_APPROVAL))
    commit(tree, "a quotation whose original nobody approved")
    assert run_approved(tree) == 1
    out = capsys.readouterr().out
    assert "the quotation's original is unresolved and unapproved" in out


def test_references_outside_the_note_are_still_checked(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    approved_tree(tree)
    write(tree, "CHANGELOG.md",
          quoted_record(f"Line 5 names `{REFERENCE}`.") + "\n- And a different one, `rules/secrets/third.toml`.\n")
    assert run_approved(tree) == 1
    assert "rules/secrets/third.toml" in capsys.readouterr().out


def test_the_quotation_rule_changes_nothing_in_the_ordinary_run(tree: Path) -> None:
    approved_tree(tree)
    write(tree, "CHANGELOG.md", quoted_record(f"Line 5 names `{REFERENCE}`."))
    assert run(tree) == 0


def test_the_editable_install_declares_the_generated_egg_info() -> None:
    """The declaration the checker reads is the install that writes the directory, not a guess from its name."""
    assert docs.declared_tool_output(ROOT, "backend/src/tracex.egg-info")


def test_another_reference_on_the_original_line_does_not_dispose_of_the_quoted_one(
        tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The quoted occurrence is disposed of by its own verdict, never by a different token that happens to resolve."""
    git(tree, "init", "-q")
    write(tree, "CHANGELOG.md", record_body().replace(
        REFERENCE_LINE, f"- Deleted `{REFERENCE}` and kept `docs/adr/README.md`."))
    write(tree, APPROVALS, approvals_file(OTHER_APPROVAL))
    write(tree, "CHANGELOG.md", (tree / "CHANGELOG.md").read_text()
          + f"\n{QUOTATION_HEADING}\n\nLine 5 names `{REFERENCE}`.\n")
    commit(tree, "a line carrying a resolving token beside the quoted one")
    assert run_approved(tree) == 1
    out = capsys.readouterr().out
    assert "the quotation's original is unresolved and unapproved" in out


def test_a_settled_reference_on_the_original_line_does_not_dispose_of_the_quoted_one(
        tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Same rule for a settled token: a disposition belongs to the occurrence that earned it."""
    git(tree, "init", "-q")
    write(tree, "docs/adr/033-redaction.md", "# a decision\n")
    write(tree, "CHANGELOG.md", record_body().replace(
        REFERENCE_LINE, f"- Deleted `{REFERENCE}` and see `docs/adr/033`."))
    write(tree, APPROVALS, approvals_file(OTHER_APPROVAL))
    write(tree, "CHANGELOG.md", (tree / "CHANGELOG.md").read_text()
          + f"\n{QUOTATION_HEADING}\n\nLine 5 names `{REFERENCE}`.\n")
    commit(tree, "a line carrying a settled token beside the quoted one")
    assert run_approved(tree) == 1
    out = capsys.readouterr().out
    assert "PASS CHANGELOG.md:5: docs/adr/033" in out
    assert "the quotation's original is unresolved and unapproved" in out


def test_an_original_the_parser_ignores_disposes_of_nothing(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A line inside a fenced block is not an occurrence, so it cannot be an original either."""
    git(tree, "init", "-q")
    write(tree, "CHANGELOG.md",
          "<!-- docs-paths: historical -->\n# Changelog\n\n```\n- Deleted `rules/secrets/gitleaks.toml`.\n```\n"
          f"\n{QUOTATION_HEADING}\n\nLine 5 names `{REFERENCE}`.\n")
    write(tree, APPROVALS, approvals_file(OTHER_APPROVAL))
    commit(tree, "an original the parser never reads")
    assert run_approved(tree) == 1
    out = capsys.readouterr().out
    # Nothing binds, so the quotation-shaped line is simply an ordinary reference and fails as one.
    assert "CHANGELOG.md:10: rules/secrets/gitleaks.toml (named path does not exist: no removal proof)" in out
    assert "the quotation's original" not in out


def test_a_quotation_of_a_quotation_binds_nothing(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A chain would let one approval cover a second generation nobody read."""
    approved_tree(tree)
    write(tree, "CHANGELOG.md",
          quoted_record(f"Line 5 names `{REFERENCE}`.")
          + f"\n## Note on line 10 again (added 2026-12-26)\n\nLine 10 names `{REFERENCE}`.\n")
    assert run_approved(tree) == 1
    out = capsys.readouterr().out
    assert out.count("named path does not exist: no removal proof") >= 1
    assert "CHANGELOG.md:14" in out


def test_a_quotation_form_line_inside_a_fence_binds_nothing(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    git(tree, "init", "-q")
    write(tree, "CHANGELOG.md",
          record_body(extra_below=f"\n```\nLine 5 names `{REFERENCE}`.\n```\n"))
    write(tree, APPROVALS, approvals_file(OTHER_APPROVAL))
    commit(tree, "a quotation inside a fenced block")
    assert run_approved(tree) == 1
    assert "named path does not exist: no removal proof" in capsys.readouterr().out


def test_a_quotation_outside_the_note_syntax_binds_nothing(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The heading is part of the binding: the same sentence in ordinary prose is a reference."""
    git(tree, "init", "-q")
    write(tree, "CHANGELOG.md",
          record_body(extra_below=f"\n- And a note in prose: Line 5 names `{REFERENCE}`.\n"))
    write(tree, APPROVALS, approvals_file(OTHER_APPROVAL))
    commit(tree, "a quotation-shaped sentence in prose")
    assert run_approved(tree) == 1
    assert "named path does not exist: no removal proof" in capsys.readouterr().out


def test_a_line_carrying_anything_after_the_form_is_not_a_quotation(
        tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The form is the whole line, so a line with a sentence after it is read as references, not as a quotation."""
    approved_tree(tree)
    write(tree, "CHANGELOG.md",
          quoted_record(f"Line 5 names `{REFERENCE}`. And again `{REFERENCE}`."))
    assert run_approved(tree) == 1
    out = capsys.readouterr().out
    assert "UNVERIFIED CHANGELOG.md:5" in out
    assert out.count("CHANGELOG.md:10") == 2  # both spans on that line are read as references
    assert "the quotation's original" not in out


def test_a_quotation_whose_span_carries_two_tokens_binds_nothing(
        tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """One span reading two tokens is two references, so the quotation form names no single original."""
    approved_tree(tree)
    write(tree, "CHANGELOG.md", quoted_record(f"Line 5 names `{REFERENCE} rules/secrets/other.toml`."))
    assert run_approved(tree) == 1
    out = capsys.readouterr().out
    assert "the quotation's original" not in out
    assert "rules/secrets/other.toml" in out


def test_a_quotation_that_spells_the_token_differently_binds_nothing(
        tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A decorated spelling is not the original's token byte for byte, so nothing is normalised into a match."""
    approved_tree(tree)
    write(tree, "CHANGELOG.md", quoted_record(f"Line 5 names `{REFERENCE},`."))
    assert run_approved(tree) == 1
    out = capsys.readouterr().out
    assert "the quotation's original" not in out
    assert "CHANGELOG.md:10" in out


def test_a_quotation_naming_a_token_the_loop_skips_binds_nothing(
        tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The binding comes from the loop's own occurrences, so a placeholder the loop never reads cannot be an original."""
    git(tree, "init", "-q")
    write(tree, "CHANGELOG.md", record_body().replace(REFERENCE_LINE, "- Deleted `rules/secrets/<name>.toml`."))
    write(tree, APPROVALS, approvals_file(OTHER_APPROVAL))
    write(tree, "CHANGELOG.md", (tree / "CHANGELOG.md").read_text()
          + f"\n{QUOTATION_HEADING}\n\nLine 5 names `rules/secrets/<name>.toml`.\n")
    commit(tree, "a quotation of a token the loop skips")
    assert run_approved(tree) == 0
    out = capsys.readouterr().out
    assert "the quotation's original" not in out


def test_a_tree_read_that_fails_is_not_absence_and_fails_the_reference(
        tree: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    """An unreadable tree is invalid evidence: the reference fails, and it is neither proved nor approved.

    The fixture is the one that proves when the reads work - a page present in the sole parent and absent from the
    removing commit. Only the read itself is made to fail, so the two cases differ in nothing but the read outcome.
    """
    git(tree, "init", "-q")
    write(tree, "docs/old.md", "# a page that will be removed\n")
    commit(tree, "add the page")
    git(tree, "rm", "-q", "docs/old.md")
    commit(tree, "remove the page")
    removed = head_sha(tree)
    write(tree, "CHANGELOG.md", "<!-- docs-paths: historical -->\n# Changelog\n\n- Deleted `docs/old.md`.\n")
    commit(tree, "the record that names it")
    real = docs._git_read

    def unreadable_tree(root: Path, *args: str) -> tuple[int, str, str]:
        if args and args[0] == "ls-tree" and removed in args:
            return 128, "", "fatal: unable to read tree"
        return real(root, *args)

    monkeypatch.setattr(docs, "_git_read", unreadable_tree)
    docs.removal_proof.cache_clear()
    assert run_strict(tree) == 1
    out = capsys.readouterr().out
    assert "the removal evidence could not be read" in out
    assert "unable to read tree" in out
    assert "PROVED" not in out


def test_a_declared_removal_whose_tree_read_fails_is_a_failure(
        tree: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    """The declared path shares the rule: the same unreadable read fails the declaration instead of approving it."""
    _, _, removed = boundary_tree(tree)
    write(tree, "CHANGELOG.md",
          "<!-- docs-paths: historical -->\n# Changelog\n\n- Moved `foundation/phase-boundary.md`.\n"
          f"\n<!-- docs-paths: reference foundation/phase-boundary.md -> docs/foundation/phase-boundary.md removed-in {removed} -->\n")
    commit(tree, "the record and its declaration")
    real = docs._git_read

    def unreadable_tree(root: Path, *args: str) -> tuple[int, str, str]:
        if args and args[0] == "ls-tree" and removed in args:
            return 128, "", "fatal: unable to read tree"
        return real(root, *args)

    monkeypatch.setattr(docs, "_git_read", unreadable_tree)
    docs.removal_proof.cache_clear()
    assert run_strict(tree) == 1
    out = capsys.readouterr().out
    assert "the declaration does not hold: the removing commit's tree could not be read" in out
    assert "PROVED" not in out


def test_a_proof_read_is_local_only_and_takes_the_path_literally(tree: Path) -> None:
    """Every checked read refuses transports and matches the path as written, never as a pattern.

    The clone this runs against in CI is partial, so a read that could reach a remote would make the proof depend on the
    network and on an object the local store does not hold. The literal flag is checked by its effect: a spelling that is
    a glob, or carries pathspec magic, names that literal path and finds nothing.
    """
    git(tree, "init", "-q")
    write(tree, "docs/old.md", "# a page\n")
    commit(tree, "add the page")
    rev = head_sha(tree)
    argv = docs._git_argv(tree, "ls-tree", "-z", rev, "--", "docs/old.md")
    assert "protocol.allow=never" in argv
    assert "--literal-pathspecs" in argv
    assert docs.tree_read(tree, rev, "docs/old.md")[0] == docs.PRESENT
    assert docs.tree_read(tree, rev, "docs/*")[0] == docs.ABSENT
    assert docs.tree_read(tree, rev, ":(glob)docs/*")[0] == docs.ABSENT


def test_a_quotation_of_a_proved_original_is_an_ordinary_reference(
        tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A proved removal is not an approval, so it does not dispose of a quotation of that occurrence.

    Independent of the settled case below: this fixture proves the original and nothing else, so deleting the other test
    would not change what this one asserts.
    """
    git(tree, "init", "-q")
    write(tree, "docs/old.md", "# a page that will be removed\n")
    commit(tree, "add the page")
    git(tree, "rm", "-q", "docs/old.md")
    commit(tree, "remove the page")
    write(tree, "CHANGELOG.md",
          "<!-- docs-paths: historical -->\n# Changelog\n\n- Deleted `docs/old.md`.\n"
          "\n## Note on line 4 (added 2026-12-26)\n\nLine 4 names `docs/old.md`.\n")
    commit(tree, "the record and its note")
    assert run_strict(tree) == 1
    out = capsys.readouterr().out
    assert "PROVED CHANGELOG.md:4: docs/old.md" in out
    assert "FAIL CHANGELOG.md:8: quotation (the quotation's original is unresolved and unapproved)" in out


def test_a_quotation_of_a_settled_original_is_an_ordinary_reference(
        tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A settled reference is not an approval either, and it does not dispose of a quotation of that occurrence."""
    git(tree, "init", "-q")
    write(tree, "docs/adr/033-redaction.md", "# 33\n")
    write(tree, "CHANGELOG.md",
          "<!-- docs-paths: historical -->\n# Changelog\n\n- Decided in `docs/adr/033`.\n"
          "\n## Note on line 4 (added 2026-12-26)\n\nLine 4 names `docs/adr/033`.\n")
    commit(tree, "the record and its note")
    assert run_strict(tree) == 1
    out = capsys.readouterr().out
    assert "PASS CHANGELOG.md:4: docs/adr/033" in out
    assert "FAIL CHANGELOG.md:8: quotation (the quotation's original is unresolved and unapproved)" in out
