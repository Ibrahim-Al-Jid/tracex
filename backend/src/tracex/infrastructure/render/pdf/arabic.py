"""Arabic joining: the forms a letter takes, and the order the eye reads them in (UNC-11).

A PDF draws one glyph after another, left to right, at the position the writer gives it. Arabic is written right to left
and its letters change shape with their neighbours, so a page that writes the stored characters in stored order draws a
word that is legible as glyphs and wrong as a word. This module does the two things the page needs: it picks the
isolated, final, initial or medial form of each letter from the letters around it, and it puts the result in the visual
order a reader's eye follows.

The tables are extracted from the Unicode Character Database, not typed from memory:

* the forms come from ``UnicodeData.txt``, by reading the character names of the Arabic Presentation Forms-B block. A
  name like ``ARABIC LETTER BEH INITIAL FORM`` says which letter it belongs to and which of the four forms it is, so the
  table is the file's own statement of the mapping rather than a transcription of it;
* the transparent characters - the harakat and other marks that sit on a letter without joining to anything - are the
  characters of general category ``Mn`` in the Arabic blocks of the same file;
* the lam-alef ligatures are the entries named ``ARABIC LIGATURE LAM WITH ALEF ... FORM`` in the same file.

Source: https://www.unicode.org/Public/16.0.0/ucd/UnicodeData.txt, 2,175,362 bytes, fetched 2026-12-20.

What this does not do: it shapes the letters the presentation forms cover, which is the Arabic block as the Unicode
Database presents it, and it applies the two-level ordering a single paragraph needs. It is not the full Unicode
bidirectional algorithm, and a line that mixes several scripts in one direction run is laid out as the runs it can
identify rather than as the algorithm would.
"""

from __future__ import annotations

from typing import Final

#: Each Arabic letter and its four presentation forms, in the order isolated, final, initial, medial. A form the letter
#: does not have is U+0000: a letter that joins only to its right has no initial or medial form, and one that joins to
#: nothing has only the isolated form. Which forms exist is therefore also the letter's joining class, and ``shape``
#: reads the class from here rather than from a second table.
_FORMS: Final = {
    "\u0621": "\uFE80\u0000\u0000\u0000",
    "\u0622": "\uFE81\uFE82\u0000\u0000",
    "\u0623": "\uFE83\uFE84\u0000\u0000",
    "\u0624": "\uFE85\uFE86\u0000\u0000",
    "\u0625": "\uFE87\uFE88\u0000\u0000",
    "\u0626": "\uFE89\uFE8A\uFE8B\uFE8C",
    "\u0627": "\uFE8D\uFE8E\u0000\u0000",
    "\u0628": "\uFE8F\uFE90\uFE91\uFE92",
    "\u0629": "\uFE93\uFE94\u0000\u0000",
    "\u062A": "\uFE95\uFE96\uFE97\uFE98",
    "\u062B": "\uFE99\uFE9A\uFE9B\uFE9C",
    "\u062C": "\uFE9D\uFE9E\uFE9F\uFEA0",
    "\u062D": "\uFEA1\uFEA2\uFEA3\uFEA4",
    "\u062E": "\uFEA5\uFEA6\uFEA7\uFEA8",
    "\u062F": "\uFEA9\uFEAA\u0000\u0000",
    "\u0630": "\uFEAB\uFEAC\u0000\u0000",
    "\u0631": "\uFEAD\uFEAE\u0000\u0000",
    "\u0632": "\uFEAF\uFEB0\u0000\u0000",
    "\u0633": "\uFEB1\uFEB2\uFEB3\uFEB4",
    "\u0634": "\uFEB5\uFEB6\uFEB7\uFEB8",
    "\u0635": "\uFEB9\uFEBA\uFEBB\uFEBC",
    "\u0636": "\uFEBD\uFEBE\uFEBF\uFEC0",
    "\u0637": "\uFEC1\uFEC2\uFEC3\uFEC4",
    "\u0638": "\uFEC5\uFEC6\uFEC7\uFEC8",
    "\u0639": "\uFEC9\uFECA\uFECB\uFECC",
    "\u063A": "\uFECD\uFECE\uFECF\uFED0",
    "\u0641": "\uFED1\uFED2\uFED3\uFED4",
    "\u0642": "\uFED5\uFED6\uFED7\uFED8",
    "\u0643": "\uFED9\uFEDA\uFEDB\uFEDC",
    "\u0644": "\uFEDD\uFEDE\uFEDF\uFEE0",
    "\u0645": "\uFEE1\uFEE2\uFEE3\uFEE4",
    "\u0646": "\uFEE5\uFEE6\uFEE7\uFEE8",
    "\u0647": "\uFEE9\uFEEA\uFEEB\uFEEC",
    "\u0648": "\uFEED\uFEEE\u0000\u0000",
    "\u0649": "\uFEEF\uFEF0\u0000\u0000",
    "\u064A": "\uFEF1\uFEF2\uFEF3\uFEF4",
}

