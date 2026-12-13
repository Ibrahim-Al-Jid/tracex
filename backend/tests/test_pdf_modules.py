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
            Section(title="Findings", lines=(Line(""), Line("caf\u00e9 - \u2014 42"))),
            # A code block with a blank line inside it: the block is measured before it is drawn, so the blank line is
            # measured too - which is the one path in _height that no body without a blank code line reaches.
            Section(title="Evidence", lines=(Line("", block=1), Line("x = 1", block=1, mono=True))),
        ),
        footer_left="footer",
        running_header="running",
    )
    data = render(report)
    assert data.startswith(b"%PDF")
    assert b"?" in data  # the unprintable characters were replaced, not dropped or written raw
