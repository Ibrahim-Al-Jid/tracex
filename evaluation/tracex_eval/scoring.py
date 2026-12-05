"""One-to-one scoring of reported findings against a ground-truth manifest.

Rules (Blueprint 07): a finding matches at most one expected item and vice versa; undefined ratios are
None (reported as NA), never 0 or 1; a failed run counts every expected item as a miss.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Score:
    true_positives: int
    false_positives: int
    false_negatives: int
    precision: float | None
    recall: float | None
    f1: float | None


def _ratio(n: int, d: int) -> float | None:
    return None if d == 0 else n / d


def _key(item: dict[str, Any]) -> tuple[str, str]:
    return (item["weakness_id"], item["path"])


def score_case(expected: list[dict[str, Any]], reported: list[dict[str, Any]], run_failed: bool = False) -> Score:
    if run_failed:
        reported = []
    remaining = list(expected)
    tp = 0
    for r in reported:
        for e in remaining:
            if _key(e) == _key(r):
                remaining.remove(e)  # one-to-one: each expected item is consumed once
                tp += 1
                break
    fp = len(reported) - tp
    fn = len(expected) - tp
    p, rec = _ratio(tp, tp + fp), _ratio(tp, tp + fn)
    if p is None or rec is None:
        f1 = None  # undefined: nothing was expected and nothing was reported, so there is no ratio to combine
    elif p + rec == 0:
        f1 = 0.0  # both are defined and both are zero: the run reported nothing and missed nothing, which scores zero
    else:
        f1 = 2 * p * rec / (p + rec)
    return Score(tp, fp, fn, p, rec, f1)


def aggregate(scores: list[Score]) -> Score:
    tp, fp, fn = (sum(getattr(s, k) for s in scores) for k in ("true_positives", "false_positives", "false_negatives"))
    p, rec = _ratio(tp, tp + fp), _ratio(tp, tp + fn)
    f1 = None if p is None or rec is None else (0.0 if p + rec == 0 else 2 * p * rec / (p + rec))
    return Score(tp, fp, fn, p, rec, f1)
