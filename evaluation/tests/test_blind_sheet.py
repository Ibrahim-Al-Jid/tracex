"""The blind sheet lists candidate lines without labels or tool output. Offline: uses a temporary source tree."""

from tracex_eval import blind_sheet as bs
from tracex_eval import express_corpus as ec


def _tree(tmp_path):
    root = tmp_path / "case-a"
    (root / "src").mkdir(parents=True)
    (root / "node_modules").mkdir()
    (root / "src" / "app.js").write_text(
        "const s = session({ cookie: { secure: false } })\napp.use(cors(corsOptions))\nconst x = 1\napp.use(errorhandler())\n")
    (root / "node_modules" / "dep.js").write_text("secure: false\n")
    (root / "src" / "app.min.js").write_text("secure:false\n")
    return root


def test_sheet_lists_every_candidate_line_and_skips_ignored_paths(monkeypatch, tmp_path):
    _tree(tmp_path)
    monkeypatch.setattr(ec, "SOURCES", tmp_path)
    rows = list(bs.rows(["case-a"]))
    assert [(r["file"], r["line"], r["kind"]) for r in rows] == [
        ("src/app.js", 1, "cookie/session"), ("src/app.js", 2, "cors"), ("src/app.js", 4, "errorhandler")]


def test_sheet_rows_carry_no_label_or_tool_columns_and_leave_the_judgement_empty(monkeypatch, tmp_path):
    _tree(tmp_path)
    monkeypatch.setattr(ec, "SOURCES", tmp_path)
    row = next(iter(bs.rows(["case-a"])))
    assert set(row) == {"case", "file", "line", "kind", "context", "judgement", "weakness_id", "note"}
    assert row["judgement"] == "" and row["weakness_id"] == ""


def test_sheet_reads_another_source_root_when_given_one(tmp_path):
    _tree(tmp_path)
    assert [r["line"] for r in bs.rows(["case-a"], tmp_path)] == [1, 2, 4]
