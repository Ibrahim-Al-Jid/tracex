"""The page: a document laid out on A4 and written as a PDF (TRX-05, ADR-029).

The layout is deliberately plain: A4, one column, a header with the scan on every page, page numbers in the footer, and
tables for the parts that are tabular. Nothing decorative is drawn and no section is invented: a part of the body with
nothing in it is left out rather than printed as an empty table.

A finding that carries a code block prints it under its detail, set in a monospace face with the file's line numbers in
the gutter. The block is drawn as one element: it moves to the next page whole rather than leaving its lead line behind.

Every width on the page comes from the font file the text is set in - see ``typeface`` for what that means and
``fonts/README.md`` for where the faces came from. The three base-14 faces this module used to write are gone with the
half-em estimate that went with them, and a script the page can draw is drawn rather than marked.

This half reads the document half and never the other way round, so the content rules can be changed and read without
knowing anything about page breaks.
"""

from __future__ import annotations

import json
import zlib
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Final

from tracex.infrastructure.render.pdf import arabic
from tracex.infrastructure.render.pdf.document import (
    BOTTOM,
    CONTENT_WIDTH,
    MARGIN,
    PAGE_HEIGHT,
    PAGE_WIDTH,
    Document,
    Line,
    Section,
    Table,
    build_document,
)
from tracex.infrastructure.render.pdf.typeface import (
    MARKER,
    Face,
    Stack,
    stack,
)

#: What a character no face in the stack can draw is printed as. It is visible and it is countable, which is what a
#: reader needs; the page cannot draw a character no embedded font carries.
UNDRAWABLE: Final = MARKER

# --- the page layout and the file


@dataclass
class _Page:
    #: x, y, text, size, bold, mono: what to draw, where, and in which of the three roles. ``text`` is already in the
    #: order the eye reads it, so a right-to-left line arrives here reversed and shaped.
    ops: list[tuple[float, float, str, float, bool, bool]] = field(default_factory=list)
    rules: list[tuple[float, float, float]] = field(default_factory=list)


def _faces(bold: bool, mono: bool) -> Stack:
    return stack(bold, mono)


def _wrap(text: str, width: float, size: float, bold: bool = False, mono: bool = False) -> list[str]:
    """Split one line into the pieces the page has room for, measured in the face it will be set in.

    Prose breaks at spaces. A code line breaks at the column, not at a space: the spaces in a line of code are part of
    what it says, so moving a token down to the next piece would show the code as something other than it is. The column
    is a width, not a character count: in a code stack each character's advance is rounded to whole cells, so a line of
    ideographs fills the same width as a line of Latin letters rather than overrunning it.
    """
    faces = _faces(bold, mono)
    if mono:
        if faces.width(text, size) <= width:
            return [text]
        pieces: list[str] = []
        current = ""
        for character in text:
            if current and faces.width(current + character, size) > width:
                pieces.append(current)
                current = character
            else:
                current += character
        if current:
            pieces.append(current)
        return pieces or [""]
    if faces.width(text, size) <= width:
        return [text]
    lines: list[str] = []
    current = ""
    for word in text.split(" "):
        while faces.width(word, size) > width:  # one long token: split it rather than run off the page
            if current:
                lines.append(current)
                current = ""
            cut = ""
            for character in word:
                if cut and faces.width(cut + character, size) > width:
                    break
                cut += character
            lines.append(cut)
            word = word[len(cut):]
        candidate = f"{current} {word}".strip()
        if faces.width(candidate, size) <= width:
            current = candidate
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines or [""]


def _text_width(text: str, size: float, bold: bool = False, mono: bool = False) -> float:
    """How wide a string sets, from the advance widths of the faces it is drawn in."""
    return _faces(bold, mono).width(text, size)


