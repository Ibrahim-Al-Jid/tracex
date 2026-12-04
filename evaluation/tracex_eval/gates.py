"""Evaluate a hybrid holdout result against the approved gates and the rules-only baseline (R1.4, E3).

Until now nothing applied `thresholds.json`: `require_approved()` only checked that the file was signed. This module
does the arithmetic, so a hybrid run is judged by code, not by reading a table.

Inputs are per-weakness counts `{"tp","fp","fn"}` for the holdout half: the baseline from
`reports/express-config-baseline-by-split.json` and the hybrid from the pilot. Interpretation, stated so it is not
guessed later:
- max_false_positives_per_weakness: every weakness's fp count must be <= the limit.
- min_pooled_recall_gain_over_baseline: pooled recall (hybrid) - pooled recall (baseline) >= gain, over weaknesses that
  have holdout labels.
- min_precision_wilson95_lower_bound: applied to the POOLED precision (sum tp / sum of findings). A per-weakness reading
  cannot pass on the current holdout (see docs: at most 5 findings per weakness, Wilson lower bound 0.57), so the
  per-weakness bounds are reported but not gated. Decided by Ibrahim Hamdy on 2026-12-04
  (delegated); see docs/foundation/evaluation-protocol.md.
Weaknesses listed in `weaknesses_without_holdout_labels` are reported, never gated.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from tracex_eval.express_corpus import ROOT, wilson
from tracex_eval.thresholds import require_approved

SPENT = ROOT / "holdout-spent.json"


def spent_weaknesses(path: Path = SPENT) -> set[str]:
    """Weaknesses whose holdout is no longer blind (rule 3 of the holdout discipline). Empty when the file is absent."""
    return set(json.loads(path.read_text(encoding="utf-8"))["spent_weaknesses"]) if path.exists() else set()


def _wilson_lb(k: int, n: int) -> float | None:
    w = wilson(k, n)
    return None if w is None else w[0]


def evaluate(baseline: dict[str, dict[str, int]], hybrid: dict[str, dict[str, int]],
             gates: dict[str, Any] | None = None, spent: set[str] | None = None) -> dict[str, Any]:
    """`spent` names weaknesses whose half was read before a rule change: they are reported, never gated."""
    g = gates if gates is not None else require_approved()["gates"]
    spent = spent or set()
    skip = set(g.get("weaknesses_without_holdout_labels", [])) | spent
    gated = [w for w in hybrid if w not in skip and (hybrid[w]["tp"] + hybrid[w]["fn"]) > 0]

    def pooled(d: dict[str, dict[str, int]]) -> tuple[int, int, int]:
        return tuple(sum(d[w][k] for w in gated) for k in ("tp", "fp", "fn"))  # type: ignore[return-value]

    btp, _bfp, bfn = pooled(baseline)
    htp, hfp, hfn = pooled(hybrid)
    labels = htp + hfn
    if labels == 0 or labels != btp + bfn:
        raise ValueError("baseline and hybrid must cover the same labelled holdout instances")
    gain = htp / labels - btp / labels
    lb = _wilson_lb(htp, htp + hfp)
    fp_over = {w: hybrid[w]["fp"] for w in gated if hybrid[w]["fp"] > g["max_false_positives_per_weakness"]}
    checks = {
        "false_positives": {"passed": not fp_over, "over_limit": fp_over},
        "recall_gain": {"passed": gain + 1e-12 >= g["min_pooled_recall_gain_over_baseline"], "gain": round(gain, 3),
                        "baseline_recall": round(btp / labels, 3), "hybrid_recall": round(htp / labels, 3)},
        "precision_lower_bound": {"passed": lb is not None and lb >= g["min_precision_wilson95_lower_bound"],
                                  "wilson95_lower": lb, "findings": htp + hfp},
    }
    per_weakness = {w: {"findings": hybrid[w]["tp"] + hybrid[w]["fp"], "wilson95_lower": _wilson_lb(hybrid[w]["tp"], hybrid[w]["tp"] + hybrid[w]["fp"])}
                    for w in gated}
    return {"passed": all(c["passed"] for c in checks.values()), "checks": checks, "gated_weaknesses": gated,
            "precision_per_weakness_reported_not_gated": per_weakness,
            "reported_only": sorted(skip), "spent": sorted(spent & set(hybrid)), "labels": labels}


def evaluate_half(half: str, baseline: dict[str, dict[str, int]], hybrid: dict[str, dict[str, int]],
                  gates: dict[str, Any] | None = None) -> dict[str, Any]:
    """Judge a result on `holdout` (spent weaknesses are not gated) or on the untouched `reserve` (all gated)."""
    if half not in ("holdout", "reserve"):
        raise ValueError("half must be 'holdout' or 'reserve'")
    return evaluate(baseline, hybrid, gates, spent_weaknesses() if half == "holdout" else set())
