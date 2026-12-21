"""A font file that is broken, unusual, or missing is refused with a reason rather than drawn wrongly (UNC-11).

The renderer reads its faces from the files it ships, and every one of them is well formed, so the paths that handle a
file that is not - a header too short, a table past the end, an em of zero, no Unicode cmap, a face with no glyphs at
all - never run in a normal render. They are still the difference between a report that fails with a sentence and one
that fails with a traceback, or worse, draws with a zero-width face. These tests build the malformed files by hand and
assert the sentence.
"""

from __future__ import annotations

import struct
from pathlib import Path

import pytest

from tracex.infrastructure.render.pdf import page as page_module
from tracex.infrastructure.render.pdf import typeface


def _sfnt(tables: dict[str, bytes], version: bytes = b"\x00\x01\x00\x00") -> bytes:
    """A font file from its tables: the smallest valid sfnt directory, so a test can leave one table out."""
    count = len(tables)
    directory = b""
    body = b""
    offset = 12 + 16 * count
    for tag, payload in sorted(tables.items()):
        padded = payload + b"\x00" * ((4 - len(payload) % 4) % 4)
        directory += tag.encode("latin-1") + struct.pack(">III", 0, offset + len(body), len(payload))
        body += padded
    return version + struct.pack(">HHHH", count, 0, 0, 0) + directory + body


def _head(units_per_em: int = 1000) -> bytes:
    data = bytearray(54)
    struct.pack_into(">I", data, 0, 0x00010000)
    struct.pack_into(">I", data, 12, 0x5F0F3CF5)
    struct.pack_into(">H", data, 18, units_per_em)
    return bytes(data)


def _hhea(metrics: int = 1) -> bytes:
    data = bytearray(36)
    struct.pack_into(">H", data, 4, 800)
    struct.pack_into(">h", data, 6, -200)
    struct.pack_into(">H", data, 34, metrics)
    return bytes(data)


def _maxp(glyphs: int = 2) -> bytes:
    data = bytearray(32)
    struct.pack_into(">I", data, 0, 0x00010000)
    struct.pack_into(">H", data, 4, glyphs)
    return bytes(data)


def _cmap4(pairs: list[tuple[int, int]]) -> bytes:
    """A cmap with one format-4 subtable holding the given character-to-glyph pairs, one segment each."""
    segments = [(code, code, glyph) for code, glyph in sorted(pairs)]
    segments.append((0xFFFF, 0xFFFF, 0))
    count = len(segments)
    ends = b"".join(struct.pack(">H", end) for _start, end, _g in segments)
    starts = b"".join(struct.pack(">H", start) for start, _end, _g in segments)
    deltas = b"".join(struct.pack(">h", (glyph - start) if glyph else 1) for start, _end, glyph in segments)
    offsets = b"".join(struct.pack(">H", 0) for _ in segments)
    subtable = (struct.pack(">HHH", 4, 14 + len(ends) + len(starts) + len(deltas) + len(offsets), 0)
                + struct.pack(">HHHH", count * 2, 0, 0, 0) + ends + b"\x00\x00" + starts + deltas + offsets)
    header = struct.pack(">HH", 0, 1) + struct.pack(">HHI", 3, 1, 12)
    return header + subtable


def _font(**overrides: bytes) -> bytes:
    tables = {"head": _head(), "hhea": _hhea(), "maxp": _maxp(), "hmtx": struct.pack(">Hh", 500, 0) * 2,
              "cmap": _cmap4([(ord("A"), 1)]), "glyf": b"\x00\x00\x00\x00", "name": b"\x00\x00\x00\x00\x00\x00"}
    tables.update(overrides)
    return _sfnt({tag: payload for tag, payload in tables.items() if payload is not None})


def test_a_file_too_short_to_be_a_font_is_refused_by_name() -> None:
    with pytest.raises(typeface.FaceUnreadable, match="too short to be a font"):
        typeface.Face(b"\x00\x01", "short.ttf")


def test_an_em_of_zero_is_refused_rather_than_dividing_by_it() -> None:
    with pytest.raises(typeface.FaceUnreadable, match="declares an em of zero"):
        typeface.Face(_font(head=_head(units_per_em=0)), "zero.ttf")


def test_a_font_with_neither_outline_table_is_refused() -> None:
    with pytest.raises(typeface.FaceUnreadable, match="neither glyf nor CFF"):
        typeface.Face(_font(glyf=None), "empty.ttf")


def test_a_table_declared_past_the_end_of_the_file_is_refused() -> None:
    data = bytearray(_font())
    struct.pack_into(">I", data, 12 + 12, len(data) + 64)  # the first table's length, past the end
    with pytest.raises(typeface.FaceUnreadable, match="past the end of the file"):
        typeface.Face(bytes(data), "truncated.ttf")


