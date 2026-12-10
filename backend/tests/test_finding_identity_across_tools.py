"""Two tools reporting one weakness produce one finding, and one id.

Rebuild plan section 3.3. The seam's promise is that a second tool reporting the same problem adds a reporter rather
than a second finding. That only holds if the id is computed over the weakness and the place and never over the tool's
own rule id or the lines it happened to report, so these are the guards for it: one id across tools, no id shared by
two weaknesses, no id shared by two unmapped rules, and the identity stage re-keying to the enclosing unit without
changing the answer when it has no index.
"""

from __future__ import annotations

import pytest

from tracex.core.findings import finding_id_for, merge_reports
from tracex.deterministic.adapters.base import RunContext, build_finding
from tracex.modules.findings.identity import rekey_finding

CONTEXT = RunContext(snapshot_digest="sha256:" + "0" * 64, coverage="coverage:" + "1" * 64)


def _finding(tool: str, rule: str, weakness_id: str | None, line: int, path: str = "src/app.py"):  # noqa: ANN202
    return build_finding(CONTEXT, key=rule, path=path, tool_id=tool, tool_version="1", rule_id=rule,
                         weakness_id=weakness_id, start_line=line, end_line=line)


def test_two_tools_on_one_weakness_produce_one_id_and_merge() -> None:
    semgrep = _finding("semgrep", "tracex.wk-001.session-cookie-secure-false", "WK-001", 12)
    ast_grep = _finding("ast-grep", "wk-001-cookie-secure", "WK-001", 40)
    assert semgrep.finding_id == ast_grep.finding_id
    merged = merge_reports(semgrep, ast_grep)
    assert {reporter.tool_id for reporter in merged.reported_by} == {"semgrep", "ast-grep"}


def test_two_weaknesses_in_one_file_do_not_merge() -> None:
    secure = _finding("semgrep", "tracex.wk-001.session-cookie-secure-false", "WK-001", 12)
    httponly = _finding("semgrep", "tracex.wk-014.session-cookie-httponly-false", "WK-014", 12)
    assert secure.finding_id != httponly.finding_id
    with pytest.raises(ValueError):
        merge_reports(secure, httponly)


def test_two_unmapped_rules_keep_their_own_ids() -> None:
    """An unmapped rule has no row to merge under, so its own id is the honest answer rather than a shared one."""
    one = _finding("semgrep", "unmapped.rule.one", None, 12)
    other = _finding("ast-grep", "unmapped.rule.two", None, 12)
    assert one.finding_id != other.finding_id


def test_the_id_is_the_weakness_the_path_and_the_module_anchor() -> None:
    """No tool rule id and no line number: the same problem keeps its id when lines shift."""
    shifted = _finding("semgrep", "tracex.wk-001.session-cookie-secure-false", "WK-001", 90)
    assert shifted.finding_id == finding_id_for("WK-001", "src/app.py", "module", 0)


def test_the_identity_stage_rekeys_without_changing_the_id_when_it_has_no_index() -> None:
    finding = _finding("semgrep", "tracex.wk-001.session-cookie-secure-false", "WK-001", 12)
    assert rekey_finding(finding, None).finding_id == finding.finding_id


def test_the_identity_stage_leaves_an_unmapped_finding_alone() -> None:
    finding = _finding("semgrep", "unmapped.rule.one", None, 12)
    assert rekey_finding(finding, None) is finding