class _Layout:
    def __init__(self, document: Document) -> None:
        self.document = document
        self.page = _Page()
        self.pages: list[_Page] = [self.page]
        self.y = PAGE_HEIGHT - MARGIN
        self._header_height = 0.0

    def _new_page(self) -> None:
        self.page = _Page()
        self.pages.append(self.page)
        self.y = PAGE_HEIGHT - MARGIN
        if self.document.running_header:
            self._place(MARGIN, self.document.running_header, 9.0)
            self.y -= 14.0
            self.page.rules.append((self.y + 4.0, MARGIN, PAGE_WIDTH - MARGIN))
            self.y -= 8.0
            self._header_height = 0.0

    def _place(self, left: float, text: str, size: float, bold: bool = False, mono: bool = False,
               width: float = CONTENT_WIDTH) -> None:
        """One string at its own x, in the order the eye reads it, right-aligned when the line runs right to left."""
        drawn, rtl = arabic.visual(text)
        x = left
        if rtl:
            x = left + width - _faces(bold, mono).width(drawn, size)
        self.page.ops.append((x, self.y, drawn, size, bold, mono))

    def _room(self, height: float) -> None:
        if self.y - height < BOTTOM:
            self._new_page()

    def _header(self) -> None:
        self._place(MARGIN, self.document.title, 15.0, True)
        self.y -= 20.0
        for line in self.document.header:
            self._place(MARGIN, line.text, 9.0)
            self.y -= 12.0
        self.page.rules.append((self.y + 6.0, MARGIN, PAGE_WIDTH - MARGIN))
        self.y -= 10.0
        self._header_height = PAGE_HEIGHT - MARGIN - self.y

    def _height(self, line: Line) -> float:
        """How tall a line will be once wrapped, so a block can be measured before any of it is drawn."""
        if not line.text:
            return 6.0
        return len(_wrap(line.text, CONTENT_WIDTH - line.indent, line.size, line.bold, line.mono)) * (line.size + 3.5)

    def _line(self, line: Line) -> None:
        if not line.text:
            self.y -= 6.0
            return
        left = MARGIN + line.indent
        width = CONTENT_WIDTH - line.indent
        pieces = _wrap(line.text, width, line.size, line.bold, line.mono)
        if line.keep_together:
            self._room(len(pieces) * (line.size + 3.5))
        for position, piece in enumerate(pieces):
            self._room(line.size + 4.0)
            # The gutter is drawn once, beside the first piece: a wrapped code line continues under the code, and its
            # number repeated against the tail would read as another line of the file.
            if position == 0 and line.gutter:
                self.page.ops.append((MARGIN, self.y, line.gutter, line.size, False, True))
            self._place(left, piece, line.size, line.bold, line.mono, width)
            self.y -= line.size + 3.5

    def section(self, section: Section) -> None:
        self._room(60.0)
        if section.title:
            self.y -= 6.0
            self._place(MARGIN, section.title, 12.5, True)
            self.y -= 16.0
        index = 0
        while index < len(section.lines):
            line = section.lines[index]
            if line.block is None:
                self._line(line)
                index += 1
                continue
            end = index
            while end < len(section.lines) and section.lines[end].block == line.block:
                end += 1
            run = section.lines[index:end]
            # A code block is one element: its lead line, its lines and its note move to the next page together, because
            # a lead line on one page and the code it names on the next is worse than a gap. A block taller than an
            # empty page cannot be kept whole anywhere, so it splits by line rather than running off the paper.
            height = sum(self._height(item) for item in run)
            if height < PAGE_HEIGHT - MARGIN - BOTTOM:
                self._room(height)
            for item in run:
                self._line(item)
            index = end
        for table in section.tables:
            self.table(table)

    def table(self, table: Table) -> None:
        self._room(40.0)
        self._table_head(table)
        for row in table.rows:
            # A row that does not fit moves the table to a new page, and the headings go with it: a reader on page 2
            # must be able to tell what the columns are.
            if self.y - self._row_height(row, table.widths, 8.5, False) < BOTTOM:
                self._new_page()
                self._table_head(table)
            self._row(row, table.widths, 8.5, False)

    def _table_head(self, table: Table) -> None:
        """The column headings, set as large as the narrowest column allows.

        A heading that does not fit its column wraps mid-word - "Confidenc e" - which reads as a mistake and is one. The
        size is chosen from the faces rather than fixed: with a wider face than the one the widths were chosen for, the
        heading gets smaller instead of breaking.
        """
        size = 9.0
        while size > 7.0 and any(_faces(True, False).width(cell, size) > width - 6.0
                                 for cell, width in zip(table.columns, table.widths, strict=True)):
            size -= 0.5
        self._row(table.columns, table.widths, size, True)
        self.page.rules.append((self.y + size, MARGIN, MARGIN + sum(table.widths)))

    def _row_height(self, cells: tuple[str, ...], widths: tuple[float, ...], size: float, bold: bool) -> float:
        wrapped = [_wrap(cell, width - 6.0, size, bold) for cell, width in zip(cells, widths, strict=True)]
        return max(len(w) for w in wrapped) * (size + 3.0) + 4.0

    def _row(self, cells: tuple[str, ...], widths: tuple[float, ...], size: float, bold: bool) -> None:
        wrapped = [_wrap(cell, width - 6.0, size, bold) for cell, width in zip(cells, widths, strict=True)]
        height = self._row_height(cells, widths, size, bold)
        self._room(height)
        top = self.y
        x = MARGIN
        for lines, width in zip(wrapped, widths, strict=True):
            yy = top
            for piece in lines:
                drawn, _ = arabic.visual(piece)
                self.page.ops.append((x, yy, drawn, size, bold, False))
                yy -= size + 3.0
            x += width
        self.y = top - height

    def finish(self) -> list[_Page]:
        return self.pages


