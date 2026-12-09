"""One parser per tool: the runner's answer becomes observations, or a list of notes saying why not.

Each parser keeps its tool's own meanings: a Semgrep match, an OSV advisory, an internal check, a Gitleaks finding and
a Trivy result are different shapes and are validated on their own terms before anything is accepted.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from tracex.intelligence.tools.normalizers.common import _tool_error_notes as _tool_error_notes
from tracex.intelligence.tools.normalizers.gitleaks import _gitleaks
from tracex.intelligence.tools.normalizers.internal import _internal
from tracex.intelligence.tools.normalizers.osv import _osv
from tracex.intelligence.tools.normalizers.semgrep import _semgrep
from tracex.intelligence.tools.normalizers.trivy import _trivy

# One normalizer per registered tool: raw tool output -> (observations, scanned paths). The pipeline never sees raw output.
NORMALIZERS: dict[str, Callable[[Any, dict[str, Any]], tuple[list[dict[str, Any]], list[str]]]] = {
    "semgrep": _semgrep, "osv-scanner": _osv, "internal-checks": _internal, "gitleaks": _gitleaks, "trivy": _trivy,
}
