from pathlib import Path

import pytest
from tracex_eval.manifest import ManifestError, load_manifest
from tracex_eval.scoring import aggregate, score_case

E = [{"weakness_id": "WK-001", "path": "a.js"}, {"weakness_id": "WK-002", "path": "b.js"}]


def test_hand_computed():
    s = score_case(E, [{"weakness_id": "WK-001", "path": "a.js"}, {"weakness_id": "WK-009", "path": "z.js"}])
    assert (s.true_positives, s.false_positives, s.false_negatives) == (1, 1, 1)
    assert s.precision == 0.5 and s.recall == 0.5 and s.f1 == 0.5


def test_one_to_one_duplicates_do_not_double_count():
    r = {"weakness_id": "WK-001", "path": "a.js"}
    s = score_case(E, [r, r])
    assert s.true_positives == 1 and s.false_positives == 1


def test_zero_precision_and_zero_recall_score_zero():
    """Both are defined and both are zero (the run reported only misses), so f1 is 0.0 and not undefined. The same
    numbers used to be computed and then overwritten by a second branch; this pins the result of the one branch."""
    s = score_case(E, [{"weakness_id": "WK-009", "path": "z.js"}])
    assert (s.precision, s.recall, s.f1) == (0.0, 0.0, 0.0)


def test_undefined_is_na_not_zero():
    s = score_case([], [])
    assert s.precision is None and s.recall is None and s.f1 is None


def test_failed_run_counts_all_as_misses():
    s = score_case(E, [{"weakness_id": "WK-001", "path": "a.js"}], run_failed=True)
    assert s.false_negatives == 2 and s.recall == 0.0 and s.precision is None


def test_aggregate_micro():
    a = score_case(E, E)
    b = score_case(E, [])
    g = aggregate([a, b])
    assert g.true_positives == 2 and g.false_negatives == 2 and g.recall == 0.5 and g.precision == 1.0


def test_manifests_valid_and_synthetic_enforced(tmp_path):
    for p in (Path(__file__).parents[1] / "manifests").glob("*.json"):
        load_manifest(p)
    bad = tmp_path / "x.json"
    bad.write_text('{"case_id":"x","source":"s","license":"l","synthetic":false,"expected":[]}')
    with pytest.raises(ManifestError):
        load_manifest(bad)
