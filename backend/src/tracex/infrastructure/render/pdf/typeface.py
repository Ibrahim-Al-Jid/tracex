"""The faces the page draws with, read from the font files the repository carries (UNC-11).

The page used to set text in the three base-14 faces every reader already has, and to work out how wide a line would be
from an estimate: half an em per character for prose, six tenths for Courier. An estimate is right on average and wrong
where it matters - a path of wide letters, a code block of ideographs - so a line could run past the margin, and any
character outside CP1252 was printed as a question mark because those faces carry no non-Latin script.

This module replaces the estimate with the font. A face is read from its own bytes: its cmap says which characters it
can draw, its hmtx says how wide each glyph sets, and its head says what an em is. Nothing here is a table typed from
memory, so a wrong metric is not available in the way an estimate makes it available.

A face is a stack. Each character is resolved to the first face that carries it - DejaVu Sans for Latin and Arabic, a
regional face for CJK when one is present - so a single line can mix scripts and each one is drawn in a face that has
it. In a code stack the advance of every character is rounded up to a whole number of cells: an ideograph sets 1 em
where a monospace cell is about 0.6 em, and rounding it to two cells is what makes the columns of a mixed line line up
instead of drifting by two thirds of a cell per ideograph.
"""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Final, Literal, overload

#: Where the font files live: beside this module, inside the package, so the renderer carries what it draws with and
#: never reads a font from the host or the network. ``fonts/README.md`` records where each file came from and its hash.
FONTS: Final = Path(__file__).with_name("fonts")

#: The three roles the page needs, and the file each one is set from. A face in ``FALLBACK`` is appended to all three
#: stacks: it is the script coverage DejaVu does not have, and dropping a file into ``fonts/`` is the whole of adding it.
_REGULAR: Final = "DejaVuSans.ttf"
_BOLD: Final = "DejaVuSans-Bold.ttf"
_MONO: Final = "DejaVuSansMono.ttf"
_BUNDLED: Final = frozenset({_REGULAR, _BOLD, _MONO})

#: What a character no face in the stack can draw is printed as, so a reader sees a mark where a glyph would be rather
#: than a gap, and the report can count what it could not draw.
MARKER: Final = "?"


class FaceUnreadable(RuntimeError):
    """A font file the page needs is missing or is not a font this module can read."""


def _u16(data: bytes, at: int) -> int:
    return int(struct.unpack_from(">H", data, at)[0])


def _i16(data: bytes, at: int) -> int:
    return int(struct.unpack_from(">h", data, at)[0])


def _u32(data: bytes, at: int) -> int:
    return int(struct.unpack_from(">I", data, at)[0])