def undrawable(text: str, bold: bool = False, mono: bool = False) -> int:
    """How many characters of ``text`` the embedded faces cannot draw: what a limitation line would have to name."""
    faces = _faces(bold, mono)
    return sum(1 for character in text if not faces.draws(character))


def _encode(text: str, size: float, bold: bool, mono: bool,
            resources: dict[Face, str], glyphs: dict[Face, dict[int, str]]) -> list[tuple[str, float, str]]:
    """One drawn string as the runs a PDF writes: the resource, the x offset, and the glyph ids in hex.

    A run is the longest stretch of characters that share a face, which is what a fallback chain produces when a line
    mixes scripts. The offsets are measured in the same advances the wrapping used, so where a run starts is where the
    layout said it starts.
    """
    faces = _faces(bold, mono)
    runs: list[tuple[str, float, str]] = []
    offset = 0.0
    current: Face | None = None
    hexes: list[str] = []
    start = 0.0
    for character in text:
        resolved = faces.resolve(character) or faces.resolve(UNDRAWABLE)
        if resolved is None:  # no face draws even the marker, which a font with a cmap always can
            offset += faces.advance(character, size)
            continue
        face, glyph = resolved
        if face not in resources:  # first use of a face names its resource, in the order the document meets it
            resources[face] = f"F{len(resources) + 1}"
        if face is not current and hexes and current is not None:
            runs.append((resources[current], start, "".join(hexes)))
            hexes = []
            start = offset
        if face is not current:
            start = offset
        current = face
        hexes.append(f"{glyph:04X}")
        # What the glyph stands for, not the shape it was drawn in: a reader selecting Arabic text gets the letters
        # that were stored rather than the presentation forms the page draws with.
        glyphs.setdefault(face, {})[glyph] = arabic.original(character) if faces.draws(character) else UNDRAWABLE
        offset += faces.advance(character, size)
    if hexes and current is not None:
        runs.append((resources[current], start, "".join(hexes)))
    return runs


def _content(page: _Page, footer: tuple[str, str], resources: dict[Face, str],
             glyphs: dict[Face, dict[int, str]]) -> str:
    parts = ["BT"]
    for x, y, text, size, bold, mono in page.ops:
        for resource, offset, hexes in _encode(text, size, bold, mono, resources, glyphs):
            parts.append(f"/{resource} {size:.1f} Tf 1 0 0 1 {x + offset:.2f} {y:.2f} Tm <{hexes}> Tj")
    parts.append("ET")
    for y, x1, x2 in page.rules:
        parts.append(f"0.5 w 0.6 G {x1:.2f} {y:.2f} m {x2:.2f} {y:.2f} l S")
    _foot(parts, MARGIN, footer[0], resources, glyphs)
    right = f"Page {footer[1]}"
    # Right-aligned from the face's own advance widths, so a three-digit page count starts where its width says it
    # starts and cannot drift into the left footer text (IMP-43, UNC-11).
    _foot(parts, PAGE_WIDTH - MARGIN - _text_width(right, 8.0), right, resources, glyphs)
    return "\n".join(parts)


def _foot(parts: list[str], x: float, text: str, resources: dict[Face, str], glyphs: dict[Face, dict[int, str]]) -> None:
    for resource, offset, hexes in _encode(text, 8.0, False, False, resources, glyphs):
        parts.append(f"BT /{resource} 8 Tf 1 0 0 1 {x + offset:.2f} 30.00 Tm <{hexes}> Tj ET")


