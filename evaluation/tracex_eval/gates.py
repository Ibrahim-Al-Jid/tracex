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
  per-weakness bounds are reported but not gated.
Weaknesses listed in `weaknesses_without_holdout_labels` are reported, never gated.
"""

from __future__ import annotations

from typing import Any

from tracex_eval.express_corpus import wilson
from tracex_eval.thresholds import require_approved


def _wilson_lb(k: int, n: int) -> float | None:
    w = wilson(k, n)
    return None if w is None else w[0]


def evaluate(baseline: dict[str, dict[str, int]], hybrid: dict[str, dict[str, int]],
             gates: dict[str, Any] | None = None) -> dict[str, Any]:
    g = gates if gates is not None else require_approved()["gates"]
    skip = set(g.get("weaknesses_without_holdout_labels", []))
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
    return {"passed": all(c["passed"] for c in checks.values()), "checks": checks, "gated_weaknesses": gated,
            "reported_only": sorted(skip), "labels": labels}
