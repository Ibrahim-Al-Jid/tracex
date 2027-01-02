# TraceX documentation

The map. Every document in this folder, one line each, so a reader can tell what exists without listing the tree.

## Start here

- [Blueprint](blueprint/README.md): the design baseline, seven chapters. What the product is meant to be. Each chapter
  says what it owns, and the design lives here: what is true of the code today lives in [gaps.md](gaps.md) and
  [requirements-traceability.md](requirements-traceability.md), never in a chapter.
- [architecture.md](architecture.md): how the system is built. The backend layout and what each module owns, then the
  agent layer that reads what the deterministic pipeline finds.
- [gaps.md](gaps.md): the honest ledger. What is open, one entry per gap, each with a stable `GAP-` id that a row in
  the traceability table or a comment in the code can cite. The dated narrative that used to sit in it is in
  [records/gaps/](records/gaps/), unchanged.
- [requirements-traceability.md](requirements-traceability.md): one row per requirement, naming the module or test that
  proves it.

## The living pages

- [operations.md](operations.md): running it. Probes and alerts, the Docker stack, the checks that need a key or a
  deployment, the connection and cost budgets, the image scan.
- [quality.md](quality.md): what is tested and what the tests do not prove. Test families and journeys, the security
  invariant map, the web regression checklist, the accessibility audit.
- [security.md](security.md): the authorization matrix, the tool and capability coverage, and the hybrid integration
  path that reads source and dependencies through a model.
- [tree-facts.md](tree-facts.md): the figures the other pages quote, generated from the tree: the contract's
  operations and what they answer with, the registry's totals, the advisory exports, the test tree.

## Decisions

- [adr/README.md](adr/README.md): the architecture decision records, numbered and append-only. The index lists them and
  says which numbers are vacant and why.

## Records

Dated, and meant to grow. Each file is named with the day it was written and says what ran and what did not.

- [records/live-runs/](records/live-runs/): one record per live run, with the reports it produced where a run produced
  one.
- [records/ci-failures/](records/ci-failures/): what a red CI run was, what was measured, and what was done about it.
- [records/reviews/](records/reviews/): what a green check, a run, or a claim about a branch proved when it was read,
  and what it did not.
- [records/gaps/](records/gaps/): the dated sections that were part of the gap ledger until 2 January 2027, moved out
  of it unchanged so that the ledger carries only what is open.
- [records/2026-12-12-team-roles-ended.md](records/2026-12-12-team-roles-ended.md): the owner's decision that ended team
  roles and the role matrix, and the five requirements and three stories the blueprint no longer declares.
- [records/2026-12-26-e4-semgrep-shard-measurement.md](records/2026-12-26-e4-semgrep-shard-measurement.md): the
  pre-registered Semgrep shard measurement, counted to 300.

## Testing pages

- [testing/skip-guards.md](testing/skip-guards.md): one dated green run's skips and what guards each one. It is a
  record of that run at that commit, not a description of the pipeline's current shape; the CI job table in
  `.github/workflows/ci.yml` is where the current shard count lives.
- [testing/validation-families.md](testing/validation-families.md): how the validation families are pinned.

The retired plan's numbering ("R1 phase 1.2", "step 1.7") is mapped once, beside the decision that retired it, in
[adr/README.md](adr/README.md). A page title that carries one is naming a batch of work, not a phase.

## Subsystem pages

The merges that made the seven living pages above did not cover these, and each one is still the only home for what it
holds: a subsystem's rules, a decision log, or a review of one part of the code. Folding them into the pages above is
open work, and the plan that describes it says to do it opportunistically, in the pull request that already touches the
file.

- [foundation/contributing-notes.md](foundation/contributing-notes.md): the rules for changing this repository. Read it
  before a first commit.
- [foundation/dependency-scan.md](foundation/dependency-scan.md): the OSV-Scanner path, the pinned advisory snapshot and
  the second tool.
- [foundation/model-gateway.md](foundation/model-gateway.md): the provider adapters, the secret store, verification,
  pricing and the budget.
- [foundation/exposure-rule-check.md](foundation/exposure-rule-check.md): exposure escalation from a declaration, what is
  checked and what cannot be (ADR-036).
