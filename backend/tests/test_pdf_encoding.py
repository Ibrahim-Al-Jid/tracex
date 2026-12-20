"""A report's text reaches the page as itself, or the page says it could not be drawn (ERR-02, IMP-02).

The PDF is written with the three base-14 faces, which declare WinAnsi: every reader already has them, and none of them
carries a non-Latin script. So a character the encoding prints must be written as its byte - an accented name, a curly
quote, an em dash - and a character outside it must be marked visibly and counted, so the page never silently turns a
project's own name into question marks with nothing to say about it.
"""

from __future__ import annotations

import json

from tracex.infrastructure.render import pdf as report_pdf
from tracex.infrastructure.render.pdf import page
from tracex.modules.reviews.report import build_export


def _body(**overrides: object) -> str:
    body = {
        "schema_version": "report-3", "scan_id": "s", "run_id": "r", "status": "completed",
        "generated_at": "2026-01-01T00:00:00Z", "snapshot_digest": "a" * 64, "partial": False,
        "project": {"name": "Acme"}, "asset": {"identifier": "acme/app"}, "scopes": [], "exclusions": [],
        "comparison": {}, "code_index": {}, "coverage": {"counts": {"executed": 1}, "records": []},
        "not_applicable": [], "findings": [], "limitations": [],
    }
    body.update(overrides)
    return json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def test_a_character_the_encoding_prints_is_written_as_its_own_byte() -> None:
    assert page._escape("café") == "caf\xe9"
    # The typographic characters that are not Latin-1: CP1252 gives each one a byte in 0x80-0x9F.
    assert page._escape("it’s — fine …") == "it\x92s \x97 fine \x85"
    assert page._escape("Grüße, Æsir") == "Gr\xfc\xdfe, \xc6sir"


def test_the_two_parentheses_and_the_backslash_are_still_escaped() -> None:
    """The string is a PDF literal, so these three would end it or change it."""
    assert page._escape("a(b)c\\d") == "a\\(b\\)c\\\\d"


def test_a_script_outside_the_encoding_is_marked_and_counted() -> None:
    assert page._escape("مشروع") == "?????"
    assert page.undrawable("مشروع تريس اكس") == 12  # the two spaces print; twelve letters do not
    assert page.undrawable("café — fine") == 0


def test_an_accented_project_name_is_on_the_page_as_it_was_stored() -> None:
    """The defect: it printed ``caf?``, while the JSON export kept ``café``."""
    body = _body(project={"name": "Café Ünïcode"})
    paper = report_pdf.render_body(body)
    assert b"Caf\xe9 \xdcn\xefcode" in paper
    # The export keeps the characters themselves, so the two renderings of one report agree about the name.
    assert build_export(body, "a" * 64)["scan"]["project"]["name"] == "Café Ünïcode"


def test_a_script_the_fonts_cannot_draw_is_named_on_the_page_with_its_count() -> None:
    """A file that marks a name as question marks has to say so, or the reader has no way to know (IMP-02)."""
    body = _body(project={"name": "مشروع تريس اكس"})
    paper = report_pdf.render_body(body)
    assert b"????? ???? ???" in paper
    # Twelve letters, printed three times: in the project line, in the running header and in the title of the next page.
    # The sentence wraps at the column, so the first line of it is what the page carries whole.
    assert (b"36 characters in this report are printed as '?' because the PDF's built-in fonts carry no glyph for their"
            in paper)


def test_a_report_every_character_of_which_can_be_drawn_carries_no_such_note() -> None:
    body = _body(project={"name": "Café Ünïcode"})
    paper = report_pdf.render_body(body)
    assert b"carry no glyph for their script" not in paper


def test_a_project_named_in_another_script_downloads_under_a_name_that_names_it() -> None:
    """The fallback chain and the second header half: a file whose name is `report` says nothing (IMP-03)."""
    from tracex.infrastructure.render.pdf import document as document_module

    body = _body(project={"name": "مشروع تريس اكس"}, asset={"identifier": "acme/app"},
                 generated_at="2026-12-19T15:07:00Z", scan_id="s")
    parsed = json.loads(body)
    # ASCII: the identifier stands in, so the file still says which project it came from.
    assert document_module.file_name(parsed, 1) == "TraceX-acme-app-2026-12-19.pdf"
    # UTF-8: the project's own name, spelled with its own characters.
    assert document_module.utf8_name(parsed, 1) == "TraceX-مشروع تريس اكس-2026-12-19.pdf"


