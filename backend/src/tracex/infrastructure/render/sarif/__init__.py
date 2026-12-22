"""SARIF 2.1.0 rendered from the stored report body (S1.1, REQ-029).

One rendering of the body and nothing else, the same rule the PDF follows: the renderer takes the body string a report
row holds, so a findings row, a coverage row or a project row cannot reach it - there is no connection to read one from.
``tests/test_sarif_render.py`` holds that twice: the module imports nothing that can query, and a body whose findings
differ from the live table renders the body's own findings.

What comes from the body, and only the body:

* ``rules`` - one per weakness id the body's findings name, in the order the body first names them, with the weakness
  name the body recorded at publish time (a later rename of the record cannot rewrite a report).
* ``results`` - one per finding, carrying ``ruleId``, ``level``, ``locations`` and ``partialFingerprints``. The order is
  the JSON export's order (by severity, and within one severity the body's own), so a reader comparing the two files
  sees the same sequence. The body already sorts its findings by weakness and location; the export re-sorts them by
  severity, and this renderer re-sorts the same way rather than inventing a third order.
* ``invocations`` - the run state the body recorded: whether the review completed or is partial, when the report was
  generated, and the limitations it carries as tool-execution notifications.

A dependency finding has no line range - its locator names a package version in a lockfile - so its result carries the
lockfile as the artifact location and no region, rather than a line somebody made up.
"""

from __future__ import annotations

import json
from typing import Any

SARIF_SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"
SARIF_VERSION = "2.1.0"
DRIVER_NAME = "TraceX"

#: SARIF's four levels, decided from the severity the body recorded. An unknown severity is a warning, not a note: a
#: value this build does not know is not a reason to tell a reader the result is merely informational.
_LEVEL = {"critical": "error", "high": "error", "medium": "warning", "low": "note", "info": "note", "none": "none"}
_UNKNOWN_LEVEL = "warning"

#: The export's severity order, as ``modules.reviews.report`` publishes it. ``tests/test_sarif_render.py`` compares the
#: two orders for one body, so a change on either side fails there instead of shipping two sequences.
_SEVERITY_ORDER = ("critical", "high", "medium", "low", "info", "none")


def level_of(severity: Any) -> str:  # noqa: ANN401 - a body value: any JSON scalar
    return _LEVEL.get(str(severity or "").strip().lower(), _UNKNOWN_LEVEL)


def _order(finding: dict[str, Any]) -> int:
    severity = str(finding.get("severity") or "")
    return _SEVERITY_ORDER.index(severity) if severity in _SEVERITY_ORDER else len(_SEVERITY_ORDER)


def _region(locator: dict[str, Any]) -> dict[str, Any]:
    """The physical location a finding's locator describes, with a region only when the body recorded lines."""
    physical: dict[str, Any] = {"artifactLocation": {"uri": str(locator.get("path") or "")}}
    start, end = locator.get("start_line"), locator.get("end_line")
    if isinstance(start, int) and start >= 1:
        physical["region"] = {"startLine": start, "endLine": end if isinstance(end, int) and end >= start else start}
    return {"physicalLocation": physical}


