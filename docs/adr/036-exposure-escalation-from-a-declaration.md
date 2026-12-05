# ADR-036: Exposure escalation from a declaration the asset owner makes

Status: **accepted** (2026-12-04), Phase 1.2 C5, the item ADR-030 left open. The implementation is this change: `assets.exposure`, `assets.criticality`, `risk-policy-3`, migration 0018 and `PATCH /v1/projects/{project_id}/assets/{asset_id}`.

## Context

Blueprint 05 asks the priority policy to "escalate one band for validated findings with confirmed exposed critical asset or matching KEV, preserve explanation and original severity; never downgrade on unknown reachability". ADR-030 built the KEV half and recorded the rest as not built: "no source says what is internet-facing".

That is still true, and it is the whole problem. A repository contains code, a lockfile and configuration. None of them says whether the service is reachable from the internet, and TraceX does not run the service (that is Phase 5, under separate authorization). A rule that guessed exposure from, say, a Dockerfile exposing a port, or from the presence of `helmet`, would be a guess dressed as a finding, and a wrong escalation is worse than none: it moves a real issue into a queue that gets attention, or a low one into a queue that does not.

The one party that does know is the person who owns the asset. The Blueprint already gives them the vocabulary: "Business asset importance defaults unknown; owner can set low/medium/high/critical."

## Decision

**The owner declares, the policy reads.** Two fields on the asset, both defaulting to `unknown`:

- `exposure`: `unknown`, `internal` or `internet`.
- `criticality`: `unknown`, `low`, `medium`, `high` or `critical`. The column existed since the core schema but nothing could set it and it defaulted to `medium`, a claim no person made; migration 0018 moves that default and those rows to `unknown`.

They are set through `PATCH /v1/projects/{project_id}/assets/{asset_id}` with an Idempotency-Key, either field or both, and the change is audited (`asset.declaration`). The route has the same project gate as every project route, so another account's asset is a 404 with the body a nonexistent one gets.

**Risk policy 3** (`risk-policy-3`). After the base priority from the weakness severity and before the exploit signals and the override:

- only a `validated` finding moves, and only when the asset is declared `internet` **and** `critical`;
- it moves exactly one band: `P3`→`P2`, `P2`→`P1`, `P1`→`P0`, and `P0` stays `P0`;
- nothing else moves. Unknown exposure, unknown criticality, `internal`, a criticality below `critical`, a `needs_review` or `candidate` finding, and a rejected one are all unchanged, and the rationale says which gate stopped it;
- nothing is ever downgraded. A declared `internal` asset with `low` criticality does not lower a `critical` finding, because unknown or declared-low reachability is not a reason to look away;
- severity is preserved exactly as the weakness record gave it. The escalation is a priority decision, and the report keeps saying what the technical severity is.

**The assessment keeps what it read.** `risk_assessments.exposure` and `risk_assessments.asset_criticality` are written with every policy 3 assessment (null on policy 2 rows, which read neither). Changing the asset later does not rewrite the reasoning of a stored assessment, and the report projection carries both fields per finding.

**The report says so.** The limitations name exposure as the owner's declaration, and say that nothing in a repository proves internet reachability.

## Consequences

- Escalation is only as good as the declaration. An asset nobody declared behaves exactly as it did under policy 2, which is the safe direction: silence, not a guess.
- The declaration is per asset, so a project with several sources declares each one. A run assesses every finding against the asset it scanned.
- A person can escalate a finding that is `needs_review` only by validating it, which is what the Blueprint's "validated findings" gate means. The owner override remains the way to move a priority by judgement, with a reason, and it still wins over the computed priority.
- Nothing in code derives exposure. If Phase 5 (authorized dynamic testing) later observes a target directly, observed exposure can become a second input, and that will need its own decision and its own policy version.
- The `medium` default that the core schema gave `criticality` was never read by anything; moving it to `unknown` removes an unearned claim rather than changing behaviour.

## Amendment 2026-12-04: escalation needs stored evidence

Decided by Ibrahim Hamdy on 2026-12-04, delegated.

The decision above gates escalation on the validation state alone. The exposure rule check (`docs/foundation/exposure-rule-check.md`) found a case that gate lets through: a finding that is `validated` with no stored evidence was moved up a band while its confidence stayed `low`. The policy already says that validated without stored evidence "is not a claim this policy will make", so raising the priority on that same claim contradicted it.

The rule is now: only a `validated` finding with at least one stored evidence item, on an asset declared `internet` and `critical`, moves, and it moves one band. A validated finding with no stored evidence keeps its base priority and the rationale says why. Everything else in the decision is unchanged, including the one-band limit, that `P0` stays `P0` and that nothing is downgraded.

This changes the output of `risk-policy-3` for that one case, so a finding in this state that was assessed under the earlier rule keeps its stored assessment until it is assessed again.

Policy version, decided by Ibrahim Hamdy on 2026-12-04, delegated (the tech lead decided as an expert): the version stays `risk-policy-3`. No release exists, `git tag` holds no release tag, and nothing is hosted, so the earlier behaviour was never part of a release and the only assessments stored under it are in development databases. A bump would rewrite the version on every stored assessment and the report projection for a change in one branch of one rule. The rule from here: once a release exists or an assessment is stored anywhere outside development, any change to what the policy outputs bumps the version (`risk-policy-4` next), and the release manifest records it. This is a decision for the case as it stands. It does not say the version string is a reliable change record yet.
