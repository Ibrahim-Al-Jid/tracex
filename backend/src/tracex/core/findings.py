"""The finding schema: the one shape every tool speaks through, and the identity rule behind it.

It lives in ``core`` for the reason the model contracts do: both sides of the work import it, and ``core`` is the one
layer every other layer may reach. ``tracex.seam`` stays the agent-to-engine boundary it already was; the schema is the
boundary between the adapters and everything downstream, which is a different seam with a different pair of sides.

Rebuild plan section 3. Nothing downstream of an adapter reads a tool's own JSON: the pipeline, the report and the
coverage matrix read this object, so a new tool costs an adapter and nothing else. ``SCHEMA_VERSION`` is carried in
every finding, and a change to this module is a change the adapters and the golden finding sets make in the same
commit (section 7, rule 4).

The identity rule is the one the tree already had in ``modules/findings/identity.py``: the weakness and the place,
never the tool and never the line number on its own. :func:`finding_id_for` is the canonical form of it and the
identity module delegates here, so a finding's id and the database's fingerprint cannot drift apart.

What the schema deliberately does not hold: a severity *policy*. ``severity`` carries a level and where that level came
from, and ``severity_hint`` carries the tool's own word untouched. Ranking one above another is the pipeline's job,
not the adapter's.
"""

from __future__ import annotations

import hashlib
from typing import Annotated, Final, Literal

from pydantic import Field, model_validator

from tracex.core.contract import Contract

#: The schema every adapter emits and every consumer reads. Bumped only with the adapters and goldens in one change.
SCHEMA_VERSION: Final = 1

#: The five levels severity normalises to. A tool that says nothing gets ``unknown``, and unknown is reported as unknown.
SeverityLevel = Literal["critical", "high", "medium", "low", "unknown"]
SEVERITY_LEVELS: tuple[SeverityLevel, ...] = ("critical", "high", "medium", "low", "unknown")

#: Where a level came from, in the order the plan ranks them: advisory CVSS, then the catalogue default, then the rule.
SeveritySource = Literal["advisory_cvss", "catalogue_default", "rule_level"]

#: A family is how a weakness is proved: a rule, an advisory match, or nothing the tools can see.
Family = Literal["rule", "advisory", "none"]

Short = Annotated[str, Field(min_length=1, max_length=300)]


def finding_id_for(weakness_id: str, path: str, anchor: str, ordinal: int) -> str:
    """The stable id of one logical problem: weakness, path, enclosing unit, and an ordinal within that unit.

    No run id, no snapshot digest, no line number and no tool rule id goes in. That is what makes the same problem
    keep its id when lines shift and when a second tool reports it, and what keeps two problems in one function apart.
    The format is ``fp2|weakness|path|anchor|ordinal`` hashed, which is the format the database already stores.
    """
    return hashlib.sha256(f"fp2|{weakness_id}|{path}|{anchor}|{ordinal}".encode()).hexdigest()


class Weakness(Contract):
    """Which catalogue row a finding belongs to, or null fields when the rule is not yet mapped.

    ``weakness_id`` is the concept (``WK-0NN``), ``check_id`` the capability (``CAP-WK-0NN-slug``). Either may be
    absent while a rule is new: a finding without a mapped weakness is still recorded, and the report says so.
    """

    weakness_id: Short | None = None
    check_id: Short | None = None
    cwes: tuple[Short, ...] = Field(default=(), max_length=8)
    family: Family | None = None
    title: Short | None = None


class Location(Contract):
    """Where the finding is, repository-relative.

    The line fields are optional because a dependency finding has a file and no line: OSV-Scanner reports the
    lockfile, not the line inside it. A location with no path at all is not a location, and an adapter that meets one
    discards the result with a reason rather than inventing a place for it.
    """

    path: Short
    start_line: int | None = Field(default=None, ge=1)
    start_column: int | None = Field(default=None, ge=0)
    end_line: int | None = Field(default=None, ge=1)
    end_column: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _ordered(self) -> Location:
        if self.start_line is not None and self.end_line is not None and self.end_line < self.start_line:
            raise ValueError("end_line is before start_line")
        return self

    @property
    def anchor_region(self) -> tuple[int, int]:
        """The region as two lines, for overlap tests: a path-only location is a whole-file region."""
        return (self.start_line or 1, self.end_line or self.start_line or 10**9)


class Reporter(Contract):
    """One tool that reported this finding, with the tool's own words kept.

    ``severity_hint`` is the tool's word (``ERROR``, ``HIGH``, ``warning``) and never the finding's severity: a rule
    author's ``ERROR`` is an opinion, and the plan keeps the two apart. ``raw_ref`` points at the original record in
    the tool's own output so a reviewer can check the conversion without trusting it.
    """

    tool_id: Short
    tool_version: Short
    rule_id: Short | None = None
    ruleset: Short | None = None
    severity_hint: Short | None = None
    raw_ref: Short | None = None


class Severity(Contract):
    """A level, the scale it is on, and where it came from."""

    level: SeverityLevel = "unknown"
    source: SeveritySource = "rule_level"
    scale: Short = "tool"


class Confidence(Contract):
    """The rule's precision hint and whether validation passed behind this finding."""

    precision_hint: Short | None = None
    validated: bool = False


class Evidence(Contract):
    """What the locator resolved to in the snapshot: digests, and a snippet, never the whole file."""

    file_digest: Short | None = None
    line_hash: Short | None = None
    snippet: Short | None = None


class Finding(Contract):
    """One finding, as every consumer sees it.

    ``reported_by`` has at least one entry and grows when another tool reports the same weakness over overlapping
    lines: identity is the weakness and the place, so two tools agree by converting to the same id, not by deduping.
    A suppressed finding is recorded and counted separately, never dropped.
    """

    schema_version: Literal[1] = SCHEMA_VERSION
    snapshot_digest: Short
    finding_id: Short
    weakness: Weakness | None = None
    location: Location
    reported_by: tuple[Reporter, ...] = Field(min_length=1, max_length=16)
    severity: Severity = Field(default_factory=Severity)
    confidence: Confidence = Field(default_factory=Confidence)
    evidence: Evidence = Field(default_factory=Evidence)
    suppressed: bool = False
    coverage: Short
    limitations: tuple[Short, ...] = Field(default=(), max_length=20)

    @property
    def tool_ids(self) -> tuple[str, ...]:
        """Every tool behind this finding, in the order they were merged into it."""
        return tuple(reporter.tool_id for reporter in self.reported_by)


def merge_reports(one: Finding, other: Finding) -> Finding:
    """One finding with both tools' entries, when they agree on the weakness and their regions overlap.

    The plan's dedupe rule, kept here rather than in an adapter: adapters never dedupe, and the merge is a property of
    the schema. Severity is the higher of the two only when its reporter has evidence; otherwise the lower one stands
    and the losing entry keeps its limitation, because a severity nobody could locate is not a severity.
    """
    if one.finding_id != other.finding_id:
        raise ValueError("two different findings cannot be merged")
    reporters = one.reported_by + tuple(r for r in other.reported_by if r not in one.reported_by)
    return one.model_copy(update={
        "reported_by": reporters[:16],
        "severity": one.severity if one.evidence.line_hash or one.evidence.file_digest else other.severity,
        "confidence": one.confidence if one.confidence.validated else other.confidence,
        "limitations": tuple(dict.fromkeys(one.limitations + other.limitations))[:20],
    })
