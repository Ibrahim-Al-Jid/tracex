"""Arabic on the page: the forms the letters take, and the order the eye reads them in (UNC-11).

The page used to print an Arabic name as question marks. Embedding a face that carries Arabic is only half of the fix:
Arabic letters change shape with their neighbours and the line runs the other way, so drawing the stored characters in
stored order would give a word that is legible letter by letter and wrong as a word. These tests pin the two steps, and
the round trip that makes the text a reader copies out the text that was stored.
"""

from __future__ import annotations

from tracex.infrastructure.render.pdf import arabic


def test_a_letter_takes_the_form_its_neighbours_give_it() -> None:
    # beh is dual-joining, so between two letters it takes the medial form; the alef after it only joins backwards.
    assert arabic.shape("\u0628\u0628") == "\uFE91\uFE90"  # initial beh, final beh
    # The first letter of a word is initial, the last is final, and a letter with nothing to join to is isolated.
    # meem initial, sheen medial, reh final; reh joins only backwards, so the waw after it is isolated and the ain
    # that ends the word is isolated too. Every codepoint here is the one UnicodeData.txt names for that form.
    assert arabic.shape("\u0645\u0634\u0631\u0648\u0639") == "\uFEE3\uFEB8\uFEAE\uFEED\uFEC9"
    # A right-joining letter after another letter takes the final form; alone it is isolated.
    assert arabic.shape("\u0627") == "\uFE8D"
    assert arabic.shape("\u0628\u0627") == "\uFE91\uFE8E"


def test_lam_followed_by_an_alef_is_one_glyph() -> None:
    """The one ligature Arabic cannot do without: the pair is written as a single glyph, and which one depends on
    whether it joins to the letter before it."""
    assert arabic.shape("\u0644\u0627") == "\uFEFB"  # isolated lam-alef
    assert arabic.shape("\u0645\u0644\u0627") == "\uFEE3\uFEFC"  # meem initial, then the final form of the ligature
    # Each alef has its own ligature with lam, and the four of them are distinct.
    assert arabic.shape("\u0644\u0623") == "\uFEF7"
    assert arabic.shape("\u0644\u0625") == "\uFEF9"


def test_a_mark_between_two_letters_does_not_break_their_joining() -> None:
    """A fatha is written on a letter, not after it: the letters either side of it are still joined."""
    plain = arabic.shape("\u0628\u0628")
    with_mark = arabic.shape("\u0628\u064E\u0628")
    assert with_mark == plain[0] + "\u064E" + plain[1]


def test_the_line_is_drawn_in_the_order_the_eye_reads_it() -> None:
    drawn, rtl = arabic.visual("\u0645\u0634\u0631\u0648\u0639 \u062A\u0631\u064A\u0633")
    assert rtl is True
    # Right to left: the last word of the line is drawn first.
    assert drawn.startswith(arabic.shape("\u062A\u0631\u064A\u0633")[::-1])
    assert drawn.endswith(arabic.shape("\u0645\u0634\u0631\u0648\u0639")[::-1])


def test_a_latin_line_is_left_alone() -> None:
    assert arabic.visual("TraceX scan report") == ("TraceX scan report", False)


def test_a_latin_run_inside_an_arabic_line_keeps_its_own_order() -> None:
    """A version number or an identifier inside Arabic text is read left to right, and stays that way."""
    drawn, rtl = arabic.visual("TraceX \u0645\u0634\u0631\u0648\u0639")
    assert rtl is False  # the line starts with a Latin letter, so the line itself is left to right
    assert drawn.startswith("TraceX ")
    assert drawn.endswith(arabic.shape("\u0645\u0634\u0631\u0648\u0639")[::-1])


def test_the_shapes_map_back_to_the_letters_that_were_stored() -> None:
    """What makes the PDF's text selectable as the text it was: every form and every ligature has a way back."""
    for word in ("\u0645\u0634\u0631\u0648\u0639", "\u0627\u0644\u0641\u062D\u0635", "\u0644\u0627"):
        assert arabic.original(arabic.shape(word)) == word


def test_a_letter_that_joins_to_nothing_keeps_its_isolated_form() -> None:
    """Hamza has one form and no neighbours to join to, which is the branch that takes no joining into account."""
    assert arabic.shape("\u0621") == "\uFE80"
    assert arabic.shape("\u0628\u0621") == "\uFE8F\uFE80"  # beh stays isolated: hamza joins to nothing
