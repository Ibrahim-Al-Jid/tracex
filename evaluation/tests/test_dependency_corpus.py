"""Offline checks of the dependency match harness: matching, classification and the committed report. No network, no OSV-Scanner."""

import json
from pathlib import Path

from tracex_eval import dependency_corpus as dc

REPORT = Path(__file__).resolve().parents[1] / "reports" / "dependency-matches-express-corpus.json"
ENTRY = {"package": {"ecosystem": "npm", "name": "p"}, "ranges": [{"type": "SEMVER", "events": [{"introduced": "0"}, {"fixed": "2.0.0"}]}]}


def _pkg(version, name="p"):
    return {"lockfile": "package-lock.json", "name": name, "version": version, "groups": [], "ids": []}


def test_own_matches_follow_the_snapshot_ranges_and_count_what_is_not_semver():
    hits, unparsed = dc.own_matches([_pkg("1.9.0"), _pkg("2.0.0"), _pkg("github:x/y"), _pkg("1.0.0", "other")], {"p": [("GHSA-1", ENTRY)]})
    assert hits == {("p", "1.9.0", "GHSA-1")} and unparsed == 1


def test_reference_matches_apply_the_registry_ranges_and_drop_prereleases():
    ref = {"advisories": {"p": [{"id": "GHSA-1", "vulnerable_versions": "<2.0.0"}]}}
    got = dc.reference_matches({("p", "1.0.0"), ("p", "2.0.0"), ("p", "1.5.0-rc.1"), ("q", "1.0.0")}, ref)
    assert got == {("p", "1.0.0", "GHSA-1")}


def test_every_disagreement_gets_a_named_reason():
    out = dc.classify_disagreements({("p", "1.0.0-rc.1", "A"), ("p", "1.0.0", "B")}, {("q", "1.0.0", "M"), ("q", "1.0.0", "K")}, {"K", "A"})
    assert out["osv_only_prerelease_reference_ignores"] == [["p", "1.0.0-rc.1", "A"]]
    assert out["osv_only_unexplained"] == [["p", "1.0.0", "B"]]
    assert out["reference_only_not_in_snapshot"] == [["q", "1.0.0", "M"]]
    assert out["reference_only_unexplained"] == [["q", "1.0.0", "K"]]


def test_packages_of_keeps_npm_only_and_reads_groups_and_ids(tmp_path):
    doc = {"results": [{"source": {"path": str(tmp_path / "a" / "package-lock.json")}, "packages": [
        {"package": {"name": "p", "version": "1.0.0", "ecosystem": "npm"}, "dependency_groups": ["dev"],
         "vulnerabilities": [{"id": "GHSA-2"}, {"id": "GHSA-1"}]},
        {"package": {"name": "markdown", "version": "3.3.4", "ecosystem": "PyPI"}}]}]}
    assert dc.packages_of(doc, tmp_path) == [{"lockfile": "a/package-lock.json", "name": "p", "version": "1.0.0", "groups": ["dev"],
                                              "ids": ["GHSA-1", "GHSA-2"]}]
    assert dc.packages_of(None, tmp_path) == []


def test_the_committed_reference_is_small_and_keeps_only_ids_and_ranges():
    ref = json.loads(dc.REFERENCE.read_text())
    assert ref["queried_pairs"] > 10000 and ref["advisories"]
    first = next(iter(ref["advisories"].values()))[0]
    assert set(first) == {"id", "vulnerable_versions"}


def test_the_committed_report_explains_every_disagreement_and_matches_the_advisory_ranges():
    rep = json.loads(REPORT.read_text())
    assert rep["own_ranges"]["osv_only"] == [] and rep["own_ranges"]["own_only"] == []
    ref = rep["npm_reference"]
    assert ref["osv_only_unexplained"] == [] and ref["reference_only_unexplained"] == []
    assert ref["agree"] + len(ref["osv_only_prerelease_reference_ignores"]) == rep["matches"]["distinct_triples"]
    assert all(t[2] not in json.loads((dc.SNAPSHOT_DIR / "SNAPSHOT.json").read_text())["records"] for t in ref["reference_only_not_in_snapshot"])
    assert rep["versions_not_semver"] == 0 and rep["cases_total"] == 88
