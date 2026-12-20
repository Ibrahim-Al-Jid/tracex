"""What a normaliser hands back, and the arithmetic that has to hold before it can.

An adapter's job is to turn one engine's raw output into observations, and the way it goes wrong is not by failing
loudly: it is by dropping a result quietly, so a run that read forty findings publishes thirty and says nothing. The
guard is arithmetic the tool itself supplies. Each engine says how many things it found - Semgrep's ``results`` list,
Gitleaks' array, Trivy's failing checks, OSV's advisory groups, internal-checks' own results - and that number has to
equal the observations built plus every result the adapter decided to leave out, each with the reason it was left out. A
normaliser that drops a result without declaring it fails to build (detection catalogue, step 0.2).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


class AccountingBroken(RuntimeError):
    """A tool's own count and the observations plus declared exclusions disagree. The run does not continue."""


@dataclass(frozen=True)
class Exclusion:
    """Results the adapter left out, and why. One entry per reason, with the number it covers."""

    reason: str
    count: int
    detail: str

    def __post_init__(self) -> None:
        if not self.reason or not self.detail:
            raise AccountingBroken("an exclusion needs a reason code and a sentence saying what it covers")
        if self.count < 1:
            raise AccountingBroken(f"{self.reason}: an exclusion with no results is not an exclusion")


@dataclass(frozen=True)
class ToolOutput:
    """One tool's output, adapted: what it found, what was left out, and the count that has to add up."""

    observations: list[dict[str, Any]]
    #: The files the tool itself reported reading, or ``None`` when it does not report a read set at all. The two are
    #: not the same claim: an empty list says the tool read nothing, and ``None`` says nobody can say what it read from
    #: its output. Coverage records the second as "does not report", never as a count (ERR-01).
    scanned: list[str] | None
    reported: int
    exclusions: list[Exclusion] = field(default_factory=list)
    # The check ids the tool reported on at all, passed or failed. Empty when a tool does not report per check, which
    # is every tool but trivy: a check nobody reported is not evidence of a clean file, so coverage can only say
    # "not observed" for a tool that names the checks it evaluated.
    checks_seen: frozenset[str] = frozenset()
    #: Whether this tool's output carries a per-check verdict at all. It is what tells "the tool reported none" apart
    #: from "this tool does not report per check": an empty ``checks_seen`` from a tool whose report holds verdicts means
    #: every registered check went unmentioned, which is a gap; the same empty set from any other tool means nothing
    #: (ERR-14).
    reports_checks: bool = False
    #: Whether this output names per-check verdicts at all - a passed check as well as a failed one. A tool that
    #: reports findings only has nothing to say about the checks it did not flag, and one that names verdicts has
    #: said something about every check it does not name: nothing. The two are different contracts, so the
    #: difference is declared here rather than inferred from how many ids one run happened to produce (ERR-14).
    names_verdicts: bool = False

    def __post_init__(self) -> None:
        excluded = sum(exclusion.count for exclusion in self.exclusions)
        if self.reported != len(self.observations) + excluded:
            raise AccountingBroken(
                f"{self.reported} result(s) reported, {len(self.observations)} observation(s) built and {excluded} "
                f"excluded: {self.reported - len(self.observations) - excluded} result(s) unaccounted for")

    @property
    def excluded(self) -> int:
        return sum(exclusion.count for exclusion in self.exclusions)
