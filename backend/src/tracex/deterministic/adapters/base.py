"""The adapter contract: what an adapter owns, what it must not do, and the two numbers every run states.

Rebuild plan section 3.4. An adapter is the only place a tool's own output is read, and it reads exactly one tool at
one pinned version. Everything after it reads :class:`tracex.core.findings.Finding`.

What an adapter owns: reading one tool's output at one pinned version; emitting every result it was given, including
the ones it cannot map, as :class:`Unmapped` with the hash of the raw record; declaring its tool id, version and the
versions it was tested against; and declaring, in words, what it cannot express.

What an adapter must not do: apply a severity policy beyond mapping the tool's own word, dedupe, invent a location or
a rule id or a weakness id, reach the network, or drop a result quietly. The envelope enforces the last one: a result
that produces no finding is either unmapped or discarded with a reason, and :class:`AdapterResult` refuses to be built
when the numbers do not add up.
"""

from __future__ import annotations

import hashlib
import json
from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from tracex.core.findings import (
    Confidence,
    Evidence,
    Finding,
    Location,
    Reporter,
    Severity,
    Weakness,
    finding_id_for,
)


class AdapterRefused(Exception):  # noqa: N818 - a refusal, named for what it is
    """The payload cannot be converted at all, and saying so is the only honest answer.

    Raised for output that is not the tool's JSON, for output from a version the adapter was not tested against, and
    for a tool that reports its own run as failed. A tool that failed is a limitation of the run, not silence.
    """

    def __init__(self, reason: str, detail: str) -> None:
        super().__init__(f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail


@dataclass(frozen=True)
class Unmapped:
    """A result the adapter was given and could not map to a catalogue row, kept rather than dropped."""

    raw_ref: str
    payload_hash: str
    reason: str


@dataclass(frozen=True)
class Discarded:
    """A result that cannot be a finding at all, with the reason a reviewer reads."""

    raw_ref: str
    reason: str


@dataclass(frozen=True)
class AdapterResult:
    """One tool's output, converted, with the arithmetic that makes "nothing was dropped" checkable.

    ``received`` is what the tool reported. It must equal findings + unmapped + discarded, and the constructor refuses
    any other answer, so an adapter that loses a result fails at the point it lost it rather than in a report months
    later.
    """

    findings: tuple[Finding, ...]
    received: int
    unmapped: tuple[Unmapped, ...] = ()
    discarded: tuple[Discarded, ...] = ()
    scanned: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        counted = len(self.findings) + len(self.unmapped) + len(self.discarded)
        if counted != self.received:
            raise ValueError(f"{counted} results accounted for, but the tool reported {self.received}")

    def counts(self) -> dict[str, int]:
        """The two numbers the plan asks a run to state, and the split behind them."""
        return {"received": self.received, "findings": len(self.findings),
                "unmapped": len(self.unmapped), "discarded": len(self.discarded)}


@dataclass(frozen=True)
class RunContext:
    """What the adapter cannot know and must not invent: which snapshot this is and which coverage record covers it."""

    snapshot_digest: str
    coverage: str


class Adapter(ABC):
    """One tool's converter. A new tool costs this and nothing else in the pipeline.

    An abstract base rather than a protocol so that the declared version, the versions it was tested against and what it
    cannot express are part of the contract the type checker enforces, not a convention a new adapter can forget.
    """

    #: The tool's id, as the catalogue and the registry know it.
    tool_id: str
    #: The one version this adapter converts. Output that states another version is refused, not converted.
    tool_version: str
    #: Every version this adapter was tested against, which is what a refusal message names.
    tested_versions: tuple[str, ...]
    #: What this adapter cannot express, in words a reviewer can check against a finding's limitations.
    cannot_express: tuple[str, ...]
    #: The catalogue's rule-id-to-weakness map, set by :func:`tracex.deterministic.adapters.shipped` from the check
    #: records. It is what lets two tools reporting one weakness produce one finding id rather than two.
    weaknesses: Mapping[str, str] = {}

    @abstractmethod
    def convert(self, payload: bytes, context: RunContext) -> AdapterResult: ...


def payload_hash(record: Any) -> str:
    """The sha256 of one raw record, so an unmapped result can be checked against the tool's own output."""
    return "sha256:" + hashlib.sha256(json.dumps(record, sort_keys=True, default=str).encode()).hexdigest()


def load_json(payload: bytes, *, tool_id: str) -> Any:
    """The payload as JSON, or a refusal. A tool that wrote half a file is a failed run, not an empty result."""
    if not payload.strip():
        raise AdapterRefused("malformed", f"{tool_id} wrote no output")
    try:
        return json.loads(payload)
    except json.JSONDecodeError as exc:
        raise AdapterRefused("malformed", f"{tool_id} output is not JSON: {exc.msg} at line {exc.lineno}") from exc


def check_version(declared: str | None, tested: tuple[str, ...], *, tool_id: str) -> None:
    """A finding whose tool version is not one the adapter was tested against is not evidence.

    The plan says so in section 3.2, and the alternative is worse: converting an unknown version's output on the
    assumption that its shape did not change, which is exactly how a tool's new field silently becomes a finding.
    """
    if declared is None:
        raise AdapterRefused("version_unstated", f"{tool_id} did not say which version produced this output")
    if declared not in tested:
        raise AdapterRefused("version_untested", f"{tool_id} {declared} was not tested against {', '.join(tested)}")


#: The anchor an adapter uses: the whole module, because an adapter holds no code index. ``modules.findings.identity``
#: computes the same value for a finding outside every named unit, so the two agree until the identity stage re-keys it.
MODULE_ANCHOR = "module"

#: The tool's own word for severity, mapped to the five levels the schema has. Nothing else is inferred: a tool that
#: says ``ERROR`` is a tool with an opinion, and the level keeps ``source="rule_level"`` so a reader can see whose.
_SEVERITY_WORDS = {"critical": "critical", "high": "high", "error": "high", "medium": "medium", "moderate": "medium",
                   "warning": "medium", "low": "low", "info": "low", "note": "low", "informational": "low"}


def level_of(word: str | None) -> str:
    """The level a tool's word maps to, or ``unknown``. Unknown is reported as unknown, never guessed upward."""
    return _SEVERITY_WORDS.get((word or "").strip().lower(), "unknown")


def build_finding(context: RunContext, *, key: str, path: str, tool_id: str, tool_version: str,
                  rule_id: str | None = None, ruleset: str | None = None, severity_hint: str | None = None,
                  raw_ref: str | None = None, start_line: int | None = None, end_line: int | None = None,
                  start_column: int | None = None, end_column: int | None = None, weakness: Weakness | None = None,
                  weakness_id: str | None = None, snippet: str | None = None,
                  limitations: tuple[str, ...] = ()) -> Finding:
    """One finding, built the same way by every adapter, so the schema's rules are not restated five times.

    ``weakness_id`` is the catalogue row the tool's rule proves, when the adapter was given one, and it is the key the
    id is computed over: two tools reporting one weakness in one file then produce one id and merge into one finding.
    Without it the tool's rule id is the key, which is what an unmapped rule has. The anchor is ``module`` because an
    adapter has no code index and must not invent one: the identity stage re-keys the finding to the enclosing named
    unit when it has the index, exactly as ``cluster_observations`` already does for observations. A line number is
    never part of the id, which is what makes the same problem keep its id when lines shift.
    """
    return Finding(
        snapshot_digest=context.snapshot_digest,
        finding_id=finding_id_for(weakness_id or key, path, MODULE_ANCHOR, 0),
        weakness=weakness or (Weakness(weakness_id=weakness_id) if weakness_id else None),
        location=Location(path=path, start_line=start_line, start_column=start_column,
                          end_line=end_line, end_column=end_column),
        reported_by=(Reporter(tool_id=tool_id, tool_version=tool_version, rule_id=rule_id, ruleset=ruleset,
                              severity_hint=severity_hint, raw_ref=raw_ref),),
        severity=Severity(level=level_of(severity_hint), source="rule_level", scale="tool"),
        confidence=Confidence(),
        evidence=Evidence(snippet=snippet[:300] if snippet else None),
        coverage=context.coverage,
        limitations=limitations,
    )
