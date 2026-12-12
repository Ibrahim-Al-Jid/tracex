# TraceX Blueprint

Evidence-first security review of source code, for one person and their own project.

This folder is the design. It says what TraceX is meant to be, in the present tense of a specification: a chapter
describes the system as designed, not the history of how it was built. The work was done against these chapters -
phase 1 said what phase 1 would build, phase 2 said what phase 2 would build - and the code is measured against them.
Where the build delivered something other than what a chapter specifies, the chapter says so at that point, names the
delivered behaviour, and records whether it was a decision or a gap. It never rewrites the design to describe whatever
happens to exist.

What is true of the repository today lives in the record pages, not here: [status](../status.md) for where each phase
stands, [gaps](../gaps.md) for what is known not to work, [traceability](../requirements-traceability.md) for one row
per requirement naming the module or test that proves it, [security](../security.md) for the generated authorization
and coverage matrices, and [quality](../quality.md) for what the tests prove. A chapter links down to those pages
wherever the answer matters.

## The five phases

| Phase | Design | State |
|---|---|---|
| 1 | The review product: one person's project, a pinned source, a review that runs, and a report that cites its evidence | delivered |
| 2 | The engine: the detection catalogue, the tools, the evidence adjudication, the coverage, the model layer and its specialists | delivered |
| 3 | Evidence beyond the source tree - API assets, contracts, imported observations, policies and verified links - and the engine's own proof work, plus the SARIF export | not built, except where an item says otherwise |
| 4 | The finding lifecycle and action: comparison between reviews, Ask TraceX, patch preview, an approved GitHub draft PR and the comparable recheck | not built, except where an item says otherwise |
| 5 | Live targets, deferred until a customer asks and signs a target grant; schedules; the operator's break-glass; and the deployment that makes it real | not built, except where an item says otherwise |

Each chapter states, for every item it carries, which phase owns it and whether it exists. That is the one place a
reader should have to look to answer "is this built".

## Reading order

| Chapter | Owns |
|---|---|
| [01-product](01-product.md) | what TraceX is, who uses it, the requirement register, and the claims it refuses to make |
| [02-architecture](02-architecture.md) | how a review runs, the layers, the seam, the frontend, the runtime |
| [03-data-and-contracts](03-data-and-contracts.md) | what is stored and what the API promises |
| [04-detection](04-detection.md) | how an observation is produced: the catalogue, the tools, the sandbox, the agents, the model layer |
| [05-evidence-and-risk](05-evidence-and-risk.md) | how an observation becomes a published finding and a report |
| [06-platform-security](06-platform-security.md) | authorization, the operator boundary, retention, isolation, audit |
| [07-delivery](07-delivery.md) | the five phases, their work items, what done means, the open gaps, and the withdrawn requirements |

Read in order for the system; read 07 first if the question is "what is left".

## Rules this folder keeps

- **Design, not status.** A chapter states what the system is and what it will do. It does not say "as implemented",
  "in practice the tree has", or "retrospectively"; those sentences belong to the record pages and the dated records.
- **The design is the reference.** A phase 1 or 2 item is written as the design, and the code is cited as the evidence
  that the design was delivered. Where the build did something else, the chapter reads "the design specifies A; the
  build delivered B" and classifies B as a decision (recorded, with its ADR) or a gap (recorded in the ledger).
- **No counts that a script can produce.** How many checks exist, how many are supported and which languages are
  analysed are read from the registry and published in [security](../security.md). A chapter names the registry and
  links the page; it never restates the number, because a number in prose goes stale the moment a check is added.
- **Invariants, not mechanisms.** A chapter states the rule and links the file or check that enforces it. It does not
  describe how the code happens to do it, because that description is what goes stale first.
- **Decisions live in ADRs.** A choice that is not obvious links to its record in [docs/adr](../adr/README.md) at the
  point it matters, once. The ADR explains why; the chapter states what.
- **The blueprint is edited by one person.** Changes to it come from the product owner. A restructure that follows the
  code is allowed; a change to what the product does is his.
