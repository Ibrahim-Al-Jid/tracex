"""Offline checks of the advisory gap measurement on a tiny synthetic export."""

import json
import zipfile

from tracex_eval import advisory_gap as ag


def _export(tmp_path, docs):
    path = tmp_path / "all.zip"
    with zipfile.ZipFile(path, "w") as z:
        for d in docs:
            z.writestr(f"{d['id']}.json", json.dumps(d))
    return path


def test_composition_counts_prefixes_withdrawals_and_what_the_snapshot_lacks(tmp_path):
    docs = [{"id": "GHSA-1", "modified": "2026-01-01T00:00:00Z"}, {"id": "GHSA-2", "modified": "2026-01-01T00:00:00Z", "withdrawn": "x"},
            {"id": "MAL-1", "modified": "2026-12-04T10:00:00Z"}, {"id": "MAL-2", "modified": "2026-01-01T00:00:00Z", "withdrawn": "x"}]
    meta = {"records": ["GHSA-1", "GHSA-9"], "latest_record_modified": "2026-12-04T00:30:03Z"}
    c = ag.composition(_export(tmp_path, docs), meta)
    assert c["by_prefix"] == {"GHSA": 2, "MAL": 2} and c["withdrawn"] == {"GHSA": 1, "MAL": 1}
    assert c["live_records_not_in_snapshot"] == {"MAL": 1}
    assert c["snapshot_records_found_in_export"] == 1 and c["snapshot_records_missing_from_export"] == 1
    assert c["modified_after_the_newest_snapshot_record"] == {"count": 1, "by_prefix": {"MAL": 1}}


def test_the_committed_report_says_the_snapshot_is_every_live_reviewed_record_and_the_gap_is_malware():
    rep = json.loads((ag.REPO / "evaluation" / "reports" / "advisory-gap-express-corpus.json").read_text())
    comp = rep["composition"]
    assert comp["snapshot_records_missing_from_export"] == 0
    assert set(comp["live_records_not_in_snapshot"]) <= {"MAL", "EEF", "GSD"}
    assert comp["by_prefix"]["GHSA"] == comp["snapshot_records"] + comp["withdrawn"]["GHSA"]
    eff = rep["corpus_effect"]
    assert eff["matches_only_the_full_db_makes"] == len(eff["extra_matches"]) and set(eff["extra_matches_by_prefix"]) <= {"MAL", "EEF", "GSD"}
