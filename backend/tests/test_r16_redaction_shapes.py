"""D7: the redactor knows more than four secret shapes.

The layer is the net under a provider SDK that logs its own request, a tool that echoes a file back, or a traceback
that quotes a line. A key of a shape it did not know went through, which is exactly the gap D7 named.
"""

from __future__ import annotations

import pytest

from tracex.infrastructure.observability.redaction import redact_shapes

SHAPES = [
    "github_pat_" + "a1B2c3D4e5" * 3,
    "glpat-" + "abcDEF123456" + "xyz789",
    "sk_live_" + "4eC39HqLyjWDarjtT1zdp7dc",
    "rk_test_" + "4eC39HqLyjWDarjtT1zdp7dc",
    "xox" + "b-1234567890-0987654321-AbCdEfGhIjKlMnOp",
    "npm_" + "a" * 36,
    "SG." + "aBcD1234" * 3 + "." + "eFgH5678" * 3,
    "SK" + "0123456789abcdef" * 2,
    "hf_" + "Q" * 34,
    "dop_v1_" + "0123456789abcdef" * 4,
    "ya29." + "a0AfH6SMBx" * 3,
    "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dBjftJeZ4CVPmB92K27uhbUJU1p1r_wW1gFWFOEjXk",
    "?sig=abcdef0123456789ABCDEF",
]


@pytest.mark.parametrize("secret", SHAPES)
def test_a_secret_of_this_shape_never_survives(secret: str) -> None:
    text, count = redact_shapes(f"provider said: {secret} and then stopped")
    assert secret not in text
    assert count >= 1
    assert text.startswith("provider said: [REDACTED]") or "[REDACTED]" in text


def test_ordinary_prose_is_left_alone() -> None:
    """A shape anchored on a prefix cannot swallow a normal sentence, an id or a line number."""
    prose = "the scan finished with 12 findings at src/app.js line 42 and no key was used"
    assert redact_shapes(prose) == (prose, 0)
