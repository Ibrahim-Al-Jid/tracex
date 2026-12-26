"""The stored report body as the contract declares it.

``modules/reviews/projection.py`` builds the body and owns its keys; this module only names them, so the generated
client types describe what a report actually holds instead of falling back to ``Record<string, unknown>``. Nothing here
validates or reshapes a served report: the route answers the bytes that were stored, and an older report that lacks a
field the projection writes today stays readable because the field is optional here too.

A change on either side is a change to a published document (ADR-050), so the keys are held together by a test:
``tests/test_report_contract.py`` builds a body with the projection and fails if the two disagree.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class ReportProjectOut(BaseModel):
    """The names the review was scanned under, recorded at publish so a later rename cannot rewrite a report."""

    id: str
    name: str | None = Field(default=None, description="Null when the project had no name when the run was published.")


class ReportAssetOut(BaseModel):
    id: str
    identifier: str | None = Field(default=None, description="Null when the asset had no identifier when published.")


class ReportScopeOut(BaseModel):
    scope_id: str
    asset_id: str
    perspective: str


class ReportEvidenceOut(BaseModel):
    """One evidence row a finding carries: where it is and the digest of the bytes it was read from."""

    id: str
    # The locator's keys follow the analyzer that produced it, so it stays open here for the same reason EvidenceOut
    # keeps it open: a fixed model would drop a kind's coordinates or invent fields the tool never set.
    locator: dict[str, Any]
    content_digest: str
    source_kind: str


class ReportSnippetLineOut(BaseModel):
    number: int
    text: str
    offending: bool


class ReportSnippetOut(BaseModel):
    """The code block the report kept for a finding, with the proof that it is the block that was reviewed."""

    path: str
    start_line: int
    end_line: int
    digest: str
    masked_lines: int
    verification: str = Field(description="`digest_verified` when the stored bytes hashed to what the scan recorded.")
    lines: list[ReportSnippetLineOut]


class ReportFindingOut(BaseModel):
    finding_id: str
    fingerprint: str
    weakness_id: str
    weakness_name: str | None = Field(
        default=None, description="The weakness record's name at publish time; null when the catalogue had none.")
    validation_state: str
    locator: dict[str, Any]
    evidence_digest: str
    merged_observations: int
    severity: str
    confidence: str
    priority: str
    # What the assessment escalated on, recorded with the finding so a later change to the asset cannot rewrite it
    # (ADR-036). Optional because a body published before the assessment read them does not carry them.
    exposure: str | None = Field(default=None, description="The asset's declared exposure the assessment used.")
    asset_criticality: str | None = Field(default=None, description="The asset's declared criticality it used.")
    occurrence_id: str
    needs_review: bool
    origin: str | None = Field(default=None, description="`rule` for a deterministic finding, `agent` for a model one.")
    agent_notes: list[str] = Field(default_factory=list, description="What the model recorded about this finding.")
    validation: dict[str, Any] | None = Field(
        default=None,
        description="The validation decision behind `validation_state`: evidence level, method, policy version, the "
                    "predicates that were run and any contradiction found.")
    lifecycle: str
    evidence: list[ReportEvidenceOut]
    suggested_resolution: str | None = None
    snippet: ReportSnippetOut | None = Field(
        default=None, description="The block the report kept for this finding; absent when it kept none.")
    snippet_status: str | None = Field(
        default=None, description="Why there is no block, e.g. `digest_mismatch` or `not_stored`.")


#: The coverage states a record can carry, from the schema's own vocabulary: the CHECK on ``coverage_records.state`` is
#: built from this tuple, so the database, the code and this contract name the same eight words (ERR-20, IMP-19).
#: ``unverified`` is the row a run writes for a stored artifact link it could not confirm (ADR-057); it is in the records
#: and not in the counts, because a link is not a check.
CoverageState = Literal["executed", "skipped", "unsupported", "not_applicable", "failed", "budget_limited", "unclaimed",
                        "unverified"]


class ReportCoverageRecordOut(BaseModel):
    check_id: str
    state: CoverageState
    reason: str | None = None
    eligible_count: int
    reviewed_count: int


class ReportCoverageOut(BaseModel):
    counts: dict[str, int]
    records: list[ReportCoverageRecordOut]


class ReportInapplicableOut(BaseModel):
    check_id: str
    reason: str | None = None


class ReportExclusionOut(BaseModel):
    """A path the snapshot left out, with the stable reason code (e.g. `nested_archive_not_opened`)."""

    path: str
    reason: str


class ReportManifestOut(BaseModel):
    """The run manifest the report was produced with: schema, classifier, versions, budgets and the limits digest."""

    id: str
    schema_version: str
    classifier_version: str
    versions: dict[str, str]
    budgets: dict[str, float]
    config_digest: str


class ReportFallbackOut(BaseModel):
    """A static answer that stood in for model judgment: the unit, the public reason code and what it cost.

    ``degraded`` is true on every one the engine records, so a non-empty list means the review is not a full model
    review. ``message`` is the fixed sentence a reader is shown, never a provider's own words.
    """

    unit: str
    reason: str
    message: str
    degraded: bool
    model_calls: int
    charged_tokens: int


class ReportNotObservedFindingOut(BaseModel):
    """A finding of an earlier review that this review did not observe."""

    finding_id: str
    fingerprint: str
    weakness_id: str
    path: str


class ReportNotComparableFindingOut(ReportNotObservedFindingOut):
    """A finding of an earlier review that could not be compared with this one, and the reason it could not."""

    reason: str


class ReportComparisonOut(BaseModel):
    """This review against the one before it, as the two kinds of unaccounted finding rather than a single number."""

    previous_run_id: str | None = None
    new: int
    persisting: int
    reopened: int
    not_observed: list[ReportNotObservedFindingOut]
    not_comparable: list[ReportNotComparableFindingOut]


class ReportModelOut(BaseModel):
    """The model accounting of the review, present when a model connection was pinned to the scan."""

    provider: str
    models: list[str]
    calls: int
    charged_tokens: int
    stopped: bool


class ReportDeclaredItemOut(BaseModel):
    """One thing the owner declared: a contract, an imported observation, or an internal policy.

    ``captured_at`` is when the declared thing entered the system, and it is what ``stale`` is measured from. For an
    imported observation that is the time the exporting system captured it; for a contract or a policy it is the time
    its artifact version was created, which is the same fact about a file the owner uploaded. A declaration that entered
    before the source version this review read may describe code that has since changed, so it is stale and
    ``stale_note`` says so. An item with no time at all is not stale: nothing says it is old, and the flag is false and
    the note is null rather than a guess.
    """

    kind: Literal["openapi", "observation", "policy"]
    label: str
    artifact_version_id: str | None = None
    digest: str | None = Field(default=None, description="sha256 of the declared bytes, when they were stored.")
    size_bytes: int | None = Field(
        default=None, description="The size the declaration's version recorded for its bytes, when it recorded one.")
    source: str | None = Field(default=None, description="Where an imported observation came from.")
    captured_at: str | None = Field(default=None, description="ISO 8601 UTC, as the exporting system recorded it.")
    environment: str | None = Field(default=None, description="The environment an observation describes.")
    stale: bool = Field(description="Captured before the source version this review read, or its stored bytes did not "
                                   "match the digest recorded for it.")
    stale_note: str | None = Field(default=None, description="The sentence to show when `stale` is true.")


class ReportDeclaredOut(BaseModel):
    """The `declared` section: what the owner says, kept apart from what the review observed."""

    items: list[ReportDeclaredItemOut]
    stale: bool = Field(description="True when any item is stale.")
    stale_note: str | None = None


class ReportObservedOut(BaseModel):
    """The `observed` section: where the findings were observed, and where their entries are.

    The entries stay in `findings`; this section names the scopes and the count and says where to read them.
    """

    scope_ids: list[str]
    finding_count: int
    note: str


class ReportScopeCountOut(BaseModel):
    """One scope and how many findings it holds."""

    scope_id: str
    finding_count: int


class ReportScopeRollupOut(BaseModel):
    """The per-scope counts. `unassigned` is a finding whose scope is not one of the report's, counted once and not
    folded into a scope it does not belong to."""

    counts: list[ReportScopeCountOut]
    unassigned: int


class ReportScopeComparisonOut(BaseModel):
    """Whether the report compares its scopes to each other. It never does: a comparison is between two rounds of one
    asset, and two scopes are listed side by side instead."""

    compared: bool
    reason: str
    scope_ids: list[str]
    note: str


class TracexReport(BaseModel):
    """The body ``GET /v1/projects/{project_id}/scans/{scan_id}/report`` serves: the stored report, unchanged.

    The keys are the projection's, in the projection's names: ``build_payload`` records them when the report is
    published, so a rename of a project or an asset does not rewrite a document already reviewed. Fields the projection
    added after the first reports were published are optional, because an older stored body does not carry them and the
    route answers what was stored rather than filling anything in.

    This describes the body the projection writes today (``report-4``). A report published under an earlier schema is
    served exactly as it was stored, so it may carry fewer fields than this schema names, and nothing here validates a
    served report on the way out (ADR-050).
    """

    schema_version: str = Field(description="The report schema, e.g. `report-4` (ADR-050).")
    run_id: str
    scan_id: str
    status: str
    generated_at: str
    snapshot_digest: str
    artifact_version_id: str | None = Field(
        default=None,
        description="The artifact version this review read. Reports published before the field existed do not carry "
                    "it, and the digest cannot stand in for it: two uploads can normalize to the same digest.")
    scopes: list[ReportScopeOut]
    findings: list[ReportFindingOut]
    coverage: ReportCoverageOut
    not_applicable: list[ReportInapplicableOut]
    exclusions: list[ReportExclusionOut]
    comparison: ReportComparisonOut
    limitations: list[str]
    partial: bool
    code_index: dict[str, Any]
    project: ReportProjectOut | None = Field(
        default=None, description="Absent from reports published before the field existed.")
    asset: ReportAssetOut | None = Field(
        default=None, description="Absent from reports published before the field existed.")
    manifest: ReportManifestOut | None = Field(default=None, description="Null when the run recorded none.")
    fallbacks: list[ReportFallbackOut] | None = Field(
        default=None, description="Absent from reports published before the field existed; an empty list is a review "
                                  "that ran as configured.")
    model: ReportModelOut | None = Field(default=None, description="Present when a model connection was pinned.")
    scope_rollup: ReportScopeRollupOut | None = Field(
        default=None, description="Absent from reports published before the field existed (report-4).")
    scope_comparison: ReportScopeComparisonOut | None = Field(
        default=None, description="Absent from reports published before the field existed (report-4).")
    declared: ReportDeclaredOut | None = Field(
        default=None, description="Absent from reports published before the section existed (report-4).")
    observed: ReportObservedOut | None = Field(
        default=None, description="Absent from reports published before the section existed (report-4).")