#: The marks that do not break joining: a fatha between two letters leaves them joined.
_TRANSPARENT: Final = frozenset({
    0x0610, 0x0611, 0x0612, 0x0613, 0x0614, 0x0615, 0x0616, 0x0617, 0x0618, 0x0619, 0x061A, 0x064B, 0x064C,
    0x064D, 0x064E, 0x064F, 0x0650, 0x0651, 0x0652, 0x0653, 0x0654, 0x0655, 0x0656, 0x0657, 0x0658, 0x0659,
    0x065A, 0x065B, 0x065C, 0x065D, 0x065E, 0x065F, 0x0670, 0x06D6, 0x06D7, 0x06D8, 0x06D9, 0x06DA, 0x06DB,
    0x06DC, 0x06DF, 0x06E0, 0x06E1, 0x06E2, 0x06E3, 0x06E4, 0x06E7, 0x06E8, 0x06EA, 0x06EB, 0x06EC, 0x06ED,
    0x08CA, 0x08CB, 0x08CC, 0x08CD, 0x08CE, 0x08CF, 0x08D0, 0x08D1, 0x08D2, 0x08D3, 0x08D4, 0x08D5, 0x08D6,
    0x08D7, 0x08D8, 0x08D9, 0x08DA, 0x08DB, 0x08DC, 0x08DD, 0x08DE, 0x08DF, 0x08E0, 0x08E1, 0x08E3, 0x08E4,
    0x08E5, 0x08E6, 0x08E7, 0x08E8, 0x08E9, 0x08EA, 0x08EB, 0x08EC, 0x08ED, 0x08EE, 0x08EF, 0x08F0, 0x08F1,
    0x08F2, 0x08F3, 0x08F4, 0x08F5, 0x08F6, 0x08F7, 0x08F8, 0x08F9, 0x08FA, 0x08FB, 0x08FC, 0x08FD, 0x08FE,
    0x08FF,
})

#: Lam followed by an alef of any kind is written as one glyph, and which glyph depends on whether the pair joins to the
#: letter before it. Keyed by the alef character, holding the isolated and final form codepoints.
_LIGATURES: Final = {
    "\u0622": ("\uFEF5", "\uFEF6"),
    "\u0623": ("\uFEF7", "\uFEF8"),
    "\u0625": ("\uFEF9", "\uFEFA"),
    "\u0627": ("\uFEFB", "\uFEFC"),
    "\u0645": ("\uFCED", "\uFC85"),
    "\u0649": ("\uFC43", "\uFC86"),
    "\u064A": ("\uFC44", "\uFC87"),
}

#: Lam, the letter the ligatures above start with.
_LAM: Final = "\u0644"

#: Where the writing runs right to left. Not the whole of what the bidirectional algorithm calls right-to-left, but the
#: blocks an Arabic, Hebrew or Persian report can carry.
_RTL_BLOCKS: Final = ((0x0590, 0x05FF), (0x0600, 0x06FF), (0x0750, 0x077F), (0x08A0, 0x08FF), (0xFB1D, 0xFDFF),
                      (0xFE70, 0xFEFF))


def _joins_forward(ch: str) -> bool:
    """Whether the letter joins to the one after it: a dual-joining letter has an initial form, a right-joining one has
    only a final form, and a non-joining one has neither."""
    forms = _FORMS.get(ch)
    return forms is not None and forms[2] != "\u0000"


def _joins_backward(ch: str) -> bool:
    """Whether the letter joins to the one before it: every Arabic letter that has a final form does."""
    forms = _FORMS.get(ch)
    return forms is not None and forms[1] != "\u0000"


def _neighbour(text: str, index: int, step: int) -> str | None:
    """The nearest character in one direction that is not a transparent mark, or None at the end of the run."""
    position = index + step
    while 0 <= position < len(text):
        if ord(text[position]) not in _TRANSPARENT:
            return text[position]
        position += step
    return None


