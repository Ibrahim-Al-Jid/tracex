"""S1.3: the SARIF document agrees with the JSON export of the same review, and it is rendered from the stored body.

Two reviews, one carrying findings and one clean, so the agreement is not only about a non-empty list. The last test
changes the live rows after the report is stored and expects the document not to move: that is what separates a
renderer that reads the stored body from one that reads the findings tables, and it is the control the acceptance line
asks for.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import jsonschema
import pytest
from sqlalchemy import text
from tests.test_api_flow import env, fixture_zip  # noqa: F401
from tests.test_sarif_route import _published

#: The vendored OASIS schema, byte for byte, with its NOTICE beside it. Validation is offline: every ``$ref`` in the
#: document is internal, so nothing is fetched at test time.
SCHEMA = json.loads((Path(__file__).resolve().parent / "fixtures" / "sarif" / "sarif-schema-2.1.0.json").read_text())

#: The level a severity maps to, as the renderer documents it.
LEVEL_OF = {"critical": "error", "high": "error", "medium": "warning", "low": "note", "none": "note",
            "unassessed": "note"}


def _document(a, pid, sid):
    response = a.get(f"/v1/projects/{pid}/scans/{sid}/report.sarif")
    assert response.status_code == 200, response.text
    return response.content, json.loads(response.content)


def _shape(document):
    """The SARIF 2.1.0 properties this renderer emits, checked on the document itself."""
    assert document["version"] == "2.1.0"
    assert isinstance(document["runs"], list) and len(document["runs"]) == 1
    run = document["runs"][0]
    assert run["tool"]["driver"]["name"]
    assert isinstance(run["results"], list)
    rules = run["tool"]["driver"].get("rules", [])
    assert [rule["id"] for rule in rules] == sorted({rule["id"] for rule in rules})
    for rule in rules:
        assert rule["id"] and rule["shortDescription"]["text"]
    for result in run["results"]:
        assert result["ruleId"] in {rule["id"] for rule in rules}
        assert result["level"] in {"error", "warning", "note", "none"}
        assert result["message"]["text"]
        location = result["locations"][0]["physicalLocation"]
        assert location["artifactLocation"]["uri"]
        if "region" in location:
            assert location["region"]["startLine"] >= 1


def _key_from_sarif(result):
    location = result["locations"][0]["physicalLocation"]
    return (result["ruleId"], location["artifactLocation"]["uri"], location.get("region", {}).get("startLine"))


def _key_from_json(finding):
    location = finding["location"]
    return (finding["weakness_id"], location["path"], location.get("start_line"))


def _clean(env, key):  # noqa: F811
    """The same publication path as ``_published``, over the clean fixture, which raises no finding."""
    from tests.test_status_contract import _scan, _work

    eng, store, a, ha, pid, sid = _scan(env, fixture_zip("clean"), key)
    job, run = _work(eng, store)
    assert run() in ("completed", "partial")
    return eng, a, ha, pid, sid


def test_the_sarif_agrees_with_the_json_export_for_a_review_with_findings(env):  # noqa: F811
    eng, a, ha, pid, sid, _aid = _published(env, "key-s13-0001")
    body = a.get(f"/v1/projects/{pid}/scans/{sid}/export").json()
    _raw, document = _document(a, pid, sid)
    _shape(document)
    findings = body["findings"]
    results = document["runs"][0]["results"]
    assert findings, "the fixture has to raise at least one finding for this test to mean anything"
    assert len(results) == len(findings) == body["summary"]["total_findings"]
    assert sorted(_key_from_sarif(r) for r in results) == sorted(_key_from_json(f) for f in findings)
    levels = {_key_from_sarif(r): r["level"] for r in results}
    for finding in findings:
        assert levels[_key_from_json(finding)] == LEVEL_OF[finding["severity"]]
    # The rule ids are the weaknesses the body carries, and nothing the body does not.
    assert {rule["id"] for rule in document["runs"][0]["tool"]["driver"]["rules"]} == {f["weakness_id"] for f in findings}


def test_a_clean_review_validates_and_carries_no_results(env):  # noqa: F811
    eng, a, ha, pid, sid = _clean(env, "key-s13-0002")
    body = a.get(f"/v1/projects/{pid}/scans/{sid}/export").json()
    _raw, document = _document(a, pid, sid)
    _shape(document)
    assert body["summary"]["total_findings"] == 0
    assert document["runs"][0]["results"] == []
    assert document["runs"][0]["tool"]["driver"]["rules"] == []


def test_the_sarif_does_not_come_from_the_live_rows(env):  # noqa: F811
    eng, a, ha, pid, sid, _aid = _published(env, "key-s13-0003")
    before, document = _document(a, pid, sid)
    assert document["runs"][0]["results"], "the control needs a review whose live rows say something"
    with eng.begin() as c:
        changed = c.execute(text("UPDATE findings SET weakness_id = 'WK-999' "
                                 "WHERE project_id = CAST(:p AS uuid)"), {"p": pid}).rowcount
        c.execute(text("UPDATE finding_occurrences SET validation_state = 'rejected' "
                       "WHERE project_id = CAST(:p AS uuid)"), {"p": pid})
    assert changed, "the control has to change a row the renderer could read"
    after, document_after = _document(a, pid, sid)
    assert after == before, "the SARIF moved when the live rows moved, so it is not rendered from the stored body"
    assert document_after["runs"][0]["results"] == document["runs"][0]["results"]
    # The rows now say WK-999, so a renderer that read them would have had to emit it. It does not appear anywhere.
    assert b"WK-999" not in after


def test_the_export_validates_against_the_vendored_sarif_schema(env):  # noqa: F811
    """Full schema validation, not a structural check: the document is passed to a validator with the OASIS schema."""
    eng, a, ha, pid, sid, _aid = _published(env, "key-s13-schema-0001")
    _raw, document = _document(a, pid, sid)
    jsonschema.validate(instance=document, schema=SCHEMA)
    assert document["version"] == "2.1.0"


def test_a_document_missing_a_required_field_fails_the_schema(env):  # noqa: F811
    """The other half: the validator has to reject a document this renderer would never produce."""
    eng, a, ha, pid, sid, _aid = _published(env, "key-s13-schema-0002")
    _raw, document = _document(a, pid, sid)
    broken = copy.deepcopy(document)
    del broken["runs"]
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(instance=broken, schema=SCHEMA)
    # And two more required fields, one on the run and one on the result, each of which the schema does require.
    broken = copy.deepcopy(document)
    broken["runs"][0].pop("tool", None)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(instance=broken, schema=SCHEMA)
    broken = copy.deepcopy(document)
    broken["runs"][0]["results"][0].pop("message", None)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(instance=broken, schema=SCHEMA)
