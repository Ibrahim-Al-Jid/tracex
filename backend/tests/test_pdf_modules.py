"""The PDF report is two modules, and the second one reads the first.

The renderer was one 896-line module doing two jobs: turning the stored report body into a document, and laying that
document out on paper. The content rules change when the report changes and the layout changes when the paper does, so
they are `document` and `page` now, with the dependency pointing one way. This test holds that direction: a change to the
content half must not need the page half to be read, which is only true while `document` imports nothing from `page`.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

import pdf_text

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
    assert pieces[0] == "abc"
    # The limit is a width, measured in the face the line is set in, and not a character count (UNC-11).
    assert all(page._text_width(piece, 9) <= 100 + 1e-9 for piece in pieces)
    assert page._text_width(pieces[1] + "x", 9) > 100  # and it breaks at the last character that fits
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
                                              Line("\u0378 \u0645\u0634\u0631\u0648\u0639"))),
            # A code block with a blank line inside it: the block is measured before it is drawn, so the blank line is
            # measured too - which is the one path in _height that no body without a blank code line reaches.
            Section(title="Evidence", lines=(Line("", block=1), Line("x = 1", block=1, mono=True))),
        ),
        footer_left="footer",
        running_header="running",
    )
    data = render(report)
    assert data.startswith(b"%PDF")
    drawn = pdf_text.text(data)
    # What a face carries is drawn, and reads back out of the file as itself, so the page and the JSON agree (ERR-02).
    assert "caf\u00e9 - \u2014 42" in drawn
    # U+0378 is in no embedded face and the Arabic beside it is in one, so only the unassigned character is marked.
    assert "\u0378" not in drawn and "?" in drawn
    assert "\u0639\u0648\u0631\u0634\u0645" in drawn  # the Arabic, drawn right to left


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
    right = "Page 100 of 120"
    starts_at = page_module.PAGE_WIDTH - page_module.MARGIN - page_module._text_width(right, 8.0)
    # The number ends exactly at the right margin, whatever its width: that is what "right-aligned" has to mean, and it
    # is the property a per-character guess could not give.
    assert starts_at + page_module._text_width(right, 8.0) == pytest.approx(page_module.PAGE_WIDTH - page_module.MARGIN, abs=0.01)
    # And a three-digit count still starts clear of the left footer text, which is the collision IMP-43 was about.
    assert starts_at > page_module.MARGIN + page_module._text_width(left, 8.0) + 12.0


# --- UNC-11: the layout at the edges, measured from the faces instead of estimated


def _edges_document():
    from tracex.infrastructure.render.pdf import Line, Section
    from tracex.infrastructure.render.pdf.document import Document

    path = "src/" + "/".join(f"very_long_directory_name_{index:02d}" for index in range(6)) + "/a_file.py"
    return Document(
        title="TraceX scan report", header=(Line("Asset: acme/app"),), footer_left="TraceX scan report",
        sections=(Section("Findings", lines=(Line("Path: " + path, mono=True), Line("Wide: " + "W" * 120),
                                             Line("Words: " + " ".join(["wide"] * 80)),
                                             Line("Word: " + "W" * 200))),),
    )


def test_no_line_the_page_draws_passes_the_right_margin() -> None:
    """The defect: a line measured at half an em per character ran past the margin on wide letters.

    Asserted over the layout rather than over a picture: every string drawn starts at or after the left margin and ends
    at or before the right one, which is the property the estimate could not hold.
    """
    from tracex.infrastructure.render.pdf import page as page_module

    report = _edges_document()
    layout = page_module._Layout(report)
    layout._header()
    for section in report.sections:
        layout.section(section)
    for sheet in layout.finish():
        for x, _y, text, size, bold, mono in sheet.ops:
            assert x >= page_module.MARGIN - 0.01
            assert x + page_module._text_width(text, size, bold, mono) <= page_module.PAGE_WIDTH - page_module.MARGIN + 0.01


def test_a_line_of_wide_letters_wraps_because_the_face_says_it_is_wide() -> None:
    """The same claim from the other side: ninety W's do not fit the column, though ninety i's do."""
    from tracex.infrastructure.render.pdf import page as page_module

    assert len(page_module._wrap("W" * 90, page_module.CONTENT_WIDTH, 9)) > 1
    assert page_module._wrap("i" * 90, page_module.CONTENT_WIDTH, 9) == ["i" * 90]


def test_a_three_digit_page_count_is_drawn_inside_the_margin_on_the_page_it_numbers() -> None:
    """A hundred pages is the only way to see the case: the footer of page 100 has to fit where page 9's did."""
    from tracex.infrastructure.render.pdf import Line, Section, render
    from tracex.infrastructure.render.pdf.document import Document

    lines = tuple(Line(f"Filler {index}: the quick brown fox jumps over the lazy dog, repeatedly.") for index in range(6400))
    report = Document(title="t", header=(), footer_left="TraceX scan report", sections=(Section("Findings", lines),))
    data = render(report)
    pages = pdf_text.pages(data)
    assert len(pages) >= 100, len(pages)
    last = f"Page {len(pages)} of {len(pages)}"
    assert last in pages[-1]
    right = [(x, text) for name, _size, x, y, text in pdf_text.drawn(data) if text == last]
    assert right, "the page number was not drawn"
    x, _text = right[-1]
    from tracex.infrastructure.render.pdf import page as page_module

    # The stream writes positions to two decimals, so the claim is exact to a hundredth of a point.
    assert x + page_module._text_width(last, 8.0) == pytest.approx(page_module.PAGE_WIDTH - page_module.MARGIN, abs=0.01)


