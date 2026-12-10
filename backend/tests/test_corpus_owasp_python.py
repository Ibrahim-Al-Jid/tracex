"""Unit checks of the benchmark accountant, using invented cases with no source code."""

from scripts.corpus_owasp_python import score


def test_benchmark_credits_only_the_expected_file_and_cwe() -> None:
    expected = {
        "Case1": {"category": "a", "real": True, "cwe": "10"},
        "Case2": {"category": "a", "real": False, "cwe": "10"},
        "Case3": {"category": "a", "real": True, "cwe": "10"},
        "Case4": {"category": "b", "real": False, "cwe": "20"},
    }
    payload = {"findings": [
        {"locator": {"path": "Case1.py"}, "weakness_id": "first"},
        {"locator": {"path": "Case1.py"}, "weakness_id": "first"},
        {"locator": {"path": "Case2.py"}, "weakness_id": "second"},
        {"locator": {"path": "subdir/Case3.py"}, "weakness_id": "first"},
        {"locator": {"path": "Case4.py"}, "weakness_id": "second"},
        {"locator": {"path": "unscored.py"}, "weakness_id": "second"},
    ]}
    result = score(expected, payload, {"first": {"CWE-10"}, "second": {"CWE-20"}})
    assert result["reported_cases"] == 2
    assert result["true_positive"] == result["false_negative"] == 1
    assert result["false_positive"] == result["true_negative"] == 1
    assert result["true_positive_rate"] == 0.25  # Mean of 0.5 and 0, not the pooled rate of 0.5.
    assert result["false_positive_rate"] == 0.5
    assert result["score"] == -0.25
    assert result["by_category"]["a"]["cwe"] == ["10"]
    assert result["by_category"]["a"]["reported"] == 1