def test_a_font_without_the_table_it_needs_names_that_table() -> None:
    with pytest.raises(typeface.FaceUnreadable, match="has no 'hmtx' table"):
        typeface.Face(_font(hmtx=None), "no-metrics.ttf")


def test_a_font_with_no_unicode_cmap_is_refused() -> None:
    with pytest.raises(typeface.FaceUnreadable, match="no Unicode cmap"):
        typeface.Face(_font(cmap=struct.pack(">HH", 0, 0)), "no-cmap.ttf")


def test_the_format_4_cmap_reader_reads_a_bmp_font() -> None:
    """The reader the TrueType path uses when a font states no format-12 table: one segment per character."""
    face = typeface.Face(_font(cmap=_cmap4([(ord("A"), 1), (ord("B"), 2)])), "bmp.ttf")
    assert face.glyph("A") == 1 and face.glyph("B") == 2
    assert face.glyph("Z") == 0
    assert face.has("A") and not face.has("Z")


def test_a_name_table_that_names_nothing_falls_back_to_the_file_name() -> None:
    face = typeface.Face(_font(name=b"\x00\x00\x00\x00\x00\x00"), "Fallback Name.ttf")
    assert face.postscript_name == "FallbackName"
    assert face.version == ""


def test_an_advance_for_a_glyph_the_face_does_not_have_is_zero() -> None:
    face = typeface.Face(_font(), "small.ttf")
    assert face.advance_em(99) == 0.0


def test_a_face_that_cannot_draw_even_the_marker_still_advances_a_cell() -> None:
    """The last resort in a code stack: no face has the character and none has '?', so the pen still moves one cell."""
    face = typeface.Face(_font(cmap=_cmap4([(ord("A"), 1)])), "markerless.ttf")
    stack = typeface.Stack((face,), cell=0.6)
    assert stack.advance("\u4e2d", 10.0) == pytest.approx(6.0)


def test_the_code_cell_is_the_monospace_face_s_own_advance() -> None:
    """What the gutter and the code are measured in, taken from the face rather than from a constant."""
    face = typeface.load("DejaVuSansMono.ttf")
    assert typeface.code_cell() == face.advance_em(face.glyph("0"))


def test_a_missing_font_file_is_refused_rather_than_read_from_elsewhere() -> None:
    with pytest.raises(typeface.FaceUnreadable, match="is not readable"):
        typeface.load("NoSuchFace.ttf")


def test_a_fonts_directory_that_is_not_there_contributes_no_fallback_faces(monkeypatch: pytest.MonkeyPatch,
                                                                          tmp_path: Path) -> None:
    monkeypatch.setattr(typeface, "FONTS", tmp_path / "absent")
    assert typeface._fallback_files() == ()


def test_undrawable_counts_what_the_faces_cannot_draw() -> None:
    assert typeface.undrawable("Acme") == 0
    assert typeface.undrawable("\u0378") == 1
    assert typeface.undrawable("A\u0378\u0379") == 2


def _cmap12(groups: list[tuple[int, int, int]]) -> bytes:
    """A cmap with one format-12 subtable holding the given (first, last, first glyph) groups."""
    body = b"".join(struct.pack(">III", start, end, glyph) for start, end, glyph in groups)
    subtable = struct.pack(">HHIII", 12, 0, 16 + len(body), 0, len(groups)) + body
    return struct.pack(">HH", 0, 1) + struct.pack(">HHI", 3, 10, 12) + subtable


def _cmap4_indirect() -> bytes:
    """A format-4 cmap whose segments name their glyphs through the glyph id array, as real fonts do."""
    ends = struct.pack(">HHH", ord("A"), ord("B"), 0xFFFF)
    starts = struct.pack(">HHH", ord("A"), ord("B"), 0xFFFF)
    deltas = struct.pack(">hhh", 0, 0, 1)
    # segment 0 points at the single glyph in the array; segment 1 points past the end of the file on purpose.
    offsets = struct.pack(">HHH", 6, 60000, 0)
    array = struct.pack(">H", 7)
    body = ends + b"\x00\x00" + starts + deltas + offsets + array
    subtable = struct.pack(">HHHHHHH", 4, 14 + len(body), 0, 3 * 2, 4, 1, 0) + body
    return struct.pack(">HH", 0, 1) + struct.pack(">HHI", 3, 1, 12) + subtable


def test_a_font_with_no_name_table_is_named_for_its_file() -> None:
    face = typeface.Face(_font(name=None), "No Name.ttf")
    assert face.postscript_name == "NoName"
    assert face.version == ""