class Face:
    """One font file: its name, its metrics, and the characters it can draw.

    Only the tables a page of text needs are read. ``head`` gives the em and the bounding box, ``hhea`` and ``maxp`` the
    shape of the metric table, ``hmtx`` the advance of every glyph, ``cmap`` the characters, and ``name`` the name a PDF
    resource has to carry. Everything else in the file - outlines, hinting, layout features - is left to the reader
    that opens the file, which is why the file itself is what gets embedded.
    """

    def __init__(self, program: bytes, label: str) -> None:
        self.program = program
        self.label = label
        self._tables = self._read_tables(program, label)
        head = self._table("head")
        self.units_per_em = _u16(program, head + 18)
        if not self.units_per_em:
            raise FaceUnreadable(f"{label} declares an em of zero")
        self.bbox = (_i16(program, head + 36), _i16(program, head + 38),
                     _i16(program, head + 40), _i16(program, head + 42))
        hhea = self._table("hhea")
        self.ascent = _i16(program, hhea + 4)
        self.descent = _i16(program, hhea + 6)
        self._metrics_count = _u16(program, hhea + 34)
        self.num_glyphs = _u16(program, self._table("maxp") + 4)
        self.is_cff = "CFF " in self._tables
        if not self.is_cff and "glyf" not in self._tables:
            raise FaceUnreadable(f"{label} carries neither glyf nor CFF outlines")
        self.cap_height = self._cap_height()
        self.postscript_name = self._name(6) or Path(label).stem.replace(" ", "")
        self.version = self._name(5) or ""
        self._cmap = self._read_cmap()
        self._advances = self._read_advances()

    # --- the table directory and the tables this module reads

    def _read_tables(self, program: bytes, label: str) -> dict[str, int]:
        if len(program) < 12:
            raise FaceUnreadable(f"{label} is too short to be a font")
        count = _u16(program, 4)
        tables: dict[str, int] = {}
        for index in range(count):
            record = 12 + 16 * index
            if record + 16 > len(program):
                break
            tag = program[record:record + 4].decode("latin-1")
            offset = _u32(program, record + 8)
            length = _u32(program, record + 12)
            if offset + length > len(program):
                raise FaceUnreadable(f"{label} declares a {tag!r} table past the end of the file")
            tables[tag] = offset
        return tables

    def _table(self, tag: str) -> int:
        try:
            return self._tables[tag]
        except KeyError:  # a font without this table cannot be measured, so it cannot be drawn either
            raise FaceUnreadable(f"{self.label} has no {tag!r} table") from None

    def _cap_height(self) -> int:
        """The cap height from OS/2 when the font states one, else the ascender: a descriptor has to carry a number and
        the ascent is the honest stand-in."""
        offset = self._tables.get("OS/2")
        if offset is not None and _u16(self.program, offset) >= 2 and offset + 90 <= len(self.program):
            stated = _i16(self.program, offset + 88)
            if stated:
                return stated
        return self.ascent

    def _name(self, wanted: int) -> str:
        offset = self._tables.get("name")
        if offset is None:
            return ""
        count = _u16(self.program, offset + 2)
        strings = offset + _u16(self.program, offset + 4)
        for index in range(count):
            record = offset + 6 + 12 * index
            platform, encoding, _, name_id, length, at = struct.unpack_from(">HHHHHH", self.program, record)
            if name_id != wanted:
                continue
            raw = self.program[strings + at:strings + at + length]
            if platform == 3 or (platform == 0):
                return raw.decode("utf-16-be", "replace")
            if platform == 1:
                return raw.decode("latin-1", "replace")
        return ""

    def _read_advances(self) -> list[int]:
        """Every glyph's advance in font units. The metric table states the last advance once and leaves the glyphs
        after it to share it, which is why the count comes from hhea and not from the table's length."""
        offset = self._table("hmtx")
        advances = [_u16(self.program, offset + 4 * index) for index in range(self._metrics_count)]
        if self.num_glyphs > self._metrics_count:
            last = advances[-1] if advances else 0
            advances.extend([last] * (self.num_glyphs - self._metrics_count))
        return advances

    def _read_cmap(self) -> dict[int, int]:
        """Character to glyph, from the best subtable the font states: a full Unicode one when it has it, a BMP one
        otherwise. Formats 4 and 12 are the two a text font uses; a font that states neither cannot be drawn with."""
        offset = self._table("cmap")
        count = _u16(self.program, offset + 2)
        chosen: tuple[int, int] | None = None
        for index in range(count):
            platform, encoding, sub = struct.unpack_from(">HHI", self.program, offset + 4 + 8 * index)
            at = offset + sub
            fmt = _u16(self.program, at)
            if fmt == 12 and (platform, encoding) in ((3, 10), (0, 4), (0, 6)):
                chosen = (12, at)
                break
            if fmt == 4 and platform == 3 and encoding == 1 and chosen is None:
                chosen = (4, at)
        if chosen is None:
            raise FaceUnreadable(f"{self.label} states no Unicode cmap this module can read")
        fmt, at = chosen
        return self._cmap12(at) if fmt == 12 else self._cmap4(at)

    def _cmap12(self, at: int) -> dict[int, int]:
        mapping: dict[int, int] = {}
        groups = _u32(self.program, at + 12)
        for index in range(groups):
            record = at + 16 + 12 * index
            start, end, glyph = struct.unpack_from(">III", self.program, record)
            if end < start or end - start > 0x10FFFF:
                continue
            for code in range(start, end + 1):
                mapping[code] = glyph + (code - start)
        return mapping

    def _cmap4(self, at: int) -> dict[int, int]:
        mapping: dict[int, int] = {}
        segments = _u16(self.program, at + 6) // 2
        ends = at + 14
        starts = ends + 2 * segments + 2
        deltas = starts + 2 * segments
        offsets = deltas + 2 * segments
        for index in range(segments):
            end = _u16(self.program, ends + 2 * index)
            start = _u16(self.program, starts + 2 * index)
            delta = _i16(self.program, deltas + 2 * index)
            range_offset = _u16(self.program, offsets + 2 * index)
            if start == 0xFFFF:
                continue
            for code in range(start, end + 1):
                if range_offset == 0:
                    mapping[code] = (code + delta) & 0xFFFF
                else:
                    glyph_at = offsets + 2 * index + range_offset + 2 * (code - start)
                    if glyph_at + 2 > len(self.program):
                        continue
                    glyph = _u16(self.program, glyph_at)
                    if glyph:
                        mapping[code] = (glyph + delta) & 0xFFFF
        return mapping

    # --- what a caller asks a face

    def glyph(self, character: str) -> int:
        """The glyph for one character, or 0 when this face cannot draw it."""
        return self._cmap.get(ord(character), 0)

    def has(self, character: str) -> bool:
        return ord(character) in self._cmap

    def advance_em(self, glyph: int) -> float:
        """How far one glyph moves the pen, in ems."""
        if glyph < 0 or glyph >= len(self._advances):
            return 0.0
        return self._advances[glyph] / self.units_per_em

    def scaled_advance(self, glyph: int, size: float) -> float:
        return self.advance_em(glyph) * size


