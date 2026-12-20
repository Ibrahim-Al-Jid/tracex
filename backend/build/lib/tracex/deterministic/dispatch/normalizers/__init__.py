"""One parser per tool: the runner's answer becomes observations, or a list of notes saying why not.

Each parser keeps its tool's own meanings: a Semgrep match, an OSV advisory, an internal check, a Gitleaks finding and
a Trivy result are different shapes and are validated on their own terms before anything is accepted.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from tracex.deterministic.dispatch.normalizers.common import _tool_error_notes as _tool_error_notes
from tracex.deterministic.dispatch.normalizers.contract import AccountingBroken as AccountingBroken
from tracex.deterministic.dispatch.normalizers.contract import Exclusion as Exclusion
from tracex.deterministic.dispatch.normalizers.contract import ToolOutput as ToolOutput
from tracex.deterministic.dispatch.normalizers.dockerfile_checks import _dockerfile_checks
from tracex.deterministic.dispatch.normalizers.flow import _flow
from tracex.deterministic.dispatch.normalizers.gitleaks import _gitleaks
from tracex.deterministic.dispatch.normalizers.internal import _internal
from tracex.deterministic.dispatch.normalizers.osv import _osv
from tracex.deterministic.dispatch.normalizers.semgrep import _semgrep
from tracex.deterministic.dispatch.normalizers.trivy import _trivy

# One normalizer per registered tool: raw tool output -> (observations, scanned paths). The pipeline never sees raw output.
NORMALIZERS: dict[str, Callable[[Any, dict[str, Any]], ToolOutput]] = {
    "semgrep": _semgrep, "osv-scanner": _osv, "internal-checks": _internal, "gitleaks": _gitleaks, "trivy": _trivy,
    "flow-checks": _flow, "dockerfile-checks": _dockerfile_checks,
}
