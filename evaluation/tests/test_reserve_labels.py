import json

import pytest
from tracex_eval import reserve
from tracex_eval import reserve_labels as rl


def doc(name, rows, blind=("labels", "semgrep", "other reader")):
    return {"reader": name, "blind_to": list(blind),
            "judgements": [{"case": c, "file": f, "line": n, "judgement": j, **({"weakness_id": w} if w else {})} for c, f, n, j, w in rows]}


A = [("x", "a.js", 1, "weakness", "WK-001"), ("x", "a.js", 2, "not_weakness", ""), ("x", "a.js", 3, "weakness", "WK-015"), ("x", "a.js", 4, "unsure", "")]
B = [("x", "a.js", 1, "weakness", "WK-001"), ("x", "a.js", 2, "weakness", "WK-016"), ("x", "a.js", 3, "weakness", "WK-015"), ("x", "a.js", 5, "not_weakness", "")]


def test_a_reader_who_saw_labels_or_semgrep_is_refused():
    with pytest.raises(rl.LabelsError):
        rl.read_reader(doc("r", A, blind=("labels",)))


def test_compare_lists_what_to_adjudicate_and_computes_kappa():
    a, b = rl.read_reader(doc("a", A)), rl.read_reader(doc("b", B))
    r = rl.compare(a, b)
    assert r["lines_both"] == 3 and r["agreed"] == 2
    assert r["to_adjudicate"] == [("x", "a.js", 2), ("x", "a.js", 4), ("x", "a.js", 5)]


def test_merge_needs_a_decision_for_every_disputed_line_and_never_takes_one_reader_alone():
    a, b = rl.read_reader(doc("a", A)), rl.read_reader(doc("b", B))
    with pytest.raises(rl.LabelsError, match="no adjudication"):
        rl.merge(a, b, {})
    out = rl.merge(a, b, {("x", "a.js", 2): ("weakness", "WK-016"), ("x", "a.js", 4): ("not_weakness", ""), ("x", "a.js", 5): ("not_weakness", "")})
    assert out == {"x": [{"weakness_id": "WK-001", "file": "a.js", "line": 1}, {"weakness_id": "WK-016", "file": "a.js", "line": 2},
                         {"weakness_id": "WK-015", "file": "a.js", "line": 3}]}
    with pytest.raises(rl.LabelsError):
        rl.merge(a, b, {("x", "a.js", 2): ("unsure", ""), ("x", "a.js", 4): ("not_weakness", ""), ("x", "a.js", 5): ("not_weakness", "")})


def test_the_reserve_cannot_be_scored_without_labels_and_once_labelled_only_once_per_configuration(tmp_path):
    with pytest.raises(rl.LabelsError, match="no labels yet"):
        rl.check_run("cfg", tmp_path / "log.jsonl", tmp_path / "none.json")
    man = reserve.load()
    labels = tmp_path / "labels.json"
    labels.write_text(json.dumps({"version": 1, "manifest_sha256": rl.manifest_digest(), "readers": ["a", "b"], "adjudicator": "c",
                                  "cases": [{k: c[k] for k in ("id", "repository", "commit", "license")} | {"labels": []} for c in man["cases"]]}))
    log = tmp_path / "log.jsonl"
    rl.record_run("cfg", "res", "owner 5", log, labels)
    with pytest.raises(rl.LabelsError, match="already scored"):
        rl.check_run("cfg", log, labels)
    labels.write_text(labels.read_text().replace(rl.manifest_digest(), "0" * 64))
    with pytest.raises(rl.LabelsError, match="manifest changed"):
        rl.check_run("cfg2", log, labels)


def test_the_committed_reserve_has_no_labels_file_until_two_readers_have_judged_it():
    assert not rl.LABELS.exists() or len(set(json.loads(rl.LABELS.read_text())["readers"])) >= 2
