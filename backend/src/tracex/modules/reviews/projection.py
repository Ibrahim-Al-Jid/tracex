"""The report body: one pure projection from what a run decided to the document that is stored.

Publication writes a report row whose ``projection_digest`` is the SHA-256 of the body this module builds.
That makes the body's bytes part of the contract: a change in a key, a value or the serialisation changes
every digest and breaks the served-report integrity check. So the projection is a pure function of values
that are already decided - no database handle, no clock, no filesystem - and it is tested on its own
(:mod:`tests.test_report_projection`) as well as through the pipeline.

``schema_version`` is ``report-4`` (ADR-050, and E1.4 of the delivery chapter is the decision that changes it): the
body carries the two sections phase 3 adds, ``declared`` and ``observed``, and a body published before them is served as
it was stored. Nothing here decides what a report says; the
pipeline decides that and hands the decisions in.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

# The report schema this builder writes. Fixed at report-4: the body is a versioned document and a new shape needs a
# versioned decision and historical compatibility (ADR-050), not a silent change here. report-4 adds the ``declared`` and
# ``observed`` sections; a report-3 body is still served exactly as it was stored, and the served copy says so.
REPORT_SCHEMA = "report-4"

#: What a stale declaration says, once, wherever it is shown. Fixed text rather than a sentence assembled per item, so
#: the report, the export and a screen cannot say three different things about the same flag.
DECLARED_STALE_NOTE = "Captured before the source version this review read, so it may describe an earlier state."

#: What a declaration says when the bytes the store gave back are not the bytes its recorded digest names. A second
#: fixed sentence, because it is a second fault: "older than the code" and "not the file that was declared" are
#: different things to tell a reader, and one sentence for both would have to be vague about which one happened.
DECLARED_DIGEST_MISMATCH_NOTE = (
    "The stored bytes did not match the digest recorded for this declaration, so what it says was not relied on.")

#: What a declaration says when its bytes could not be read back at all: the object is gone, or the store would not
#: answer. Stale as well, because a declaration whose bytes nobody could check is not one this review can vouch for.
DECLARED_BYTES_UNREADABLE_NOTE = (
    "The stored bytes could not be read back from the object store, so this declaration could not be checked.")

#: The outcomes of reading a declared file's bytes back, as :func:`declared_section` reads them. ``None`` on an item
#: means its bytes were never read: an observation, which was imported as a record rather than stored as a file, or a
#: contract, whose bytes this phase does not read yet.
DECLARED_BYTES_VERIFIED = "verified"
DECLARED_BYTES_MISMATCH = "digest_mismatch"
DECLARED_BYTES_UNREADABLE = "unreadable"

#: The sentence each outcome other than ``verified`` puts on a row. A verified item says nothing: the row already
#: carries the digest the bytes were checked against.
_BYTES_NOTES = {DECLARED_BYTES_MISMATCH: DECLARED_DIGEST_MISMATCH_NOTE,
                DECLARED_BYTES_UNREADABLE: DECLARED_BYTES_UNREADABLE_NOTE}

#: Where the observed findings are, said once in the ``observed`` section. The entries stay in ``findings``: moving them
#: would break the export, the PDF and every reader in the same release that introduces the section, and duplicating them
#: would double the body and its digest. A move is a decision for report-5, not a side effect of this one.
OBSERVED_NOTE = "Every finding in this report was observed in the reviewed tree; the entries are in `findings`."


def schema_number(schema: str | None = None) -> int:
    """The number the stored row carries for a schema string, so the two cannot drift.

    The body names its schema as ``report-3`` and the ``reports`` row stores 3; the row's value is derived here rather
    than written a second time in the publish step, because a row that disagrees with its own body is exactly what a
    reader would use to decide the body is not the one that was published.
    """
    schema = REPORT_SCHEMA if schema is None else schema
    try:
        return int(schema.rsplit("-", 1)[1])
    except (IndexError, ValueError) as exc:
        raise ValueError(f"report schema {schema!r} carries no version number") from exc


@dataclass(frozen=True)
class DeclaredItem:
    """One thing the owner declared, as the report shows it.

    ``captured_at`` is when the declared thing entered the system, and it is what staleness is measured from. For an
    imported observation that is the time the exporting system captured it; for a contract or a policy it is the time
    its artifact version was created here, which is the same fact stated about a file the owner uploaded. A declaration
    that entered before the source version this review read may describe code that has since changed, so it is stale
    and the body says so. An item with no time at all is not stale: nothing says it is old, and the flag is false and
    the note is null rather than a guess (decided 22 December 2026).

    ``bytes_state`` is the other way a declaration can fail, and it is not a timestamp: a policy's bytes are read back
    from the object store and checked against ``digest``, and a file that has been replaced under its row describes
    something other than what was declared. Publication fills it from the store; an item it never read keeps ``None``
    and is not stale on that account.
    """

    kind: str
    label: str
    artifact_version_id: str | None = None
    digest: str | None = None
    source: str | None = None
    captured_at: datetime | None = None
    environment: str | None = None
    #: The size the artifact version recorded for the declared bytes, when it recorded one.
    size_bytes: int | None = None
    #: Where those bytes are, so publication can read them back and check them against ``digest``.
    object_key: str | None = None
    object_version: str | None = None
    #: One of :data:`DECLARED_BYTES_VERIFIED`, :data:`DECLARED_BYTES_MISMATCH` or :data:`DECLARED_BYTES_UNREADABLE`, or
    #: ``None`` when the bytes were not read.
    bytes_state: str | None = None


def declared_from_artifact(row: Any) -> DeclaredItem:
    """One contract or policy, from the row that names its artifact version.

    The fields are assigned on one line each so every line of this function is a statement a test can be seen to run:
    a call spread over several lines reports only its first line as executed, which is what a coverage gate reads.
    """
    fields = dict(label=row.label, artifact_version_id=str(row.av_id), digest=row.digest, captured_at=row.created_at,
                  object_key=row.object_key, object_version=row.object_version, size_bytes=row.size_bytes)
    return DeclaredItem(kind=row.kind, **fields)


def declared_from_observation(row: Any) -> DeclaredItem:
    """One imported observation, from its row: its name, where it came from, and when the exporter captured it."""
    fields = dict(label=row.source, source=row.source, digest=row.content_digest, captured_at=row.captured_at)
    fields["environment"] = row.environment
    return DeclaredItem(kind="observation", **fields)


@dataclass(frozen=True)
class ReportInputs:
    """Everything the stored body is built from, as values, so the projection cannot read anything else.

    Each field is already final when it arrives: the findings the run published, the coverage records it
    wrote, the limitations it derived, the manifest it recorded. Passing them here keeps the builder free
    of the transaction, the snapshot directory and the model gateway, which is what makes it testable.
    """

    run_id: str
    scan_id: str
    project_id: str
    project_name: str | None
    asset_id: str
    asset_name: str | None
    artifact_version_id: str
    scope_id: str
    partial: bool
    generated_at: datetime
    snapshot_digest: str
    occurrences: list[dict[str, Any]]
    counts: dict[str, int]
    coverage_records: list[dict[str, Any]]
    inapplicable: list[dict[str, Any]]
    exclusions: list[str]
    comparison: dict[str, Any]
    limitations: list[str]
    code_index: dict[str, Any]
    manifest: dict[str, Any] | None
    fallbacks: list[dict[str, Any]]
    model: dict[str, Any]
    #: What the owner declared, and when the source version this review read was created: the two values staleness is
    #: computed from. Both are optional so a caller that has nothing to declare still builds a report-4 body.
    declared: list[DeclaredItem] = field(default_factory=list)
    source_created_at: datetime | None = None
    #: Every scope the review read. Empty means the one scope the single-scope fields already name, which is what every
    #: run today has; a review that reads more than one says so here and the body keeps them apart (P6.4).
    scopes: Sequence[dict[str, Any]] = ()


def build_payload(inputs: ReportInputs) -> dict[str, Any]:
    """The report document as stored. Names are recorded here, so a later rename cannot rewrite a report."""
    return {
        "schema_version": REPORT_SCHEMA,
        "run_id": inputs.run_id,
        "scan_id": inputs.scan_id,
        # Recorded now, so a report renders the names it was scanned under even after a rename.
        "project": {"id": inputs.project_id, "name": inputs.project_name},
        "asset": {"id": inputs.asset_id, "identifier": inputs.asset_name},
        "status": "partial" if inputs.partial else "completed", "generated_at": inputs.generated_at.isoformat(),
        "snapshot_digest": inputs.snapshot_digest,
        # The artifact version this run read, so a scan can be tied to the exact source version it reviewed.
        # The normalized digest alone does not do it: inventory rows are keyed by artifact version, and two
        # uploads can normalize to the same digest. It is written here, from the version this attempt opened,
        # rather than derived from the asset later, where a newer upload would silently repoint it.
        "artifact_version_id": inputs.artifact_version_id,
        "scopes": list(inputs.scopes) or [{"scope_id": inputs.scope_id, "asset_id": inputs.asset_id,
                                           "perspective": "source"}],
        "findings": sorted(inputs.occurrences, key=lambda o: (o["weakness_id"], o["locator"]["path"],
                                                              o["locator"].get("start_line", 0), o["fingerprint"])),
        "coverage": {"counts": dict(sorted(inputs.counts.items())),
                     "records": sorted(inputs.coverage_records, key=lambda x: x["check_id"])},
        "not_applicable": inputs.inapplicable,
        "exclusions": inputs.exclusions,
        "comparison": inputs.comparison,
        "limitations": inputs.limitations, "partial": inputs.partial, "code_index": inputs.code_index,
        "manifest": inputs.manifest,
        # The static answers that stood in for model judgment (D4's fallback, surfaced at review level):
        # marked degraded, with the fixed safe message and the model accounting of the failed request.
        "fallbacks": sorted(inputs.fallbacks, key=lambda f: f["unit"]),
        "model": inputs.model,
        # The two sections phase 3 adds (E1.4): what the owner declared, and where the observed findings are. Both are
        # present on every report-4 body, even when nothing was declared, so a reader never has to tell "none" from
        # "published before the section existed".
        "declared": declared_section(inputs.declared, inputs.source_created_at),
        # P6.4: the scopes stay separate. A review compares rounds of one asset; two scopes in one report are listed
        # beside each other and are never compared to each other, and each finding is counted in the scope it was
        # observed in and nowhere else.
        "scope_rollup": scope_rollup(list(inputs.scopes) or [{"scope_id": inputs.scope_id}], inputs.occurrences),
        "scope_comparison": scope_comparison(list(inputs.scopes) or [{"scope_id": inputs.scope_id}]),
        "observed": {"scope_ids": [inputs.scope_id], "finding_count": len(inputs.occurrences),
                     "note": OBSERVED_NOTE},
    }


def declared_section(items: Sequence[DeclaredItem], source_created_at: datetime | None) -> dict[str, Any]:
    """The ``declared`` section: one row per declared thing, and the stale flag computed once per row.

    An item is stale in either of two ways, and the note says which one happened. It was captured before the source
    version this review read, which is a comparison between two timestamps the body already carries, so a reader can
    recompute it from the document and it needs no configured window; or its bytes came back from the store as
    something other than the file its digest names, which a reader reads off the note because the bytes themselves are
    never in the body. The bytes are checked first: a declaration that is not the one that was declared is not made
    current by being recent. An item with no capture time and no read is not stale: nothing says it is old, and calling
    it stale would be a guess.
    """
    rows: list[dict[str, Any]] = []
    for item in sorted(items, key=lambda i: (i.kind, i.label)):
        older = (item.captured_at is not None and source_created_at is not None
                 and item.captured_at < source_created_at)
        note = _BYTES_NOTES.get(item.bytes_state or "")
        if note is None and older:
            note = DECLARED_STALE_NOTE
        rows.append({
            "kind": item.kind, "label": item.label,
            "artifact_version_id": item.artifact_version_id, "digest": item.digest,
            "source": item.source,
            "captured_at": item.captured_at.isoformat() if item.captured_at is not None else None,
            "environment": item.environment,
            "size_bytes": item.size_bytes,
            "stale": note is not None,
            "stale_note": note,
        })
    any_stale = any(row["stale"] for row in rows)
    # The section's own sentence names the worst fault any of its rows found, in a fixed order, so two runs of one body
    # say the same thing about it: a file that is not the declared file outranks a file that could not be read, which
    # outranks one that is merely older than the code.
    notes = {row["stale_note"] for row in rows if row["stale"]}
    section_note = next((n for n in (DECLARED_DIGEST_MISMATCH_NOTE, DECLARED_BYTES_UNREADABLE_NOTE,
                                     DECLARED_STALE_NOTE) if n in notes), None)
    return {"items": rows, "stale": any_stale, "stale_note": section_note if any_stale else None}


def scope_rollup(scopes: Sequence[dict[str, Any]], occurrences: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """How many findings each scope holds, and the count that could not be placed in one.

    Every finding is counted once, in the scope it carries. A finding whose scope is not one of the report's is counted
    in ``unassigned`` rather than folded into a scope it does not belong to, so ``sum(counts) + unassigned`` is the number
    of findings and never more: nothing is counted twice across scopes.
    """
    known = [str(scope.get("scope_id")) for scope in scopes]
    counts = {scope_id: 0 for scope_id in known}
    unassigned = 0
    for occurrence in occurrences:
        scope_id = occurrence.get("scope_id")
        if scope_id is not None and str(scope_id) in counts:
            counts[str(scope_id)] += 1
        elif len(known) == 1:
            counts[known[0]] += 1
        else:
            unassigned += 1
    return {"counts": [{"scope_id": scope_id, "finding_count": counts[scope_id]} for scope_id in known],
            "unassigned": unassigned}


def scope_comparison(scopes: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Whether this report compares its scopes with each other, and why not.

    It never does. A comparison in this product is between two rounds of the same asset (C1); a review that read two
    scopes lists both and says plainly that they were not compared, rather than producing a difference between two
    things that are not the same thing.
    """
    ids = [str(scope.get("scope_id")) for scope in scopes]
    if len(ids) < 2:
        return {"compared": False, "reason": "one_scope", "scope_ids": ids,
                "note": "This review read one scope, so there is nothing to compare across scopes."}
    return {"compared": False, "reason": "scopes_are_not_compared", "scope_ids": ids,
            "note": "This review read more than one scope. They are listed separately and are not compared to each "
                    "other; a comparison is between two rounds of the same asset."}


def build_body(inputs: ReportInputs) -> str:
    """The canonical serialisation stored in ``reports.payload_ref`` and hashed for ``projection_digest``."""
    return json.dumps(build_payload(inputs), sort_keys=True, separators=(",", ":"))


def body_digest(body: str) -> str:
    """The digest a report row carries and every reader re-checks against the body it was served."""
    return hashlib.sha256(body.encode()).hexdigest()
