"""A report's text reaches the page as itself, or the page says it could not be drawn (ERR-02, IMP-02, UNC-11).

The PDF used to be set in the three base-14 faces, which declare WinAnsi: a character CP1252 has a byte for was written
as that byte, and every other character - Arabic, CJK, anything outside the encoding - became a question mark with a
note under it. The faces are embedded now, so the question is a font's coverage rather than an encoding's table: what a
face carries is drawn, what nothing carries is marked and counted, and what is drawn can be read back out of the file
through the ToUnicode table the writer puts beside every face.

The download-name tests at the end are about the name a report is saved under, which is the one place the stored text
has to survive as itself whatever the page can draw.
"""

from __future__ import annotations

import json

import pdf_text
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


def test_a_character_the_face_carries_reaches_the_page_as_itself() -> None:
    """The defect ERR-02 named: the page printed ``caf?`` while the JSON export kept ``café``."""
    body = _body(project={"name": "Café Ünïcode — fine"})
    drawn = pdf_text.text(report_pdf.render_body(body))
    assert "Café Ünïcode — fine" in drawn
    # The export keeps the characters themselves, so the two renderings of one report agree about the name.
    assert build_export(body, "a" * 64)["scan"]["project"]["name"] == "Café Ünïcode — fine"


def test_the_characters_that_end_a_pdf_string_are_not_special_any_more() -> None:
    """The text is written as glyph ids, so a parenthesis or a backslash is a character like any other - and the
    ToUnicode table has to give it back unchanged, which is what a reader selecting the name would see."""
    body = _body(project={"name": "acme (staging) \\ build"})
    assert "acme (staging) \\ build" in pdf_text.text(report_pdf.render_body(body))


def test_a_script_the_face_carries_is_drawn_rather_than_marked() -> None:
    """UNC-11: an Arabic name used to be twelve question marks. The letters are drawn now, and read back as the letters
    they are - the presentation forms the page draws with map back through the ToUnicode table to the stored text."""
    assert page.undrawable("مشروع تريس اكس") == 0
    drawn = pdf_text.text(report_pdf.render_body(_body(project={"name": "مشروع تريس اكس"})))
    assert "?" not in drawn
    # Right to left: the run is drawn in visual order, so the first word of the name is the last one drawn.
    assert "عورشم" in drawn


def test_a_character_no_face_carries_is_marked_and_counted() -> None:
    """A file that marks a name as question marks has to say so, or the reader has no way to know (IMP-02).

    U+0378 is unassigned in Unicode and in every face the page embeds, so this holds whatever the faces are: the test is
    about the marking and the note, not about which script is missing today.
    """
    assert page.undrawable("\u0378") == 1
    body = _body(project={"name": "Acme \u0378"})
    drawn = pdf_text.text(report_pdf.render_body(body))
    assert "Acme ?" in drawn
    # Once in the project line, once in the running header, once in the title of the page it runs onto.
    assert "3 characters in this report are printed as '?'" in drawn


def test_a_report_every_character_of_which_can_be_drawn_carries_no_such_note() -> None:
    body = _body(project={"name": "Café Ünïcode"})
    assert "carry no glyph for their script" not in pdf_text.text(report_pdf.render_body(body))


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