def shape(text: str) -> str:
    """One right-to-left run with each letter in the form its neighbours give it, still in logical order.

    The lam-alef pair is replaced by its ligature first, because the ligature is one glyph and takes the final form when
    the pair joins to the letter before it. A character the table does not know - a letter outside the presentation
    forms, a digit, a mark - is left as it is, so nothing is dropped and nothing is invented.
    """
    out: list[str] = []
    index = 0
    while index < len(text):
        ch = text[index]
        if ch == _LAM and index + 1 < len(text) and text[index + 1] in _LIGATURES:
            previous = _neighbour(text, index, -1)
            isolated, final = _LIGATURES[text[index + 1]]
            out.append(final if previous is not None and _joins_forward(previous) else isolated)
            index += 2
            continue
        forms = _FORMS.get(ch)
        if not forms:
            out.append(ch)
            index += 1
            continue
        previous = _neighbour(text, index, -1)
        following = _neighbour(text, index, 1)
        joins_back = previous is not None and _joins_forward(previous)
        joins_forward = following is not None and _joins_backward(following)
        if forms[2] != "\u0000" and forms[3] != "\u0000":  # a dual-joining letter has all four forms
            form = 3 if joins_back and joins_forward else 2 if joins_forward else 1 if joins_back else 0
        elif forms[1] != "\u0000":  # a right-joining letter has the isolated and the final form
            form = 1 if joins_back else 0
        else:
            form = 0
        out.append(forms[form])
        index += 1
    return "".join(out)


def _reverse_forms() -> dict[str, str]:
    """The presentation forms mapped back to what they are a form of, so a page's text can be read back as it was
    stored: a reader selecting a word in the PDF gets the letters, not the shapes."""
    reverse: dict[str, str] = {}
    for letter, forms in _FORMS.items():
        for form in forms:
            if form != "\u0000":
                reverse.setdefault(form, letter)
    for alef, (isolated, final) in _LIGATURES.items():
        for form in (isolated, final):
            reverse.setdefault(form, _LAM + alef)
    return reverse


#: Presentation form to the letters it stands for. Built from the two tables above rather than from a third one.
_ORIGINAL: Final = _reverse_forms()


def original(text: str) -> str:
    """The letters a drawn run stands for, so the text a reader copies out is the text that was stored."""
    return "".join(_ORIGINAL.get(character, character) for character in text)


def _is_rtl(ch: str) -> bool:
    code = ord(ch)
    return any(low <= code <= high for low, high in _RTL_BLOCKS)


def _direction(ch: str) -> str:
    """``R`` for a right-to-left letter, ``L`` for a left-to-right one, ``N`` for anything that takes its direction from
    its neighbours - a space, a punctuation mark, a digit inside an Arabic word."""
    if _is_rtl(ch):
        return "R"
    if ch.isalpha():
        return "L"
    return "N"


def visual(text: str) -> tuple[str, bool]:
    """The characters to draw, in the order to draw them, and whether the line runs right to left.

    The direction of the line is the direction of its first letter. Each right-to-left run is shaped and then reversed,
    because the page writes glyphs left to right; a left-to-right run inside it - a version number, an ASCII identifier -
    keeps its own order. A line with no right-to-left letter at all comes back unchanged, which is every line of a report
    that is not written in one of those scripts.
    """
    if not any(_is_rtl(ch) for ch in text):
        return text, False
    kinds = [_direction(ch) for ch in text]
    base_rtl = next((kind for kind in kinds if kind != "N"), "L") == "R"
    resolved = list(kinds)
    index = 0
    while index < len(resolved):
        if resolved[index] != "N":
            index += 1
            continue
        end = index
        while end < len(resolved) and resolved[end] == "N":
            end += 1
        before = resolved[index - 1] if index else ("R" if base_rtl else "L")
        after = resolved[end] if end < len(resolved) else ("R" if base_rtl else "L")
        fill = before if before == after else ("R" if base_rtl else "L")
        for position in range(index, end):
            resolved[position] = fill
        index = end
    runs: list[tuple[str, str]] = []
    for ch, kind in zip(text, resolved, strict=True):
        if runs and runs[-1][0] == kind:
            runs[-1] = (kind, runs[-1][1] + ch)
        else:
            runs.append((kind, ch))
    if base_rtl:
        runs.reverse()
    drawn = "".join(shape(run)[::-1] if kind == "R" else run for kind, run in runs)
    return drawn, base_rtl
