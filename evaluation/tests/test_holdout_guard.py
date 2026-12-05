import threading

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


def test_record_refuses_a_gate_on_a_spent_weakness_and_logs_nothing(tmp_path):
    """``record`` called ``check`` without the run's gate, so the spent-weakness refusal was skipped for every caller
    that went through it rather than calling ``check`` itself first."""
    log = tmp_path / "log.jsonl"
    with pytest.raises(hg.HoldoutRefused, match="spent"):
        hg.record("cfg-1", "res-1", "owner 5", log, {"WK-001", "WK-015"})
    assert hg.read_log(log) == []


def test_record_holds_the_log_lock_across_the_check_and_the_append(tmp_path):
    """The check reads the log and the append writes it. Two runs starting together both read a log without their own
    digest and both scored the holdout; the lock makes the pair one step. The test holds the lock itself, so the
    call has to wait: without the lock it returns while the lock is still held."""
    log = tmp_path / "log.jsonl"
    with hg._locked(log):
        t = threading.Thread(target=hg.record, args=("cfg-1", "res-1", "owner 5", log))
        t.start()
        t.join(0.3)
        assert t.is_alive()
    t.join(10)
    assert not t.is_alive() and len(hg.read_log(log)) == 1


def test_four_runs_starting_together_log_one_row(tmp_path):
    log = tmp_path / "log.jsonl"
    gate = threading.Barrier(4)
    outcomes: list[str] = []

    def run() -> None:
        gate.wait()
        try:
            hg.record("cfg-1", "res-1", "owner 5", log)
            outcomes.append("ok")
        except hg.HoldoutRefused:
            outcomes.append("refused")

    threads = [threading.Thread(target=run) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    assert outcomes.count("ok") == 1 and len(hg.read_log(log)) == 1