@dataclass(frozen=True)
class Stack:
    """The faces one role is drawn with, in the order a character is looked up in them.

    ``cell`` is the width of one monospace cell in ems, and it is set only for a code stack: it is what a character's
    advance is rounded up to a whole multiple of, so an ideograph occupies two cells rather than one and two thirds and
    the columns of a mixed line stay lined up.
    """

    faces: tuple[Face, ...]
    cell: float | None = None

    def resolve(self, character: str) -> tuple[Face, int] | None:
        """The face and glyph a character is drawn with, or None when no face in the stack has it."""
        for face in self.faces:
            glyph = face.glyph(character)
            if glyph:
                return face, glyph
        return None

    def advance(self, character: str, size: float) -> float:
        """How far the pen moves for one character, rounded to whole cells in a code stack."""
        resolved = self.resolve(character) or self.resolve(MARKER)
        if resolved is None:  # no face can draw even the marker: charge it a cell rather than nothing
            return (self.cell or 0.5) * size
        face, glyph = resolved
        width = face.scaled_advance(glyph, size)
        if not self.cell:
            return width
        # Rounded up to a whole cell, with a tolerance: a glyph within five per cent of a cell is one cell, so a
        # proportional face's lowercase letters do not double inside a monospace line, while an ideograph at a whole em
        # against a 0.6 em cell is two cells and nothing is ever narrower than the glyph it holds.
        cells = max(1, math.ceil(width / (self.cell * size) - 0.05))
        return cells * self.cell * size

    def width(self, text: str, size: float) -> float:
        return sum(self.advance(character, size) for character in text)

    def draws(self, character: str) -> bool:
        return self.resolve(character) is not None


@dataclass(frozen=True)
class MonoStack(Stack):
    """A code stack: the same faces, and a cell width that is always stated.

    ``Stack`` leaves the cell optional because a proportional stack has none, which is real behaviour in ``advance``. A
    code stack always measures one, so it says so in its own type, and the readers that need a cell - the code stack's
    own advance and the gutter - take it without asking whether it is there.
    """

    cell: float = field()  # redeclared with no default: a code stack cannot be built without its cell


@cache
def load(file_name: str) -> Face:
    """One face, read once and kept: a report lays out thousands of lines and the file does not change under them."""
    path = FONTS / file_name
    try:
        program = path.read_bytes()
    except OSError:  # the package is missing a file it ships, which is a packaging defect and not a report's problem
        raise FaceUnreadable(f"{path} is not readable") from None
    return Face(program, file_name)


def _fallback_files() -> tuple[str, ...]:
    """Every font file in ``fonts/`` that is not one of the three DejaVu faces: the script coverage DejaVu lacks.

    Named in a stable order so two runs lay a line out identically, and discovered rather than listed so adding a face
    is adding a file.
    """
    if not FONTS.is_dir():
        return ()
    return tuple(sorted(path.name for path in FONTS.iterdir()
                        if path.suffix.lower() in {".ttf", ".otf"} and path.name not in _BUNDLED))


@overload
def stack(bold: bool = False, *, mono: Literal[True]) -> MonoStack: ...


@overload
def stack(bold: bool = False, mono: bool = False) -> Stack: ...


@cache
def stack(bold: bool = False, mono: bool = False) -> Stack:
    """The faces one role is drawn with. A code stack carries its cell width, taken from the monospace face's own
    advance for a digit rather than from a constant, so the columns are measured and not assumed."""
    fallback = tuple(load(name) for name in _fallback_files())
    if mono:
        face = load(_MONO)
        return MonoStack((face, *fallback), cell=face.advance_em(face.glyph("0") or 1))
    if bold:
        return Stack((load(_BOLD), *fallback))
    return Stack((load(_REGULAR), *fallback))


def code_cell() -> float:
    """The width of one cell of the code face, in ems: what a code line and its gutter are measured in."""
    return stack(mono=True).cell


def undrawable(text: str, bold: bool = False, mono: bool = False) -> int:
    """How many characters of ``text`` no face in the stack can draw."""
    faces = stack(bold, mono)
    return sum(1 for character in text if not character.isspace() and not faces.draws(character))
