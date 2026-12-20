"""The PDF report, in the two halves it is made of.

``document`` turns the stored report body into lines, tables and sections, and knows nothing about paper. ``page`` lays
that document out on A4 and writes the file, and knows nothing about what a finding is. Everything that imported this
package before the split keeps importing it here: the names below are the module's own surface, re-exported so the split
is a change of file layout and not a change of API.
"""

from __future__ import annotations

from tracex.infrastructure.render.pdf.document import (
    BOTTOM,
    CHAR_WIDTH,
    CLOSING_LINE,
    CODE_SIZE,
    CONTENT_WIDTH,
    DEGRADE,
    ENFORCE,
    GUTTER_MARK,
    MARGIN,
    MONO_CHAR_WIDTH,
    NOT_RECORDED,
    PAGE_HEIGHT,
    PAGE_WIDTH,
    REPORT_SCHEMA_WITH_REASONS,
    SKIP,
    VERIFIED_BLOCK,
    VERIFIED_WORDS,
    Document,
    Line,
    Section,
    Table,
    build_document,
    file_name,
    utf8_name,
)
from tracex.infrastructure.render.pdf.document import _location as _location  # re-exported for the tests that read the helpers directly
from tracex.infrastructure.render.pdf.document import _reason_guarantee as _reason_guarantee
from tracex.infrastructure.render.pdf.document import _schema_version as _schema_version
from tracex.infrastructure.render.pdf.page import render, render_body

__all__ = [
    "BOTTOM", "CHAR_WIDTH", "CLOSING_LINE", "CODE_SIZE", "CONTENT_WIDTH", "DEGRADE", "ENFORCE", "GUTTER_MARK",
    "MARGIN", "MONO_CHAR_WIDTH", "NOT_RECORDED", "PAGE_HEIGHT", "PAGE_WIDTH", "REPORT_SCHEMA_WITH_REASONS", "SKIP",
    "VERIFIED_BLOCK", "VERIFIED_WORDS", "Document", "Line", "Section", "Table", "build_document", "file_name",
    "render", "render_body", "utf8_name",
]
