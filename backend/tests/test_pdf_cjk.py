"""A CJK code block reaches the page as the three scripts it is written in (UNC-11).

No single face under the size this batch allowed draws Japanese, Simplified Chinese and Korean: measured against the
sample below, Noto Sans SC misses the Hangul and Noto Sans KR misses two simplified-only characters, while the two
together draw every character in it. So both faces are carried, and this module pins what the pair has to do - draw the
sample, read back as the text that was stored, and keep a code block's columns lined up while doing it.
"""

from __future__ import annotations

import pytest

import pdf_text
from tracex.infrastructure.render.pdf import Line, Section, render
from tracex.infrastructure.render.pdf import page as page_module
from tracex.infrastructure.render.pdf.document import Document
from tracex.infrastructure.render.pdf.typeface import FONTS, load, stack

#: The audit's settling test, written out: a code block whose comments are Japanese, Simplified Chinese and Korean, and
#: a Latin line with an identifier in it. 21 non-ASCII characters, every one of them accounted for below.
SAMPLE = (
    "# \u8a8d\u8a3c\u30c8\u30fc\u30af\u30f3\u306e\u691c\u8a3c (\u30c8\u30fc\u30af\u30f3\u691c\u8a3c)",
    "# \u9a8c\u8bc1\u8eab\u4efd\u4ee4\u724c\uff1a\u4ee4\u724c\u6821\u9a8c",
    "# \uc778\uc99d \ud1a0\ud070 \uac80\uc99d",
    'token = verify(headers["Authorization"])  # \u8a8d\u8a3c',
)


def _document() -> Document:
    return Document(title="TraceX scan report", header=(Line("Asset: acme/app"),),
                    sections=(Section("Findings", lines=tuple(Line(line, size=8.0, mono=True) for line in SAMPLE)),
                              ), footer_left="TraceX scan report")


def test_the_sample_draws_every_character_in_all_three_scripts() -> None:
    """The pass condition for this half of UNC-11: nothing in the sample is marked."""
    document = _document()
    assert page_module.undrawn(document) == 0
    drawn = pdf_text.text(render(document))
    # Each face switch is its own run in the content stream, so the extraction separates runs with a space; comparing
    # with the spaces removed asserts every character of every line survives the page and its ToUnicode table, in order.
    compact = "".join(drawn.split())
    for line in SAMPLE:
        assert "".join(line.split()) in compact, line
    assert "?" not in drawn


def test_the_two_faces_together_cover_what_neither_covers_alone() -> None:
    """Measured from the files: SC draws the Chinese and misses the Hangul, KR the other way round, the pair both."""
    sc, kr = load("NotoSansSC-Regular.otf"), load("NotoSansKR-Regular.otf")
    hangul = [character for character in SAMPLE[2] if character.isalpha()]
    simplified = [character for character in SAMPLE[1] if character.isalpha()]
    assert hangul and simplified
    assert not all(sc.has(character) for character in hangul), "SC was expected to miss Hangul"
    assert not all(kr.has(character) for character in simplified), "KR was expected to miss simplified-only characters"
    assert all(sc.has(character) or kr.has(character) for character in hangul + simplified)


def test_an_ideograph_in_a_code_block_takes_whole_monospace_cells() -> None:
    """A code block stays on its columns with CJK in it, which is arithmetic and not an impression."""
    faces = stack(mono=True)
    cell = faces.cell
    assert cell is not None
    for character in "\u8a8d\u9a8c\uc778":
        assert faces.advance(character, 8.0) == pytest.approx(2 * cell * 8.0), character
    line = SAMPLE[2]
    assert faces.width(line, 8.0) / (cell * 8.0) == pytest.approx(round(faces.width(line, 8.0) / (cell * 8.0)))


def test_both_faces_and_the_notice_they_share_are_in_the_package() -> None:
    for name in ("NotoSansSC-Regular.otf", "NotoSansKR-Regular.otf"):
        face = load(name)
        assert face.is_cff and face.units_per_em == 1000
    notice = (FONTS / "LICENSE-Noto.txt").read_text(encoding="utf-8")
    assert "SIL OPEN FONT LICENSE Version 1.1" in notice
    readme = (FONTS / "README.md").read_text(encoding="utf-8")
    for name in ("NotoSansSC-Regular.otf", "NotoSansKR-Regular.otf"):
        assert name in readme