def _to_unicode(glyphs: dict[int, str]) -> bytes:
    """The map from glyph id back to the character it draws, so a reader can copy the text and search it.

    A PDF whose text is written as glyph ids carries no text a person can select without this table: the page would look
    right and be a picture of a page. One entry per glyph the document uses.
    """
    entries = sorted(glyphs.items())
    lines = ["/CIDInit /ProcSet findresource begin", "12 dict begin", "begincmap",
             "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def",
             "/CMapName /Adobe-Identity-UCS def", "/CMapType 2 def", "1 begincodespacerange",
             "<0000> <FFFF>", "endcodespacerange"]
    for start in range(0, len(entries), 100):
        block = entries[start:start + 100]
        lines.append(f"{len(block)} beginbfchar")
        for glyph, character in block:
            # UTF-16BE, which is what a bfchar target is: one character, or the two that stand for one above the BMP,
            # or the two letters a ligature stands for.
            target = character.encode("utf-16-be").hex().upper()
            lines.append(f"<{glyph:04X}> <{target}>")
        lines.append("endbfchar")
    lines += ["endcmap", "CMapName currentdict /CMap defineresource pop", "end", "end"]
    return "\n".join(lines).encode("ascii")


def _descriptor(face: Face, file_object: int, key: str) -> bytes:
    scale = 1000.0 / face.units_per_em
    x0, y0, x1, y1 = (round(value * scale) for value in face.bbox)
    return (f"<< /Type /FontDescriptor /FontName /{face.postscript_name} /Flags 32 "
            f"/FontBBox [{x0} {y0} {x1} {y1}] /ItalicAngle 0 /Ascent {round(face.ascent * scale)} "
            f"/Descent {round(face.descent * scale)} /CapHeight {round(face.cap_height * scale)} /StemV 80 "
            f"/{key} {file_object} 0 R >>").encode("ascii")


def _font(add: Callable[[bytes], int], face: Face, used: dict[int, str]) -> int:
    """One embedded face as the objects a page names, returning the resource object.

    The file is embedded whole, not subset: the report's text is not known when the face is written, and a subset would
    be a modification of the font - which the licence allows only under a rename, and which would make the bytes in the
    repository stop being the bytes upstream published.
    """
    program = face.program
    # Compressed: the face is embedded whole, and a report's own streams stay readable, but a font program is the one
    # thing in the file that gains nothing from being legible. 1.8 MB of three faces becomes 0.7 MB.
    packed = zlib.compress(program, 9)
    if face.is_cff:
        stream = add(b"<< /Length " + str(len(packed)).encode() + b" /Filter /FlateDecode /Subtype /OpenType >>"
                     b"\nstream\n" + packed + b"\nendstream")
        key = "FontFile3"
        subtype = "/CIDFontType0"
    else:
        stream = add(b"<< /Length " + str(len(packed)).encode() + b" /Filter /FlateDecode /Length1 "
                     + str(len(program)).encode() + b" >>\nstream\n" + packed + b"\nendstream")
        key = "FontFile2"
        subtype = "/CIDFontType2"
    descriptor = add(_descriptor(face, stream, key))
    widths = " ".join(f"{glyph} [{round(face.advance_em(glyph) * 1000)}]"
                      for glyph in sorted(used) if glyph < face.num_glyphs)
    descendant = add((f"<< /Type /Font /Subtype {subtype} /BaseFont /{face.postscript_name} "
                      f"/CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> "
                      f"/FontDescriptor {descriptor} 0 R /DW 1000 /W [{widths}] "
                      + ("/CIDToGIDMap /Identity >>" if not face.is_cff else ">>")).encode("ascii"))
    table = add(b"<< /Length " + str(len(cmap := _to_unicode(used))).encode() + b" >>\nstream\n" + cmap
                + b"\nendstream")
    return add((f"<< /Type /Font /Subtype /Type0 /BaseFont /{face.postscript_name} /Encoding /Identity-H "
                f"/DescendantFonts [{descendant} 0 R] /ToUnicode {table} 0 R >>").encode("ascii"))


