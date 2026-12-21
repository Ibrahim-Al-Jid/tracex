"""The line count the index already measured is the one validation uses (IMP-31).

The validation stage opened every file a locator named and counted its newlines, though the indexer had read the same
bytes earlier in the same run to build the index. The count now travels on the indexed file, is not persisted, and is
not part of the index digest, so an index stored before the field existed hashes as it did then.
"""
from __future__ import annotations

from pathlib import Path

from tracex.core.snapshot import Snapshot, SnapshotFile
from tracex.engine.stages import validation as stage
from tracex.modules.code_intelligence.indexer import index_snapshot
from tracex.modules.code_intelligence.model import CodeIndex, IndexedFile


def _snapshot(tmp_path: Path, files: dict[str, str]) -> Snapshot:
    out = []
    for name, text in files.items():
        (tmp_path / name).write_text(text)
        out.append(SnapshotFile(name, "0" * 64, len(text), "javascript"))
    return Snapshot(tmp_path, "d" * 64, out, [])


def test_the_index_records_the_count_of_the_files_it_read(tmp_path: Path) -> None:
    snap = _snapshot(tmp_path, {"a.js": "const a = 1;\nconst b = 2;\n", "b.js": "no trailing newline"})
    index = index_snapshot(snap, 2_000_000)
    counts = {f.path: f.line_count for f in index.files}
    assert counts == {"a.js": 2, "b.js": 1}


def test_a_file_the_index_did_not_read_has_no_count(tmp_path: Path) -> None:
    (tmp_path / "notes.json").write_text("{}")
    snap = Snapshot(tmp_path, "d" * 64, [SnapshotFile("notes.json", "0" * 64, 2, "json")], [])
    (file,) = index_snapshot(snap, 2_000_000).files
    assert file.line_count is None


def test_the_digest_does_not_depend_on_the_count() -> None:
    one = CodeIndex(files=[IndexedFile("a.js", "d" * 64, "javascript", "parsed", line_count=3)])
    two = CodeIndex(files=[IndexedFile("a.js", "d" * 64, "javascript", "parsed", line_count=None)])
    assert one.digest() == two.digest()


def test_validation_uses_the_index_instead_of_reopening_the_file(tmp_path: Path) -> None:
    (tmp_path / "a.js").write_text("one\ntwo\n")
    index = CodeIndex(files=[IndexedFile("a.js", "d" * 64, "javascript", "parsed", line_count=99)])
    counts, unreadable = stage._line_counts(tmp_path, {"a.js"}, index)
    assert counts == {"a.js": 99}, "the measured count is used, not a second read of the file"
    assert unreadable == frozenset()


def test_a_path_the_index_did_not_measure_is_still_counted(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text("a = 1\nb = 2\nc = 3\n")
    counts, _ = stage._line_counts(tmp_path, {"app.py"}, CodeIndex())
    assert counts == {"app.py": 3}
