"""One redactor, used at every boundary that handles text it did not write.

``infrastructure/observability/redaction.py`` is the only module that knows what a secret looks like. A boundary that
grew its own pattern would drift from it, and the drift would show up as a leaked value in a log, an export or a model
request, which is the one place nobody can check afterwards. These two guards are cheap and they fail loudly.
"""

from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "tracex"
REDACTION = SRC / "infrastructure" / "observability" / "redaction.py"

#: Every boundary that carries text from the source, the tools, a provider or a customer into a place that keeps it.
BOUNDARIES = (
    "infrastructure/observability/logging.py",
    "intelligence/models/scope.py",
    "intelligence/agents/context.py",
    "intelligence/agents/runtime.py",
    "intelligence/agents/redaction.py",
    "modules/reviews/snippets.py",
    "modules/validation/policy.py",
)

#: The names the shared redactor answers to: its functions and the marker it leaves behind.
SHARED = frozenset({"scrub", "redact", "redact_shapes", "REDACTED", "SENSITIVE_VALUES", "SENSITIVE_KEYS"})


def _imported_names(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                names.add(alias.name)
                if alias.asname:
                    names.add(alias.asname)
    return names


def test_every_boundary_names_the_shared_redactor() -> None:
    for relative in BOUNDARIES:
        path = SRC / relative
        assert path.is_file(), f"{relative} is named as a boundary but does not exist"
        assert _imported_names(path) & SHARED, f"{relative} does not import the shared redactor"


def test_no_other_module_compiles_a_secret_shape() -> None:
    """A private-key pattern outside the redaction module is a second policy, which is what this forbids."""
    offenders = []
    for path in sorted(SRC.rglob("*.py")):
        if path == REDACTION:
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if "compile(" not in line:
                continue
            lowered = line.lower()
            if "begin" in lowered and "private key" in lowered:
                offenders.append(f"{path.relative_to(SRC)}:{number}")
    assert offenders == [], f"a second private-key pattern outside the redactor: {offenders}"
