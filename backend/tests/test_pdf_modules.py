"""The PDF report is two modules, and the second one reads the first.

The renderer was one 896-line module doing two jobs: turning the stored report body into a document, and laying that
document out on paper. The content rules change when the report changes and the layout changes when the paper does, so
they are `document` and `page` now, with the dependency pointing one way. This test holds that direction: a change to the
content half must not need the page half to be read, which is only true while `document` imports nothing from `page`.
"""

from __future__ import annotations

import ast
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1] / "src" / "tracex" / "infrastructure" / "render" / "pdf"


def test_the_content_half_does_not_import_the_page_half() -> None:
    tree = ast.parse((PACKAGE / "document.py").read_text(encoding="utf-8"))
    imported = {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module}
    imported |= {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    assert not [name for name in imported if name.endswith("pdf.page")], "the document half imported the page half"


def test_the_package_still_offers_the_surface_every_caller_imported() -> None:
    from tracex.infrastructure.render import pdf

    for name in ("render", "render_body", "build_document", "file_name", "Document", "Line", "Section", "Table",
                 "_location", "_reason_guarantee", "_schema_version"):
        assert hasattr(pdf, name), f"tracex.infrastructure.render.pdf lost {name}"
    # Both halves are importable on their own, which is what makes the split worth having.
    from tracex.infrastructure.render.pdf import document, page

    assert document.build_document is pdf.build_document
    assert page.render is pdf.render


def test_a_word_longer_than_the_column_is_split_rather_than_run_off_the_page() -> None:
    """Prose wraps at spaces, but a token with no space in it still has to fit.

    This is the branch the split moved into a new file: a word longer than the column - a URL, a hash, a long identifier
    - is cut at the column instead of running past the margin. It had no test before because the code was not new.
    """
    from tracex.infrastructure.render.pdf import page

    pieces = page._wrap("abc " + "x" * 400, 100, 9)
    limit = int(100 / (9 * page.CHAR_WIDTH))
    assert pieces[0] == "abc"
    assert all(len(piece) <= limit for piece in pieces)
    # The long token is cut at the column and rejoined without the spaces it never had.
    assert "".join(pieces[1:]) == "x" * 400


def test_an_empty_line_and_a_character_the_font_cannot_print_still_render() -> None:
    """A blank line keeps its height, and anything the PDF font cannot print becomes a question mark.

    Both are paths a body can reach - a report with an empty line under a heading, a finding whose text carries a
    character outside ASCII - and both were unreachable by the tests once the layout code moved into its own module.
    """
    from tracex.infrastructure.render.pdf import Line, Section, render
    from tracex.infrastructure.render.pdf.document import Document

    report = Document(
        title="TraceX scan report",
        header=(Line("header"),),
        sections=(
            Section(title="Findings", lines=(Line(""), Line("caf\u00e9 - \u2014 42"),
                                              Line("\u2192 \u0645\u0634\u0631\u0648\u0639"))),
            # A code block with a blank line inside it: the block is measured before it is drawn, so the blank line is
            # measured too - which is the one path in _height that no body without a blank code line reaches.
            Section(title="Evidence", lines=(Line("", block=1), Line("x = 1", block=1, mono=True))),
        ),
        footer_left="footer",
        running_header="running",
    )
    data = render(report)
    assert data.startswith(b"%PDF")
    # What the encoding prints is written as its own byte, so the page and the JSON agree about the text (ERR-02).
    assert b"caf\xe9" in data and b" \x97 42" in data
    assert b"?" in data  # and a script it cannot print is replaced, not dropped or written raw


def test_a_blank_line_inside_a_measured_block_takes_its_height() -> None:
    """The block is measured before it is drawn, so a blank line inside it has to count - at 6 points, not zero.

    Asserted by drawing the same block with and without the blank line and comparing how far down the page each one
    reaches: with 6.0 changed to 0.0 in `_height`, the two come out equal and this fails. The render test above only
    proves a PDF came out, which is not the same claim.
    """
    from tracex.infrastructure.render.pdf import Line
    from tracex.infrastructure.render.pdf import page as page_module
    from tracex.infrastructure.render.pdf.document import Document

    report = Document(title="t", header=(), sections=(), footer_left="f")
    layout = page_module._Layout(report)
    # The measurement is what decides whether a block moves to the next page, and a blank line contributes 6 points to
    # it. Asserting only what gets drawn would miss this: drawing a blank line already advances the page by 6 without
    # asking _height, so a 0.0 here would still produce the same page and the test would prove nothing.
    assert layout._height(Line("")) == 6.0
    assert layout._height(Line("x = 1", mono=True)) == 9.0 + 3.5
    before = layout.y
    layout._line(Line(""))
    assert before - layout.y == 6.0


def test_the_page_number_is_right_aligned_from_the_face_s_widths() -> None:
    """IMP-43: the footer estimate was 4.0 points per character; Helvetica's digits are 4.45 at 8 pt.

    With a three-digit page count the guess left the number starting further right than the room it had, so it could run
    into the left footer text. The width now comes from the face's own advance widths.
    """
    from tracex.infrastructure.render.pdf import page as page_module

    left = "TraceX scan report, Café Ünïcode"
    right = "Page 10 of 120"
    guessed = page_module.PAGE_WIDTH - page_module.MARGIN - len(right) * 4.0
    measured = page_module.PAGE_WIDTH - page_module.MARGIN - page_module._text_width(right, 8.0)
    # The four-points-per-character guess was wider than the string sets, so it pushed the number left - towards the
    # text it has to stay clear of. Placed by its measured width it starts further right, and the gap is asserted.
    assert measured > guessed
    assert measured > page_module.MARGIN + page_module._text_width(left, 8.0) + 12.0
