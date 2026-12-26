"""Stage ``validation``: cluster the observations, decide every cluster with the policy, and let the reviewer see what
the policy left unresolved.

Deterministic observations are clustered first and never touched again; proposed candidates become separate clusters. The
validation policy decides every cluster, and the conditional reviewer sees only the clusters the policy left unresolved,
AI-origin first, inside what the specialists left unspent. Every reviewed candidate is a checkpointed unit
(``d5:review:<fingerprint>``), so a resumed attempt reloads the reviews already committed and calls the model only for the
rest.

A stop request means the reviewer did not finish its work, whatever it had reviewed by then, so its coverage is never
"executed" (ADR-032). A cancelled run publishes no report, and this record stays truthful for the code and the tests that
read the analysis.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import Engine

from tracex.core.limits import Limits
from tracex.core.snapshot import SnapshotFile
from tracex.core.stop import StopSignal
from tracex.deterministic.adjudicate import validation
from tracex.deterministic.catalog import Registry
from tracex.engine.stages.specialist import (
    R_CANCELLED,
    R_PARTIAL_REVIEW,
    R_REVIEWER_UNAVAILABLE,
    REVIEW_UNIT,
    REVIEWER_ID,
    AgentRecord,
    SpecialistStage,
    _watched_run,
    clamped_share,
    one_loop,
    per_call,
    run_in,
)
from tracex.engine.state import commit_outcome, load_committed, record_agent_run, record_skip
from tracex.infrastructure.jobs import leases
from tracex.modules.code_intelligence.model import CodeIndex
from tracex.modules.findings.identity import Cluster, cluster_candidates_apart
from tracex.modules.reviews.stages import VALIDATION
from tracex.seam import (
    R_BUDGET,
    AgentProfile,
    AgentSide,
    AgentTask,
    BudgetShares,
    ReviewBudget,
    agent_side,
    evidence_item,
)
from tracex.seam import SpecialistSeam as SpecialistSeam


@dataclass
class Analysis:
    clusters: list[Cluster]
    decisions: dict[str, validation.Decision]  # by cluster fingerprint, the final decision
    first_decisions: dict[str, validation.Decision]  # deterministic decision, kept when a reviewer changed or annotated it
    agents: list[AgentRecord]
    notes: dict[str, list[str]]  # fingerprint -> interpretation texts (AGT-002) shown next to the finding
    stage_state: str  # specialist_analysis stage: completed | skipped | failed
    stage_reason: str | None
    limitations: list[str]
    partial: bool
    cancelled: bool = False

def _line_counts(root: Path, paths: set[str], index: CodeIndex | None = None) -> tuple[dict[str, int], frozenset[str]]:
    """Lines per file, and which of the named files could not be read at all.

    The two answers are kept apart on purpose. A file that is not in the snapshot and a file the snapshot holds but this
    process could not open are different facts: the first says the tool pointed outside the tree it was given, the second
    says nobody checked, and a locator is only rejected for the first (ERR-13, IMP-10).
    """
    out: dict[str, int] = {}
    unreadable: set[str] = set()
    # The index measured the files it read, so the count comes from there instead of opening the file again. A path the
    # index did not read - a Python file, an unsupported format, one too large - is counted here as it always was
    # (IMP-31).
    measured = {f.path: f.line_count for f in (index.files if index is not None else []) if f.line_count is not None}
    for rel in paths:
        if rel in measured:
            out[rel] = measured[rel]
            continue
        try:
            with (root / rel).open("rb") as handle:
                total, last = 0, b""
                while chunk := handle.read(1 << 20):
                    total += chunk.count(b"\n")
                    last = chunk[-1:]
                out[rel] = total + (1 if last and last != b"\n" else 0)
        except OSError:
            unreadable.add(rel)
    return out, frozenset(unreadable)

def validate(engine: Engine, job: leases.ClaimedJob, seam: SpecialistSeam | None, budget: ReviewBudget | None,
             limits: Limits, spec: SpecialistStage, *, reg: Registry, snap_root: Path, files: Mapping[str, SnapshotFile],
             index: CodeIndex | None, known_obs: Sequence[dict[str, Any]], now: datetime, stop: StopSignal | None,
             eligible_paths: frozenset[str], profiles: Mapping[str, AgentProfile] | None = None,
             clock: Callable[[], datetime] | None = None, side: AgentSide | None = None) -> Analysis:
    """Stage ``validation``: cluster, decide with the policy, and let the conditional reviewer see what is unresolved."""
    side = side or agent_side()
    profs = dict(profiles or side.load_profiles())
    # The attempt clock, the same one the driver reads the review's wall clock against. An agent row is stamped with the
    # time the attempt reached it, not with the run's ``now``, which is when the attempt started: a reviewer that ran
    # minutes into a review was recorded as having run at its first second (ERR-16).
    clock = clock or (lambda: now)
    agents = list(spec.agents)
    limitations = list(spec.limitations)
    partial = spec.partial
    # Tool observations are clustered first and fixed; a model candidate becomes a separate cluster (H4).
    clusters = cluster_candidates_apart(list(known_obs), list(spec.agent_obs), index)
    counts, unreadable = _line_counts(snap_root, {str(o["locator"]["path"]) for cl in clusters for o in cl.observations},
                                      index)
    # A path the snapshot does not hold at all is not unreadable; it is absent, and that is the locator's own problem.
    unreadable = frozenset(path for path in unreadable if path in files)
    ref_by_obs = {id(o): evidence_item(o).ref for cl in clusters for o in cl.observations}
    subjects = {cl.fingerprint: validation.Subject(
        cl.weakness_id, tuple(cl.observations), counts, eligible_paths,
        frozenset((reg.weaknesses.get(cl.weakness_id) or {}).get("rule_refs", [])), unreadable) for cl in clusters}
    first = {fp: validation.evaluate(s) for fp, s in subjects.items()}
    final = dict(first)
    cancelled = False
    if seam is not None and budget is not None and spec.shares is not None:
        final, rev_agents, rev_limits, rev_partial, cancelled = _review(
            engine, job, seam, budget, profs, reg, snap_root, files, index, limits, now, stop, clusters, subjects,
            first, spec.shares, spec.specialist_unavailable, clock, side=side)
        agents += rev_agents
        limitations += rev_limits
        partial = partial or rev_partial
    notes = {cl.fingerprint: sorted({t for o in cl.observations for t in spec.notes_by_ref.get(ref_by_obs[id(o)], [])})
             for cl in clusters}
    return Analysis(clusters, final, first, agents, {k: v for k, v in notes.items() if v}, spec.stage_state,
                    spec.stage_reason, limitations, partial, cancelled)

def _reviewer_coverage(eligible: int, reviewed: int, reasons: list[str]) -> tuple[str, str | None]:
    """The reviewer's coverage state and reason from what it actually reviewed (M5)."""
    if reviewed == eligible:
        return "executed", None
    first = reasons[0] if reasons else R_PARTIAL_REVIEW
    if reviewed == 0:
        return ("budget_limited" if first == R_BUDGET else "failed"), first
    return ("budget_limited" if R_BUDGET in reasons else "executed"), (R_BUDGET if R_BUDGET in reasons else R_PARTIAL_REVIEW)

