"""The reserve selection and its committed manifest. Offline: nothing is fetched."""

import json

import pytest
from tracex_eval import express_corpus as ec
from tracex_eval import reserve


def cand(name, **kw):
    return {"full_name": name, "license": "MIT", "fork": False, "archived": False, "size_kb": 100, **kw}


def test_select_drops_corpus_forks_archived_big_and_repeats_and_orders_by_hash():
    pool = [cand("a/one"), cand("A/One"), cand("b/two", fork=True), cand("c/three", archived=True), cand("d/four", size_kb=40000),
            cand("e/five", license=None), cand("f/six"), cand("g/seven"), cand("taken/repo")]
    out = reserve.select(pool, {"taken/repo"})
    names = [c["full_name"] for c in out]
    assert sorted(n.lower() for n in names) == ["a/one", "f/six", "g/seven"]
    assert names == sorted(names, key=reserve.order_key)


def test_order_does_not_depend_on_anything_but_the_name():
    assert reserve.order_key("A/One") == reserve.order_key("a/one")
    assert reserve.order_key("a/one") != reserve.order_key("a/two")


def test_text_hits_and_express_check(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.js").write_text("app.use(session({ cookie: { secure: false } }))\n")
    (tmp_path / "test").mkdir()
    (tmp_path / "test" / "a.js").write_text("secure: false\n")  # skipped path
    (tmp_path / "package.json").write_text(json.dumps({"dependencies": {"express": "^4"}}))
    assert reserve.text_hits(tmp_path) == 1 and reserve.uses_express(tmp_path)
    (tmp_path / "package.json").write_text(json.dumps({"dependencies": {"koa": "^2"}}))
    assert not reserve.uses_express(tmp_path)


def test_manifest_with_a_label_or_a_corpus_repository_is_refused():
    good = {"id": "x__y", "repository": "https://github.com/x/y.git", "commit": "a" * 40, "license": "MIT"}
    doc = {"version": 2, "status": "unlabelled", "cases": [good]}
    assert reserve.validate(doc)
    with pytest.raises(reserve.ReserveError, match="no labels"):
        reserve.validate({**doc, "cases": [{**good, "labels": []}]})
    first = ec.load_cases()[0]
    clash = {**good, "id": first["id"], "repository": first["repository"]}
    with pytest.raises(reserve.ReserveError, match="already in the corpus"):
        reserve.validate({**doc, "cases": [clash]})


def test_committed_manifest_is_valid_labelled_and_follows_the_selection_order():
    doc = reserve.load()
    assert doc["status"] == "labelled", "the labels are frozen against this file; the status says so"
    assert doc["parent_split"]["cases_sha256"] == json.loads((ec.ROOT / "split.json").read_text())["cases_sha256"]
    ids = [c["id"] for c in doc["cases"]]
    ordered = [reserve.case_id(c["full_name"]) for c in reserve.select(json.loads(reserve.CANDIDATES.read_text()), reserve.corpus_slugs())]
    positions = [ordered.index(i) for i in ids]
    assert positions == sorted(positions), "kept cases must be a subsequence of the committed hash order"
    assert all(c["text_search_lines"] > 0 and len(c["tree_sha256"]) == 64 for c in doc["cases"])


def test_the_extra_candidates_are_new_and_leave_the_manifest_s_own_candidate_file_alone():
    """The manifest was built from `reserve-candidates.json` (600 MIT repositories) and must stay reproducible from it. The
    candidates found later, under the other licences, live in their own file and share no repository with it."""
    used = {c["full_name"].lower() for c in json.loads(reserve.CANDIDATES.read_text())}
    more = json.loads((ec.ROOT / "reserve-candidates-more.json").read_text())
    assert len(used) == 600 and more
    assert not used & {c["full_name"].lower() for c in more}
    assert {c["license"] for c in more} <= {"Apache-2.0", "ISC", "BSD-2-Clause", "BSD-3-Clause"}
    assert all(not c["fork"] and not c["archived"] for c in more)


def test_bsd_keeps_its_two_spdx_ids():
    assert reserve.SPDX["BSD-2-Clause"] == "BSD-2-Clause" and reserve.SPDX["BSD-3-Clause"] == "BSD-3-Clause"
    assert {"BSD-2-Clause", "BSD-3-Clause"} <= ec.PERMISSIVE


def test_the_enriched_manifest_shares_no_repository_with_the_corpus_or_the_first_reserve_and_holds_no_label():
    doc = json.loads((ec.ROOT / "reserve-enriched-manifest.json").read_text())
    first = {reserve.slug_of(c["repository"]).lower() for c in json.loads((ec.ROOT / "reserve-manifest.json").read_text())["cases"]}
    mine = {reserve.slug_of(c["repository"]).lower() for c in doc["cases"]}
    assert doc["cases"] and len(mine) == len(doc["cases"])
    assert not mine & (first | reserve.corpus_slugs())
    assert doc["status"] in ("unlabelled", "labelled")
    for c in doc["cases"]:
        assert "labels" not in c and ec._SHA.fullmatch(c["commit"]) and c["license"] in reserve.SPDX.values()


def test_the_enriched_labels_are_frozen_against_the_enriched_manifest_and_every_label_is_a_listed_line():
    import hashlib

    manifest = ec.ROOT / "reserve-enriched-manifest.json"
    labels = json.loads((ec.ROOT / "reserve-enriched-labels.json").read_text())
    assert labels["manifest_sha256"] == hashlib.sha256(manifest.read_bytes()).hexdigest()
    assert len(set(labels["readers"])) == 2 and labels["adjudicator"]
    ids = {c["id"] for c in json.loads(manifest.read_text())["cases"]}
    assert {c["id"] for c in labels["cases"]} == ids
    assert sum(len(c["labels"]) for c in labels["cases"]) == 83
