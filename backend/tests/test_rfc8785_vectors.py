"""The JCS implementation is the RFC's, checked against the RFC's own vectors.

E1.3 imports an owner's observation and records the digest of its canonical form, so the canonicalizer decides what that
digest covers. The library is pinned rather than written here; these are the conformance vectors from RFC 8785 itself -
Appendix B Table 1 for numbers, Section 3.2.2 and 3.2.3 for the worked sample, and the sorting data in 3.2.3 - taken
from the RFC text and not from the package's own tests.
"""
from __future__ import annotations

import json
import struct

import pytest
import rfc8785

#: Appendix B Table 1: the IEEE 754 bits of each sample and the JSON it must serialize to. The two rows with no JSON
#: representation are NaN and Infinity, which the RFC says MUST make a compliant implementation terminate with an error.
APPENDIX_B = [
    ("0000000000000000", "0"),
    ("8000000000000000", "0"),
    ("0000000000000001", "5e-324"),
    ("8000000000000001", "-5e-324"),
    ("7fefffffffffffff", "1.7976931348623157e+308"),
    ("ffefffffffffffff", "-1.7976931348623157e+308"),
    ("4340000000000000", "9007199254740992"),
    ("c340000000000000", "-9007199254740992"),
    ("4430000000000000", "295147905179352830000"),
    ("44b52d02c7e14af5", "9.999999999999997e+22"),
    ("44b52d02c7e14af6", "1e+23"),
    ("44b52d02c7e14af7", "1.0000000000000001e+23"),
    ("444b1ae4d6e2ef4e", "999999999999999700000"),
    ("444b1ae4d6e2ef4f", "999999999999999900000"),
    ("444b1ae4d6e2ef50", "1e+21"),
    ("3eb0c6f7a0b5ed8c", "9.999999999999997e-7"),
    ("3eb0c6f7a0b5ed8d", "0.000001"),
    ("41b3de4355555553", "333333333.3333332"),
    ("41b3de4355555554", "333333333.33333325"),
    ("41b3de4355555555", "333333333.3333333"),
    ("41b3de4355555556", "333333333.3333334"),
    ("41b3de4355555557", "333333333.33333343"),
    ("becbf647612f3696", "-0.0000033333333333333333"),
    ("43143ff3c1cb0959", "1424953923781206.2"),
]


def _double(bits: str) -> float:
    """The number the table names by its IEEE 754 bits, so the sample is the RFC's value and not a rounded literal."""
    return struct.unpack(">d", bytes.fromhex(bits))[0]


@pytest.mark.parametrize(("bits", "expected"), APPENDIX_B, ids=[bits for bits, _ in APPENDIX_B])
def test_appendix_b_numbers_serialize_as_the_rfc_says(bits: str, expected: str) -> None:
    assert rfc8785.dumps({"v": _double(bits)}) == f'{{"v":{expected}}}'.encode()


@pytest.mark.parametrize(("bits", "name"), [("7fffffffffffffff", "NaN"), ("7ff0000000000000", "Infinity")])
def test_the_two_values_json_cannot_hold_are_refused(bits: str, name: str) -> None:
    """Section 3.2.2.3: NaN and Infinity are not JSON, so a compliant implementation terminates with an error."""
    with pytest.raises(rfc8785.FloatDomainError):
        rfc8785.dumps({"v": _double(bits)})
    assert name  # the id names which of the two the row is


#: Section 3.2.4, transcribed as the RFC prints it: the bytes the canonical form of the 3.2.2 sample must be.
RFC_3_2_4_BYTES = """
7b 22 6c 69 74 65 72 61 6c 73 22 3a 5b 6e 75 6c 6c 2c 74 72
75 65 2c 66 61 6c 73 65 5d 2c 22 6e 75 6d 62 65 72 73 22 3a
5b 33 33 33 33 33 33 33 33 33 2e 33 33 33 33 33 33 33 2c 31
65 2b 33 30 2c 34 2e 35 2c 30 2e 30 30 32 2c 31 65 2d 32 37
5d 2c 22 73 74 72 69 6e 67 22 3a 22 e2 82 ac 24 5c 75 30 30
30 66 5c 6e 41 27 42 5c 22 5c 5c 5c 5c 5c 22 2f 22 7d
"""


def test_the_worked_sample_serializes_to_the_bytes_the_rfc_prints() -> None:
    """Sections 3.2.2 and 3.2.3: the input, then the canonical UTF-8 the RFC prints for it in 3.2.4."""
    sample = {
        "numbers": [333333333.33333329, 1E30, 4.50, 2e-3, 0.000000000000000000000000001],
        "string": "\u20ac$\u000f\nA'B\"\\\\\"/",
        "literals": [None, True, False],
    }
    expected = bytes.fromhex(" ".join(RFC_3_2_4_BYTES.split()))
    assert rfc8785.dumps(sample) == expected


def test_properties_sort_by_utf16_code_units_as_section_3_2_3_orders_them() -> None:
    """The RFC prints the argument order its sorting data must come out in; the order is over UTF-16 units, not UTF-8."""
    data = {
        "\u20ac": "Euro Sign",
        "\r": "Carriage Return",
        "\ufb33": "Hebrew Letter Dalet With Dagesh",
        "1": "One",
        "\U0001F600": "Emoji: Grinning Face",
        "\u0080": "Control",
        "\u00f6": "Latin Small Letter O With Diaeresis",
    }
    ordered = list(json.loads(rfc8785.dumps(data)).values())
    assert ordered == ["Carriage Return", "One", "Control", "Latin Small Letter O With Diaeresis", "Euro Sign",
                       "Emoji: Grinning Face", "Hebrew Letter Dalet With Dagesh"]