def _rules(findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rules: list[dict[str, Any]] = []
    seen: set[str] = set()
    for finding in findings:
        rule_id = str(finding.get("weakness_id") or "")
        if not rule_id or rule_id in seen:
            continue
        seen.add(rule_id)
        name = str(finding.get("weakness_name") or rule_id)
        rule: dict[str, Any] = {
            "id": rule_id,
            # SARIF's rule name is an identifier, so the recorded weakness name is the description rather than the name.
            "name": rule_id,
            "shortDescription": {"text": name},
            "defaultConfiguration": {"level": level_of(finding.get("severity"))},
            "properties": {"severity": finding.get("severity"), "tags": ["security"]},
        }
        if finding.get("suggested_resolution"):
            rule["help"] = {"text": str(finding["suggested_resolution"])}
        rules.append(rule)
    return rules


def _message(finding: dict[str, Any]) -> str:
    """What the body says about this finding, in one sentence: what it is, where, and what state it is in."""
    what = str(finding.get("weakness_name") or finding.get("weakness_id") or "finding")
    locator = finding.get("locator") or {}
    where = str(locator.get("path") or "")
    if isinstance(locator.get("start_line"), int):
        where += f":{locator['start_line']}"
    if locator.get("package"):
        where = f"{where} ({locator['package']} {locator.get('version') or 'unknown version'})".strip()
    state = str(finding.get("validation_state") or "unknown")
    return f"{what} at {where or 'an unrecorded location'} ({state})".strip()


def _result(finding: dict[str, Any], index_of_rule: dict[str, int]) -> dict[str, Any]:
    rule_id = str(finding.get("weakness_id") or "")
    result: dict[str, Any] = {
        "ruleId": rule_id,
        "level": level_of(finding.get("severity")),
        "message": {"text": _message(finding)},
        "properties": {
            "severity": finding.get("severity"),
            "priority": finding.get("priority"),
            "confidence": finding.get("confidence"),
            "validationState": finding.get("validation_state"),
            "origin": finding.get("origin"),
            "findingId": finding.get("finding_id"),
        },
    }
    if rule_id in index_of_rule:
        result["ruleIndex"] = index_of_rule[rule_id]
    locator = finding.get("locator") or {}
    if locator.get("path"):
        result["locations"] = [_region(locator)]
    fingerprint = finding.get("fingerprint")
    if fingerprint:
        # The finding's own fingerprint, which is derived from what the finding is about rather than from the run, so
        # two scans that find the same thing report the same value and a code-scanning view can track it.
        result["partialFingerprints"] = {"tracexFinding/v1": str(fingerprint)}
    return result


def _invocation(stored: dict[str, Any]) -> dict[str, Any]:
    """The run state the body recorded. It carries one timestamp, so it is the end of the run and not its start."""
    status = str(stored.get("status") or "unknown")
    partial = bool(stored.get("partial"))
    invocation: dict[str, Any] = {
        "executionSuccessful": status == "completed" and not partial,
        "properties": {"status": status, "partial": partial, "scanId": stored.get("scan_id"),
                       "runId": stored.get("run_id"), "schemaVersion": stored.get("schema_version"),
                       "snapshotDigest": stored.get("snapshot_digest")},
    }
    if stored.get("generated_at"):
        invocation["endTimeUtc"] = str(stored["generated_at"])
    notifications = [{"level": "warning", "message": {"text": str(text)}}
                     for text in (stored.get("limitations") or [])]
    if notifications:
        # What the review could not look at belongs with the run that did not look at it, not only in the report body:
        # a consumer that ingests the results and never opens the body is told here.
        invocation["toolExecutionNotifications"] = notifications
    return invocation


def document(body: str) -> dict[str, Any]:
    """The SARIF document for one stored report body."""
    stored = json.loads(body)
    findings = sorted([f for f in (stored.get("findings") or []) if isinstance(f, dict)], key=_order)
    rules = _rules(findings)
    index_of_rule = {str(rule["id"]): position for position, rule in enumerate(rules)}
    return {
        "$schema": SARIF_SCHEMA,
        "version": SARIF_VERSION,
        "runs": [{
            "tool": {"driver": {"name": DRIVER_NAME, "rules": rules}},
            "invocations": [_invocation(stored)],
            "results": [_result(finding, index_of_rule) for finding in findings],
        }],
    }


def render_body(body: str) -> bytes:
    """The bytes a client receives and the bytes their digest covers: one serialisation, sorted and compact.

    The same rule the JSON export follows (ERR-15): a document is serialised in one place, so the digest recorded for
    an export is the digest of the file that was served.
    """
    return json.dumps(document(body), ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode()