def test_a_format_12_group_that_names_no_range_is_skipped() -> None:
    """A group whose last character precedes its first describes nothing; the groups around it still map."""
    face = typeface.Face(_font(cmap=_cmap12([(ord("A"), ord("A") - 1, 3), (0x4E2D, 0x4E2D, 5)])), "groups.ttf")
    assert face.glyph("\u4e2d") == 5
    assert not face.has("A")


def test_a_format_4_cmap_reads_glyphs_from_the_glyph_id_array() -> None:
    """The indirect segment form: the glyph id lives in the array, and a segment pointing past the file is ignored."""
    face = typeface.Face(_font(cmap=_cmap4_indirect()), "indirect.ttf")
    assert face.glyph("A") == 7
    assert not face.has("B")


def test_a_line_draws_nothing_when_no_face_has_the_marker_either(monkeypatch: pytest.MonkeyPatch) -> None:
    """A face that has neither the character nor '?' leaves the pen where it was instead of failing the render.

    No bundled face is like this - every one carries '?' - so the stack here is built from one that is not, which is
    what a subset font without the marker would look like.
    """
    markerless = typeface.Stack((typeface.Face(_font(cmap=_cmap4([(ord("A"), 1)])), "markerless.ttf"),), cell=0.6)
    monkeypatch.setattr(page_module, "_faces", lambda bold, mono: markerless)
    assert page_module._encode("\u4e2d", 10.0, False, False, {}, {}) == []


def test_a_directory_that_claims_a_record_the_file_does_not_hold_is_refused_by_name() -> None:
    """A corrupted directory: the count states one record more than the file holds, and the reader must stop there.

    With that termination removed the truncated file raises ``struct.error`` out of ``unpack_from`` - it wants 140 bytes
    in a 136-byte buffer, from the length read in ``_read_tables`` - so what this pins is that a corrupt or truncated face
    directory surfaces as ``FaceUnreadable`` naming the file instead of leaking the low-level parse error out of the
    parser. The surviving records point inside the header, so they pass the length check and the loop reaches the missing
    record; the face is then refused for the table it cannot find rather than the parser running off the end of the
    bytes it was given.
    """
    tags = (b"cmap", b"glyf", b"head", b"hhea", b"hmtx", b"maxp", b"name")
    data = bytearray(136)  # ends inside where the eighth record would be, so the last record is not there at all
    data[0:4] = b"\x00\x01\x00\x00"
    struct.pack_into(">H", data, 4, len(tags) + 1)
    for index, tag in enumerate(tags):
        at = 12 + 16 * index
        data[at:at + 4] = tag
        struct.pack_into(">I", data, at + 8, 0)   # every table claims offset 0 and length 0
        struct.pack_into(">I", data, at + 12, 0)
    struct.pack_into(">H", data, 18, 1000)  # the em the header is read for, from offset 0 + 18
    struct.pack_into(">H", data, 34, 1)     # the metrics count, from offset 0 + 34
    with pytest.raises(typeface.FaceUnreadable, match="cut-directory.ttf"):
        typeface.Face(bytes(data), "cut-directory.ttf")


def test_the_mono_face_is_read_once_however_the_stack_is_asked_for(monkeypatch: pytest.MonkeyPatch) -> None:
    """Two call forms, two stacks, one read of the mono file.

    ``stack`` is cached on the call as written, so ``stack(mono=True)`` and ``stack(False, True)`` are two entries and
    build two stacks - the second is the form ``page._faces`` uses for a code line. ``load`` is cached on the file name,
    so the two builds read the font once between them. This counts constructions of a Face, one per real read, for the
    mono face specifically and in both orders, which is what makes it a test of the read rather than of ``stack``'s
    cache.
    """
    made: list[str] = []
    real_face = typeface.Face

    def counting_face(program: bytes, label: str) -> typeface.Face:
        made.append(label)
        return real_face(program, label)

    def clear_caches() -> None:
        # A missing cache_clear is a cache that is not there: the count below is what should fail then, not this call.
        for cached in (typeface.load, typeface.stack):
            getattr(cached, "cache_clear", lambda: None)()

    monkeypatch.setattr(typeface, "Face", counting_face)
    for first in ("cell", "positional"):
        made.clear()
        clear_caches()
        if first == "cell":
            cell = typeface.code_cell()
            faces = typeface.stack(False, True)
        else:
            faces = typeface.stack(False, True)
            cell = typeface.code_cell()
        assert made.count("DejaVuSansMono.ttf") == 1, (first, made)
        assert cell == faces.cell, first
        assert isinstance(faces, typeface.MonoStack), first
        assert typeface.stack(mono=True).cell == cell
        assert typeface.stack(bold=True).cell is None and typeface.stack().cell is None
