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
