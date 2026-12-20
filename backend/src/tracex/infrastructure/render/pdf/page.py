"""The page: a document laid out on A4 and written as a PDF (TRX-05, ADR-029).

The layout is deliberately plain: A4, one column, a header with the scan on every page, page numbers in the footer, and
tables for the parts that are tabular. Nothing decorative is drawn and no section is invented: a part of the body with
nothing in it is left out rather than printed as an empty table.

A finding that carries a code block prints it under its detail, set in Courier with the file's line numbers in the gutter.
The block is drawn as one element: it moves to the next page whole rather than leaving its lead line behind.

This half reads the document half and never the other way round, so the content rules can be changed and read without
knowing anything about page breaks.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from typing import Final

from tracex.infrastructure.render.pdf.document import (
    BOTTOM,
    CHAR_WIDTH,
    CONTENT_WIDTH,
    MARGIN,
    MONO_CHAR_WIDTH,
    PAGE_HEIGHT,
    PAGE_WIDTH,
    Document,
    Line,
    Section,
    Table,
    build_document,
)

# --- the page layout and the file


@dataclass
class _Page:
    #: x, y, text, size, bold, mono: the mono flag chooses Courier, which is the only face whose columns line up.
    ops: list[tuple[float, float, str, float, bool, bool]] = field(default_factory=list)
    rules: list[tuple[float, float, float]] = field(default_factory=list)


def _wrap(text: str, width: float, size: float, bold: bool = False, mono: bool = False) -> list[str]:
    """Split one line into the pieces the page has room for.

    Prose breaks at spaces. A code line breaks at the column, not at a space: the spaces in a line of code are part of
    what it says, so moving a token down to the next piece would show the code as something other than it is. The
    advance is 0.6 em for Courier and an estimate of 0.5 em for Helvetica, so a block and the prose around it do not
    share a limit, which is the whole of what mono-aware wrapping means here.
    """
    if mono:
        limit = max(8, int(width / (size * MONO_CHAR_WIDTH)))
        if len(text) <= limit:
            return [text]
        return [text[start:start + limit] for start in range(0, len(text), limit)]
    limit = max(8, int(width / (size * CHAR_WIDTH * (1.06 if bold else 1.0))))
    if len(text) <= limit:
        return [text]
    lines: list[str] = []
    current = ""
    for word in text.split(" "):
        while len(word) > limit:  # one long token: split it rather than run off the page
            if current:
                lines.append(current)
                current = ""
            lines.append(word[:limit])
            word = word[limit:]
        candidate = f"{current} {word}".strip()
        if len(candidate) <= limit:
            current = candidate
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines or [""]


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
            self.page.ops.append((MARGIN, self.y, self.document.running_header, 9.0, False, False))
            self.y -= 14.0
            self.page.rules.append((self.y + 4.0, MARGIN, PAGE_WIDTH - MARGIN))
            self.y -= 8.0
            self._header_height = 0.0

    def _room(self, height: float) -> None:
        if self.y - height < BOTTOM:
            self._new_page()

    def _header(self) -> None:
        self.page.ops.append((MARGIN, self.y, self.document.title, 15.0, True, False))
        self.y -= 20.0
        for line in self.document.header:
            self.page.ops.append((MARGIN, self.y, line.text, 9.0, False, False))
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
        pieces = _wrap(line.text, CONTENT_WIDTH - line.indent, line.size, line.bold, line.mono)
        if line.keep_together:
            self._room(len(pieces) * (line.size + 3.5))
        for position, piece in enumerate(pieces):
            self._room(line.size + 4.0)
            # The gutter is drawn once, beside the first piece: a wrapped code line continues under the code, and its
            # number repeated against the tail would read as another line of the file.
            if position == 0 and line.gutter:
                self.page.ops.append((MARGIN, self.y, line.gutter, line.size, False, True))
            self.page.ops.append((left, self.y, piece, line.size, line.bold, line.mono))
            self.y -= line.size + 3.5

    def section(self, section: Section) -> None:
        self._room(60.0)
        if section.title:
            self.y -= 6.0
            self.page.ops.append((MARGIN, self.y, section.title, 12.5, True, False))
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
        self._row(table.columns, table.widths, 9.0, True)
        self.page.rules.append((self.y + 9.0, MARGIN, MARGIN + sum(table.widths)))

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
                self.page.ops.append((x, yy, piece, size, bold, False))
                yy -= size + 3.0
            x += width
        self.y = top - height

    def finish(self) -> list[_Page]:
        return self.pages


def _winansi() -> dict[str, int]:
    """Unicode to the byte WinAnsi prints it with, built from the codec that table is.

    The three base-14 faces this file writes declare ``/Encoding /WinAnsiEncoding``, which is CP1252 with two bytes
    named differently and the same meaning: 0xA0 is a space and 0xAD a hyphen. Reading the map out of the codec keeps
    the table honest without a hand-typed list of two hundred entries, and leaves the four undefined slots (0x81, 0x8D,
    0x8F, 0x90, 0x9D) out of it, which is what the encoding says they are.
    """
    mapping: dict[str, int] = {}
    for byte in range(32, 256):
        try:
            mapping.setdefault(bytes([byte]).decode("cp1252"), byte)
        except UnicodeDecodeError:
            continue
    return mapping


_WINANSI = _winansi()

#: What a character the faces cannot draw is printed as. It is visible and it is countable, which is what a reader
#: needs; the page cannot draw the character itself without a font that covers its script.
UNDRAWABLE: Final = "?"


def _escape(text: str) -> str:
    """The text as a PDF literal string in WinAnsi, which is what the three faces in this file declare.

    Three things happen to a character, in this order: the two parentheses and the backslash are escaped, because they
    end or alter a literal string; a character WinAnsi prints is written as the byte it prints with, so ``é``,
    ``—``, ``…`` and ``’`` reach the page as themselves instead of as question marks (ERR-02); and a character the
    encoding has no byte for - Arabic, CJK, and any script outside CP1252 - becomes ``?``.

    That last case is a real limit of a base-14 font and not a defect of this function: the faces are the ones every
    reader already has, and none of them carries a non-Latin script. ``undrawable`` counts what a caller would have to
    say on the page, and the report says it.
    """
    out: list[str] = []
    for ch in text:
        if ch in "()\\":
            out.append("\\" + ch)
        elif ch in _WINANSI:
            out.append(chr(_WINANSI[ch]))
        else:
            out.append(UNDRAWABLE)
    return "".join(out)


def undrawable(text: str) -> int:
    """How many characters of ``text`` the faces cannot draw: what a limitation line would have to name."""
    return sum(1 for ch in text if ch not in "()\\" and ch not in _WINANSI)


#: Helvetica's advance widths, in thousandths of an em, for the characters the footer and the page number are made of.
#: These are the standard-14 metrics every reader already has; nothing here is measured at run time because there is no
#: font file to measure.
_HELVETICA: Final = {
    " ": 278, "a": 556, "e": 556, "f": 278, "g": 556, "o": 556, "P": 667,
    **{digit: 556 for digit in "0123456789"},
}


def _text_width(text: str, size: float) -> float:
    """How wide a string sets, from the face's advance widths. A character the table does not carry is charged at the
    widest one it does, so the answer is never narrower than the text."""
    widest = max(_HELVETICA.values())
    return sum(_HELVETICA.get(ch, widest) for ch in text) / 1000.0 * size


def _content(page: _Page, footer: tuple[str, str]) -> str:
    parts = ["BT"]
    for x, y, text, size, bold, mono in page.ops:
        face = "F3" if mono else ("F2" if bold else "F1")
        parts.append(f"/{face} {size:.1f} Tf 1 0 0 1 {x:.2f} {y:.2f} Tm ({_escape(text)}) Tj")
    parts.append("ET")
    for y, x1, x2 in page.rules:
        parts.append(f"0.5 w 0.6 G {x1:.2f} {y:.2f} m {x2:.2f} {y:.2f} l S")
    parts.append(f"BT /F1 8 Tf 1 0 0 1 {MARGIN:.2f} 30.00 Tm ({_escape(footer[0])}) Tj ET")
    right = f"Page {footer[1]}"
    # Right-aligned from the face's own advance widths, not from a per-character guess: at 8 pt the guess was 4.0 points
    # per character while Helvetica's digits are 4.45, so a three-digit page count started further right than the room
    # it had and could run into the left footer text (IMP-43, UNC-11).
    parts.append(f"BT /F1 8 Tf 1 0 0 1 {PAGE_WIDTH - MARGIN - _text_width(right, 8.0):.2f} 30.00 Tm "
                 f"({_escape(right)}) Tj ET")
    return "\n".join(parts)


def render(document: Document) -> bytes:
    """The document as PDF bytes. Uncompressed, so a reader (and a test) can find the text it was given."""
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

    catalog = add(b"")
    pages_obj = add(b"")
    font_regular = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    font_bold = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
    # The third face is the one a code block needs. A base-14 font is a name the reader already has, so the file stays
    # a few kilobytes and still carries a monospaced face on every reader that can open a PDF at all.
    font_mono = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>")
    page_ids: list[int] = []
    for number, page in enumerate(pages, start=1):
        stream = _content(page, (document.footer_left, f"{number} of {len(pages)}")).encode("latin-1", "replace")
        content_id = add(b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream")
        page_ids.append(add(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_WIDTH:.2f} {PAGE_HEIGHT:.2f}] "
            f"/Resources << /Font << /F1 {font_regular} 0 R /F2 {font_bold} 0 R /F3 {font_mono} 0 R >> >> "
            f"/Contents {content_id} 0 R >>".encode()))
    objects[catalog - 1] = b"<< /Type /Catalog /Pages 2 0 R >>"
    kids = " ".join(f"{pid} 0 R" for pid in page_ids).encode()
    objects[pages_obj - 1] = b"<< /Type /Pages /Kids [" + kids + b"] /Count " + str(len(page_ids)).encode() + b" >>"

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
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
UNDRAWN_NOTE: Final = ("{count} {characters} in this report {is_are} printed as '{mark}' because the PDF's built-in "
                       "fonts carry no glyph for their script. The JSON export of the same report carries the text as "
                       "stored.")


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
    """How many characters the three faces cannot draw. What ``UNDRAWN_NOTE`` names, and what IMP-02 counts."""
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


def render_body(body: str) -> bytes:
    """The stored report body (the exact JSON string the run published) as a PDF."""
    return render(build_document(json.loads(body)))
