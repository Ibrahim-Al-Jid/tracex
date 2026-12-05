"""A ZIP entry is validated and extracted as a stream, never held whole to be measured.

``validate_zip`` reads one ``STREAM_CHUNK`` at a time under the expanded cap, and ``extract_zip`` copies each entry
to its file in the same chunks, hashing and counting as it writes. A 48 MiB entry therefore costs about one chunk of
memory rather than its size. These tests measure the peak with ``tracemalloc`` around the call, the way the spool test
measures the upload body: holding the entry would cost 48 MiB, so a limit of 8 MiB separates the two by six times and
does not depend on the machine.
"""
from __future__ import annotations

import hashlib
import io
import tracemalloc
import zipfile
from pathlib import Path

import pytest

from tracex.core.limits import load_limits
from tracex.modules.ingestion.snapshot import extract_zip
from tracex.modules.ingestion.validators.archive import ArchiveRejected, validate_zip

ENTRY = 48 << 20
CHUNK = 64 << 10
PEAK_LIMIT = 8 << 20


def _limits(**overrides: int):
    # One 48 MiB entry of one repeated byte compresses to a few kilobytes, which the ratio guard refuses by design.
    # The ratio is what is being set aside here; the size bounds are the ones under test.
    return load_limits().model_copy(update={"zip_max_compression_ratio": 1_000_000, **overrides})


def _zip_with_entry(size: int) -> bytes:
    block = b"z" * CHUNK
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf, zf.open("big.js", "w") as entry:
        for _ in range(size // CHUNK):
            entry.write(block)
    return buf.getvalue()


def _zip_with_a_big_entry() -> bytes:
    return _zip_with_entry(ENTRY)


def _big_digest() -> str:
    block = b"z" * CHUNK
    h = hashlib.sha256()
    for _ in range(ENTRY // CHUNK):
        h.update(block)
    return h.hexdigest()


def _peak(fn):
    tracemalloc.start()
    try:
        result = fn()
        return result, tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()


def test_a_large_entry_is_validated_as_a_stream() -> None:
    data = _zip_with_a_big_entry()
    archive, peak = _peak(lambda: validate_zip(data, _limits()))
    assert [e.path for e in archive.entries] == ["big.js"]
    assert archive.expanded_bytes == ENTRY
    assert peak < PEAK_LIMIT, f"a {ENTRY >> 20} MiB entry peaked at {peak / (1 << 20):.1f} MiB while being validated"


def test_extraction_copies_each_entry_to_disk_in_chunks(tmp_path: Path) -> None:
    data = _zip_with_a_big_entry()
    snap, peak = _peak(lambda: extract_zip(data, tmp_path / "src", _limits()))
    assert [(f.path, f.size, f.language) for f in snap.files] == [("big.js", ENTRY, "javascript")]
    assert snap.files[0].digest == _big_digest()
    assert (tmp_path / "src" / "big.js").stat().st_size == ENTRY
    assert peak < PEAK_LIMIT, f"a {ENTRY >> 20} MiB entry peaked at {peak / (1 << 20):.1f} MiB while being extracted"


@pytest.mark.parametrize(("entry_mib", "cap_mib"), [(12, 16), (4, 4), (1, 4)])
def test_the_cap_itself_is_the_boundary(entry_mib: int, cap_mib: int) -> None:
    """An entry over half the cap, and one that ends exactly at the cap, are both inside the limit.

    The comparison has to be against the cap, not against the room left as the entry is read: room shrinks with every
    chunk, so a room comparison refuses any entry larger than about half the cap and refuses an entry that ends
    exactly at it.
    """
    data = _zip_with_entry(entry_mib << 20)
    archive = validate_zip(data, _limits(zip_max_expanded_bytes=cap_mib << 20))
    assert archive.expanded_bytes == entry_mib << 20


def test_an_entry_past_the_expanded_cap_is_refused() -> None:
    data = _zip_with_a_big_entry()
    with pytest.raises(ArchiveRejected) as exc:
        validate_zip(data, _limits(zip_max_expanded_bytes=1 << 20))
    assert exc.value.code == "expanded_too_large"


def _zip_with(names: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, body in names.items():
            zf.writestr(name, body)
    return buf.getvalue()


@pytest.mark.parametrize("names", [
    {"app.js": b"x", "app.js/nested.js": b"y"},
    {"App.js": b"x", "app.js/nested.js": b"y"},  # case-folded, like the duplicate check
    {"a/b": b"x", "a/b/c": b"y"},
])
def test_a_path_that_is_also_a_parent_of_another_entry_is_refused(names):
    """One name cannot be both a file and a directory. The archive reached the extractor and failed there with
    FileExistsError or IsADirectoryError in the worker, instead of a refusal the API can answer with 422."""
    with pytest.raises(ArchiveRejected) as exc:
        validate_zip(_zip_with(names), _limits())
    assert exc.value.code == "conflicting_path"


def test_a_directory_and_its_children_are_not_a_conflict():
    """The ordinary archive: ``src/`` followed by ``src/app.js``. A directory entry is not a file, so it never
    conflicts with the entries under it."""
    got = validate_zip(_zip_with({"src/": b"", "src/app.js": b"x", "src/lib/b.js": b"y"}), _limits())
    assert sorted(e.path for e in got.entries) == ["src/app.js", "src/lib/b.js"]


def test_sibling_names_sharing_a_prefix_are_not_a_conflict():
    got = validate_zip(_zip_with({"src/app.js": b"x", "src/app.js.map": b"y"}), _limits())
    assert len(got.entries) == 2