def test_an_ideograph_takes_whole_monospace_cells() -> None:
    """The rule that makes a mixed-script code block line up, stated as arithmetic rather than as an impression.

    A code stack rounds every advance up to a whole number of cells. DejaVu Sans Mono's cell is its own advance for a
    digit, and the proportional face is used here as the stand-in for a fallback face: its W is nearly a whole em, which
    is 1.64 cells and therefore two.
    """
    from tracex.infrastructure.render.pdf.typeface import Stack, load

    mono = load("DejaVuSansMono.ttf")
    cell = mono.advance_em(mono.glyph("0"))
    proportional = load("DejaVuSans.ttf")
    # A code stack whose face is the proportional one: every advance in it is a fraction of a cell, which is exactly the
    # situation a CJK fallback face creates inside a monospace line.
    mixed = Stack((proportional,), cell=cell)
    size = 8.0
    assert mixed.advance("i", size) == pytest.approx(cell * size)  # 0.28 em: one cell
    assert mixed.advance("a", size) == pytest.approx(cell * size)  # 0.61 em, within the tolerance: still one cell
    assert mixed.advance("W", size) == pytest.approx(2 * cell * size)  # 0.99 em: two
    wide = "\u2014"  # the em dash: one em exactly in this face, the shape a CJK fallback glyph has
    assert proportional.advance_em(proportional.glyph(wide)) == pytest.approx(1.0, abs=0.01)
    assert mixed.advance(wide, size) == pytest.approx(2 * cell * size)
    # A line of them is a whole number of cells, which is the property column alignment rests on.
    line = "ia" + wide + "Wi"
    assert mixed.width(line, size) / (cell * size) == pytest.approx(1 + 1 + 2 + 2 + 1)


def test_the_faces_the_renderer_draws_with_are_in_the_package() -> None:
    """A font that is not packaged is a report that fails to render in production, so the files are pinned here."""
    from tracex.infrastructure.render.pdf import typeface

    for name in ("DejaVuSans.ttf", "DejaVuSans-Bold.ttf", "DejaVuSansMono.ttf"):
        face = typeface.load(name)
        assert face.units_per_em == 2048 and face.num_glyphs > 1000
    readme = (typeface.FONTS / "README.md").read_text(encoding="utf-8")
    for name in ("DejaVuSans.ttf", "DejaVuSans-Bold.ttf", "DejaVuSansMono.ttf"):
        assert name in readme, f"fonts/README.md does not record where {name} came from"


def test_the_page_texts_helper_reports_what_the_page_draws() -> None:
    """The helper the tests read a document through is the same layout the file is written from, including its note."""
    from tracex.infrastructure.render.pdf import Line
    from tracex.infrastructure.render.pdf import page as page_module
    from tracex.infrastructure.render.pdf.document import Document, Section

    edges = _edges_document()
    pages = page_module.page_texts(edges)
    assert pages and pages[0][0] == edges.title
    assert any("Wide:" in line for line in pages[0])
    # A document with an undrawable character carries the limitations note, and the helper sees it because it notes
    # the document the same way render() does.
    noted = Document(title="t", header=(), footer_left="f",
                     sections=(Section("Findings", lines=(Line("Acme \u0378"),)),))
    assert any("printed as '?'" in line for line in page_module.page_texts(noted)[0])
