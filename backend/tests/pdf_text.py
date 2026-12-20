"""Reading back the text a report PDF draws, for the tests that assert what a reader sees.

The renderer writes text as glyph ids in a font it embeds, so a test cannot find a sentence by searching the bytes for
it. What it can do is what a reader does: resolve each glyph id through the font's own ``ToUnicode`` table and put the
characters back in the order the page draws them. That is a stronger check than the substring match it replaces, because
it fails if the table is wrong or missing - a page whose text cannot be selected is a picture of a page.

Only the shapes this renderer writes are parsed: uncompressed streams, one ``/Type0`` font per role, and content that
sets a font with ``Tf`` and draws one hex string with ``Tj``. A test that needs more than that should ask the layout
through ``page.page_texts`` instead.
"""

from __future__ import annotations

import re

_OBJECT = re.compile(rb"(\d+) 0 obj\n(.*?)\nendobj", re.DOTALL)
_TJ = re.compile(rb"/(F\d+) ([0-9.]+) Tf 1 0 0 1 ([0-9.]+) ([0-9.]+) Tm <([0-9A-F]*)> Tj")
_BFCHAR = re.compile(rb"<([0-9A-F]{4})> <([0-9A-F]{4,8})>")
_PAGE = re.compile(rb"<< /Type /Page /Parent \d+ 0 R.*?/Resources << /Font << (.*?) >> >> /Contents (\d+) 0 R", re.DOTALL)
_RESOURCE = re.compile(rb"/(F\d+) (\d+) 0 R")


def _objects(pdf: bytes) -> dict[int, bytes]:
    return {int(number): body for number, body in _OBJECT.findall(pdf)}


def _to_unicode(objects: dict[int, bytes], font_object: int) -> dict[int, str]:
    """Glyph id to the character it draws, from the font's own table."""
    font = objects[font_object]
    reference = re.search(rb"/ToUnicode (\d+) 0 R", font)
    if reference is None:
        raise AssertionError(f"font object {font_object} carries no ToUnicode table")
    table = objects[int(reference.group(1))]
    mapping: dict[int, str] = {}
    for glyph, target in _BFCHAR.findall(table):
        mapping[int(glyph, 16)] = bytes.fromhex(target.decode()).decode("utf-16-be", "surrogatepass")
    return mapping


def _font_names(objects: dict[int, bytes]) -> dict[int, str]:
    names: dict[int, str] = {}
    for number, body in objects.items():
        found = re.search(rb"/Type /Font /Subtype /Type0 /BaseFont /(\S+)", body)
        if found:
            names[number] = found.group(1).decode("ascii")
    return names


def _decode(hexes: bytes, mapping: dict[int, str]) -> str:
    raw = hexes.decode("ascii")
    return "".join(mapping.get(int(raw[at:at + 4], 16), "\ufffd") for at in range(0, len(raw), 4))


def drawn(pdf: bytes) -> list[tuple[str, float, float, float, str]]:
    """Every string the PDF draws, as (font name, size, x, y, text), page by page in drawing order."""
    objects = _objects(pdf)
    names = _font_names(objects)
    out: list[tuple[str, float, float, float, str]] = []
    for fonts, contents in _PAGE.findall(pdf):
        resources = {name.decode(): int(number) for name, number in _RESOURCE.findall(fonts)}
        mappings = {name: _to_unicode(objects, number) for name, number in resources.items()}
        stream = objects[int(contents)]
        for resource, size, x, y, hexes in _TJ.findall(stream):
            key = resource.decode()
            out.append((names.get(resources.get(key, 0), ""), float(size), float(x), float(y),
                        _decode(hexes, mappings.get(key, {}))))
    return out


def text(pdf: bytes) -> str:
    """Every string the PDF draws, in order, joined with spaces."""
    return " ".join(item[4] for item in drawn(pdf))


def pages(pdf: bytes) -> list[str]:
    """Each page's drawn text, in order, so a test can say which page something landed on."""
    objects = _objects(pdf)
    out: list[str] = []
    for fonts, contents in _PAGE.findall(pdf):
        resources = {name.decode(): int(number) for name, number in _RESOURCE.findall(fonts)}
        mappings = {name: _to_unicode(objects, number) for name, number in resources.items()}
        stream = objects[int(contents)]
        out.append(" ".join(_decode(hexes, mappings.get(resource.decode(), {}))
                            for resource, _size, _x, _y, hexes in _TJ.findall(stream)))
    return out


def mono_ops(pdf: bytes) -> list[tuple[float, float, str]]:
    """Every string drawn in a monospace face: its x, its y and its text, in drawing order."""
    return [(x, y, content) for name, _size, x, y, content in drawn(pdf) if name.endswith("Mono")]