def test_a_name_that_is_already_ascii_needs_no_second_spelling() -> None:
    from tracex.infrastructure.render.pdf import document as document_module

    parsed = json.loads(_body(project={"name": "Acme App"}, asset={"identifier": "acme/app"}))
    assert document_module.file_name(parsed, 1) == "TraceX-acme-app-2026-01-01.pdf"
    assert document_module.utf8_name(parsed, 1) is None


def test_a_body_that_records_no_name_still_downloads_under_its_scan() -> None:
    from tracex.infrastructure.render.pdf import document as document_module

    parsed = json.loads(_body(project={}, asset={}, scan_id="7cad9c58-9c51-4808-9075-c02a45657ff3"))
    assert document_module.file_name(parsed, 1) == "TraceX-7cad9c58-9c51-4808-9075-c02a45657ff3-2026-01-01.pdf"
    assert document_module.utf8_name(parsed, 1) is None


def test_the_download_header_carries_the_ascii_name_and_the_project_s_own() -> None:
    """RFC 6266: one header, two spellings, so a client that reads neither half saves nothing wrong (IMP-03)."""
    from tracex.api.routes.reports import _disposition
    from tracex.modules.reviews.report import PdfDocument

    arabic = PdfDocument(content=b"%PDF", filename="TraceX-acme-app-2026-12-19.pdf",
                         filename_utf8="TraceX-مشروع تريس اكس-2026-12-19.pdf")
    header = _disposition(arabic)
    assert header.startswith('attachment; filename="TraceX-acme-app-2026-12-19.pdf"; filename*=UTF-8\'\'')
    assert "%D9%85" in header  # the first letter of the name, as UTF-8 percent-encoded bytes
    assert " " not in header.rsplit("''", 1)[1]  # every character of the second half is encoded
    # A Latin name needs one half: there is nothing the first spelling drops.
    plain = PdfDocument(content=b"%PDF", filename="TraceX-acme-app-2026-12-19.pdf")
    assert _disposition(plain) == 'attachment; filename="TraceX-acme-app-2026-12-19.pdf"'


def test_a_name_with_nothing_saveable_left_has_no_second_spelling() -> None:
    """A name that is not ASCII but whose only surviving characters are whitespace (IMP-03).

    The separators come out of a download name and the non-ASCII whitespace is not a character a client should be handed
    as a file name, so nothing is left to spell: the header carries the ASCII name alone rather than a second name that
    is one space.
    """
    from tracex.infrastructure.render.pdf import document as document_module

    parsed = json.loads(_body(project={"name": "/\u00a0/"}))
    assert parsed["project"]["name"].strip().isascii() is False  # it is not the ASCII case
    assert document_module.utf8_name(parsed, 1) is None


def test_the_undrawable_note_joins_a_limitations_section_the_report_already_has() -> None:
    """The note goes where the reader already looks for what the report could not do, not into a second such section.

    A report that lists limitations of its own must not end up with two sections of the same name, one of them holding
    nothing but the note (IMP-02).
    """
    from tracex.infrastructure.render.pdf import document as document_module

    document = document_module.Document(
        title="t", header=(), footer_left="l",
        sections=(document_module.Section("Findings"),
                  document_module.Section("Limitations", lines=(document_module.Line("code blocks: 1 finding(s) show no block"),))),
    )
    noted = page._noted(document, 3)
    assert [section.title for section in noted.sections] == ["Findings", "Limitations"]
    assert noted.sections[0].lines == ()  # the section before it is untouched
    last = noted.sections[-1]
    assert len(last.lines) == 2  # the report's own line, then the note
    assert last.lines[0].text == "code blocks: 1 finding(s) show no block"
    assert "3 characters" in last.lines[1].text


def test_the_undrawable_note_gets_a_section_of_its_own_when_the_report_has_no_limitations() -> None:
    """The other half of the same choice, so the two branches are both pinned rather than one being assumed."""
    from tracex.infrastructure.render.pdf import document as document_module

    document = document_module.Document(
        title="t", header=(), footer_left="l", sections=(document_module.Section("Findings"),),
    )
    noted = page._noted(document, 1)
    assert [section.title for section in noted.sections] == ["Findings", "Limitations"]
    assert "1 character" in noted.sections[-1].lines[0].text