def render(document: Document) -> bytes:
    """The document as PDF bytes.

    The streams are uncompressed, so a reader (and a test) can find the text it was given: the content is glyph ids, but
    the ToUnicode table beside each face maps every one of them back to its character.
    """
    count = undrawn(document)
    if count:  # the note is ASCII, so adding it does not change the count it reports
        document = _noted(document, count)
    layout = _Layout(document)
    layout._header()
    for section in document.sections:
        layout.section(section)
    pages = layout.finish()

    objects: list[bytes] = []

    def add(payload: bytes) -> int:
        objects.append(payload)
        return len(objects)

    resources: dict[Face, str] = {}
    glyphs: dict[Face, dict[int, str]] = {}
    streams: list[bytes] = []
    for number, page in enumerate(pages, start=1):
        text = _content(page, (document.footer_left, f"{number} of {len(pages)}"), resources, glyphs)
        streams.append(text.encode("ascii"))

    catalog = add(b"")
    pages_obj = add(b"")
    fonts = {face: _font(add, face, glyphs.get(face, {})) for face in resources}
    page_ids: list[int] = []
    for stream in streams:
        content_id = add(b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream")
        font_dict = " ".join(f"/{name} {fonts[face]} 0 R" for face, name in resources.items())
        page_ids.append(add(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_WIDTH:.2f} {PAGE_HEIGHT:.2f}] "
            f"/Resources << /Font << {font_dict} >> >> /Contents {content_id} 0 R >>".encode("ascii")))
    objects[catalog - 1] = b"<< /Type /Catalog /Pages 2 0 R >>"
    kids = " ".join(f"{pid} 0 R" for pid in page_ids).encode("ascii")
    objects[pages_obj - 1] = b"<< /Type /Pages /Kids [" + kids + b"] /Count " + str(len(page_ids)).encode() + b" >>"

    out = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = []
    for number, payload in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + payload + b"\nendobj\n"
    xref_at = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode() + b"0000000000 65535 f \n"
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += (f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_at}\n%%EOF\n").encode()
    return bytes(out)


#: What the page says when it had to mark characters it could not draw. One sentence, in the limitations, so a file
#: never quietly prints a project's own name as question marks with nothing to say about it (IMP-02). The JSON export
#: carries the text itself, which is what makes the statement checkable rather than a promise.
UNDRAWN_NOTE: Final = ("{count} {characters} in this report {is_are} printed as '{mark}' because the fonts the report "
                       "is set in carry no glyph for their script. The JSON export of the same report carries the text "
                       "as stored.")


def _drawn_text(document: Document) -> list[str]:
    """Every string the page will write, in the order it writes them: what the count has to be taken over.

    Taken over the document and not over the body: the body carries keys, digests and identifiers the page never prints,
    so counting there would report characters nobody was ever going to see.
    """
    text = [document.title, document.footer_left, document.running_header]
    text.extend(line.text for line in document.header)
    for section in document.sections:
        text.append(section.title)
        text.extend(line.text for line in section.lines)
        for table in section.tables:
            text.extend(table.columns)
            text.extend(cell for row in table.rows for cell in row)
    return text


def undrawn(document: Document) -> int:
    """How many characters the embedded faces cannot draw. What ``UNDRAWN_NOTE`` names, and what IMP-02 counts."""
    return sum(undrawable(piece) for piece in _drawn_text(document))


def _noted(document: Document, count: int) -> Document:
    """The document with the note about undrawable characters added to its limitations.

    Added to the last section when that is the limitations, so the reader meets it where the report already lists what it
    could not do; otherwise as a section of its own at the end.
    """
    one = count == 1
    line = Line(UNDRAWN_NOTE.format(count=count, characters="character" if one else "characters",
                                    is_are="is" if one else "are", mark=UNDRAWABLE))
    if document.sections and document.sections[-1].title == "Limitations":
        last = document.sections[-1]
        return replace(document, sections=(*document.sections[:-1], replace(last, lines=(*last.lines, line))))
    return replace(document, sections=(*document.sections, Section("Limitations", lines=(line,))))


def page_texts(document: Document) -> list[list[str]]:
    """The strings the page draws, page by page, in the order they are drawn.

    The PDF carries glyph ids, so a test that wants to know what a reader will see asks here rather than searching the
    bytes: this is the same layout the file is written from.
    """
    count = undrawn(document)
    if count:
        document = _noted(document, count)
    layout = _Layout(document)
    layout._header()
    for section in document.sections:
        layout.section(section)
    return [[op[2] for op in page.ops] for page in layout.finish()]


def render_body(body: str) -> bytes:
    """The stored report body (the exact JSON string the run published) as a PDF."""
    return render(build_document(json.loads(body)))
