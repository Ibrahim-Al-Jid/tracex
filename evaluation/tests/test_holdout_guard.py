import pytest
from tracex_eval import holdout_guard as hg
from tracex_eval import split, thresholds


def test_first_run_for_a_configuration_is_allowed_and_logged(tmp_path):
    log = tmp_path / "log.jsonl"
    row = hg.record("cfg-1", "res-1", "owner 5", log)
    assert row["split_version"] == split.load()["version"] and row["cases_sha256"] == split.cases_digest()
    assert hg.read_log(log) == [row]


def test_the_same_configuration_cannot_be_scored_twice(tmp_path):
    log = tmp_path / "log.jsonl"
    hg.record("cfg-1", "res-1", "owner 5", log)
    with pytest.raises(hg.HoldoutRefused, match="already scored"):
        hg.check("cfg-1", log)
    hg.check("cfg-2", log)  # a new frozen configuration is fine


def test_an_empty_digest_is_refused(tmp_path):
    with pytest.raises(hg.HoldoutRefused):
        hg.check("", tmp_path / "log.jsonl")


def test_unapproved_thresholds_block_the_holdout(monkeypatch, tmp_path):
    base = thresholds.load()
    monkeypatch.setattr(thresholds, "load", lambda: {**base, "status": "proposed"})
    with pytest.raises(hg.HoldoutRefused, match="not approved"):
        hg.check("cfg-1", tmp_path / "log.jsonl")


def test_a_changed_label_blocks_the_holdout_until_the_split_is_refrozen(monkeypatch, tmp_path):
    monkeypatch.setattr(split, "cases_digest", lambda: "0" * 64)
    with pytest.raises(hg.HoldoutRefused, match="labels changed"):
        hg.check("cfg-1", tmp_path / "log.jsonl")


def test_a_gate_on_a_spent_weakness_is_refused_on_the_holdout(tmp_path):
    with pytest.raises(hg.HoldoutRefused, match="spent"):
        hg.check("cfg-1", tmp_path / "log.jsonl", {"WK-001", "WK-015"})
    hg.check("cfg-1", tmp_path / "log.jsonl", {"WK-001"})