- [foundation/github-intake.md](foundation/github-intake.md): the read-only GitHub App intake, and the one-click install
  flow that replaced typing an installation id.
- [foundation/idempotency.md](foundation/idempotency.md): the behaviour of `Idempotency-Key` on every side-effect
  mutation.
- [foundation/parallel-analysis.md](foundation/parallel-analysis.md): bounded parallel static analysis and what it
  measured.
- [foundation/review-activity.md](foundation/review-activity.md): persisted review activity, checkpoints and partial
  recovery.
- [records/validation-ceiling.md](records/validation-ceiling.md): what the validation ceiling was, and what lifted
  it.
- [foundation/real-model-journey.md](foundation/real-model-journey.md): how to run the real-model journey, and what it
  needs.
- [records/reviews/r16-review-passes.md](records/reviews/r16-review-passes.md): the review passes over the R1.6 work, one row per
  pass.
- [records/reviews/security-regression.md](records/reviews/security-regression.md): the security regression review.
- [foundation/licence-decisions.md](foundation/licence-decisions.md): dependency and licence decisions in the order they
  were made, with the date and the re-review trigger for each.
- [foundation/version-manifest.json](foundation/version-manifest.json): every dependency's version and licence, generated
  and checked by `scripts/version_manifest.py`.
- [foundation/frontend.md](foundation/frontend.md): the frontend's rules: layout, components, tokens and the colour
  system.
- [foundation/measuring-jobs.md](foundation/measuring-jobs.md): how a job is measured, and the numbers it leaves.
- [foundation/rule-licences.md](foundation/rule-licences.md): where each rule set comes from and what its licence
  allows.

## How this stays true

`scripts/check_docs_paths.py` reads every Markdown file in the repository and fails the `docs-paths` CI job when one
names a repository path that does not exist. Moving a path means updating every reference to it in the same change, and
adding a document here in the same change too.

## Who owns which fact

One owner per fact class, and everyone else links to it. This is the table to read before adding a sentence that states
something a script could count, a phase could settle or a record already holds.

| Fact | Only owner | Everyone else |
|---|---|---|
| the requirement register | [blueprint/01-product.md](blueprint/01-product.md) | link |
| whether a requirement is proved | [requirements-traceability.md](requirements-traceability.md) | link |
| phase names and numbers | [adr/053-the-four-phase-model.md](adr/053-the-four-phase-model.md) | link |
| the state of a phase item | [blueprint/07-delivery.md](blueprint/07-delivery.md), item rows | link; never summarise a phase in a word |
| the module map, as designed | [blueprint/02-architecture.md](blueprint/02-architecture.md) | link |
| the module map, as built | [architecture.md](architecture.md) | link |
| capability and coverage counts | the generated summary in [security.md](security.md) and [tree-facts.md](tree-facts.md) | link; never type a number |
| contract operation counts | [tree-facts.md](tree-facts.md) | link |
| test counts | [tree-facts.md](tree-facts.md) | link |
| support states over time | [records/validation-ceiling.md](records/validation-ceiling.md) for the history, [security.md](security.md) for now | link |
| what is open, and why | [gaps.md](gaps.md), one `GAP-` id per entry | cite the id |
| what a run did | [records/live-runs/](records/live-runs/) | cite the record |
| what a CI run proved | [records/ci-failures/](records/ci-failures/) and [records/reviews/](records/reviews/) | cite the record |
| key-gated checks | the table in [operations.md](operations.md) | link |
| the SEC invariants, as designed | [blueprint/06-platform-security.md](blueprint/06-platform-security.md) | link |
| the SEC invariants, as tested | the map in [quality.md](quality.md) | link |
| a decision, and why | [adr/](adr/README.md) | link once, where it matters |
| repository conventions | [foundation/contributing-notes.md](foundation/contributing-notes.md) | link |

[scripts/check_doc_facts.py](../scripts/check_doc_facts.py) enforces the two rules that can be checked mechanically: a
page outside [tree-facts.md](tree-facts.md) does not type a count that page carries, and a page other than
[07-delivery](blueprint/07-delivery.md) does not state a phase's state.