def _review(engine: Engine, job: leases.ClaimedJob, seam: SpecialistSeam, budget: ReviewBudget,
            profs: Mapping[str, AgentProfile], reg: Registry, root: Path, files: Mapping[str, SnapshotFile],
            index: CodeIndex | None, limits: Limits, now: datetime, stop: StopSignal | None, clusters: list[Cluster],
            subjects: Mapping[str, validation.Subject], first: Mapping[str, validation.Decision], shares: BudgetShares,
            specialists_unavailable: bool, clock: Callable[[], datetime] | None = None,
            side: AgentSide | None = None,
            ) -> tuple[dict[str, validation.Decision], list[AgentRecord], list[str], bool, bool]:
    """The conditional reviewer: only unresolved candidates, AI-origin first, inside what the specialists left unspent.

    Each reviewed candidate is a checkpointed unit (``d5:review:<fingerprint>``), so a resumed attempt reloads the
    reviews already committed and calls the model only for the rest. The reviewer's pool is the reserved third plus
    what the specialists left; whatever they overshot their own pool by is taken from it (H3).
    """
    side = side or agent_side()
    prof = profs[REVIEWER_ID]
    clock = clock or (lambda: now)  # a caller that does not carry the attempt clock keeps the old behaviour
    pool_calls, pool_tokens = shares.reviewer_pool()
    final: dict[str, validation.Decision] = dict(first)
    todo = sorted((cl for cl in clusters if validation.needs_reviewer(first[cl.fingerprint], subjects[cl.fingerprint])),
                  key=lambda cl: (subjects[cl.fingerprint].origin != "agent", cl.weakness_id, cl.path, cl.start_line,
                                   cl.fingerprint))
    # The outage is checked before the empty todo on purpose (owner decision, 13 December 2026). specialists_unavailable
    # is true only when every specialist failed on an unreachable model, so no candidate the model could raise exists and
    # an empty todo is a consequence of the outage, not of the policy having settled every finding. Reported as
    # no_unresolved_candidates it would say the policy decided the open findings, which is false in the way that matters:
    # there were none to decide, because nothing could be produced.
    if specialists_unavailable:  # the model could not be reached for any specialist: the reviewer has no model either
        record_skip(engine, job, REVIEWER_ID, prof.profile_version, R_REVIEWER_UNAVAILABLE, now)
        # An unreachable model implies an empty todo: the flag is true only when every specialist task failed on it, so
        # no candidate the model could raise exists. The first arm is therefore reachable only from the unit test that
        # drives _review directly with a non-empty todo; the other two are the live ones, and the last is a repository
        # with no findings at all, where claiming findings would be a report about something that does not exist.
        if todo:
            tail = f"so {len(todo)} candidate(s) keep their deterministic decisions"
        elif clusters:
            tail = "so the rule-origin findings keep their deterministic decisions"
        else:
            tail = "and no candidate could be raised; the deterministic results stand"
        return (final, [AgentRecord(REVIEWER_ID, "skipped", R_REVIEWER_UNAVAILABLE, "skipped", eligible=len(todo))],
                [f"{REVIEWER_ID} did not run: the model could not be reached, {tail}"], True, False)
    if not todo:
        # Recorded like every other skip: a skip that leaves no row is invisible in the one table a reader checks for
        # what each agent did, and having one skip path write a row and the other not is the inconsistency that makes
        # the table untrustworthy.
        record_skip(engine, job, REVIEWER_ID, prof.profile_version, "no_unresolved_candidates", now)
        return final, [AgentRecord(REVIEWER_ID, "skipped", "no_unresolved_candidates", "skipped")], [], False, False
    rid = record_agent_run(engine, job, VALIDATION, REVIEWER_ID, f"{job.run_id}:{REVIEWER_ID}", prof.profile_version,
                      {"max_calls": pool_calls, "max_tokens": pool_tokens, "restore_tokens": per_call(budget)}, "running",
                      clock(), unit_id=REVIEW_UNIT)
    used_calls = used_tokens = fresh_calls = fresh_tokens = 0
    reasons: list[str] = []
    reviewed = 0
    cancelled = False
    with one_loop() as loop:
        for cl in todo:
            unit = f"{REVIEW_UNIT}:{cl.fingerprint}"
            loaded = load_committed(engine, job, unit)
            if loaded is not None:
                outcome = loaded[0]
            else:
                if cancelled or (stop is not None and stop.stopped):
                    cancelled = True
                    reasons.append(R_CANCELLED)
                    continue  # counted as not reviewed
                left_calls, left_tokens = clamped_share(budget, pool_calls - used_calls, pool_tokens - used_tokens)
                if left_calls <= 0 or left_tokens <= 0:
                    reasons.append(R_BUDGET)
                    continue
                items = tuple(evidence_item(o) for o in cl.observations)
                task = AgentTask(f"{job.run_id}:{REVIEWER_ID}:{cl.fingerprint}", REVIEWER_ID, items, (), left_calls, left_tokens)
                ctx = side.build_context(prof, task, root=root, files=files, index=index, weaknesses=reg.weaknesses,
                                    max_file_bytes=limits.model_eligible_file_bytes, share_code=seam.sharing_now())
                summary = "POLICY RESULT (computed by the application): " + "; ".join(
                    f"{p.name}={p.state}" for p in first[cl.fingerprint].predicates)
                outcome = run_in(loop, _watched_run(prof, task, ctx, summary, seam.model, seam.generate_for(rid, budget),
                                                   stop))
                if outcome.state == "cancelled":
                    cancelled = True
                    reasons.append(R_CANCELLED)
                    used_calls += outcome.model_calls
                    used_tokens += outcome.charged_tokens
                    fresh_calls += outcome.model_calls
                    fresh_tokens += outcome.charged_tokens
                    continue
                commit_outcome(engine, job, unit, outcome, budget, now, None)
                fresh_calls += outcome.model_calls
                fresh_tokens += outcome.charged_tokens
            used_calls += outcome.model_calls
            used_tokens += outcome.charged_tokens
            if outcome.state != "completed" or outcome.reviewer is None:
                reasons.append(outcome.reason or "internal_error")
                continue
            reviewed += 1
            final[cl.fingerprint] = validation.apply_review(first[cl.fingerprint], subjects[cl.fingerprint], outcome.reviewer)
    unreviewed = len(todo) - reviewed
    cov_state, cov_reason = _reviewer_coverage(len(todo), reviewed, reasons)
    if cancelled:
        # Decided in ADR-032: a stop request means the reviewer did not finish its work, whatever it had reviewed by
        # then, so its coverage is never "executed". (A cancelled run publishes no report, so this record is not shown
        # to a reader; it is kept truthful for the code and the tests that read the analysis.)
        cov_state, cov_reason = "failed", R_CANCELLED
    if cancelled:
        state, reason = "cancelled", None
    elif reviewed == 0:
        state, reason = "failed", reasons[0] if reasons else "internal_error"
    else:
        # The reviewer finished, so its row is completed; a partial or budget-limited review carries the same reason as its
        # coverage record, so /status and the report cannot disagree about a review that judged only some candidates.
        state, reason = "completed", cov_reason
    # model_calls/charged_tokens are what status shows (every attempt's reviews); attempt_* is what this attempt
    # dispatched itself, the part a restart must restore from (the reloaded reviews were restored from their own rows)
    usage = {"model_calls": used_calls, "charged_tokens": used_tokens, "budget_stopped": budget.stopped,
             "attempt_calls": fresh_calls, "attempt_tokens": fresh_tokens}
    record_agent_run(engine, job, "", "", "", "", {}, state, clock(), rid, reason, usage, ended=True)
    # every distinct cause, in the order met, so a mixed failure is not reduced to whichever came first
    why = ", ".join(dict.fromkeys(reasons)) or "unknown"
    limits_text = [f"{REVIEWER_ID}: {unreviewed} of {len(todo)} candidate(s) were not reviewed ({why}); "
                   "the deterministic decisions stand"] if unreviewed else []
    record = AgentRecord(REVIEWER_ID, state, reason, cov_state, used_calls, used_tokens, len(todo), reviewed, [], cov_reason)
    return final, [record], limits_text, bool(unreviewed), cancelled
