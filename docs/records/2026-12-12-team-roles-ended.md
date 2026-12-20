# Decision: team roles and the role matrix ended (12 December 2026)

- Date of the decision: 12 December 2026.
- Recorded: 20 December 2026, on the instruction of Ibrahim's coordinator.
- Decision: the owner ended team roles and the role matrix. An account is the only principal, so there is no team, no
  sharing and no second role, and every authorization check asks whether the object belongs to the caller rather than
  whether a role permits the action.
- Authority for this record: the coordinator's instruction, relayed to this lane on 20 December 2026. The owner's own
  words are not in this repository and this record does not invent them.

## What the tree records, and what it does not

The closest the tree comes to recording it is [Blueprint 06-platform-security](../blueprint/06-platform-security.md),
whose first section is headed "Two people, not a role matrix": the actor owns their projects, the operator runs the
stack and has no route that returns a project's source, and "there is no membership, no invitation and no second person
on a project. That is a product decision". It states the model and calls it a product decision; it carries no date and
names no authority, and no page under `docs/blueprint/` states who ended what and when.

What the tree does record is the removal, and it is dated:

- The requirement row for team roles, REQ-020, left [requirements-traceability](../requirements-traceability.md) in
  commit `649bd47b` on 12 December 2026. The register in [Blueprint 01-product](../blueprint/01-product.md) no longer
  declares it at `e7806e3`, and neither does the traceability table.
- The blueprint's "not what we build" list carried the line "Team roles, invitations and a role matrix (REQ-020,
  TRX-17)" with the design statement "one actor owns their own projects; the operator sits above the platform, not
  inside a customer's project", and the story table carried TRX-17 "Share a project with teammates" marked `withdrawn`.
  Both lines were removed in commit `73cf722b` on 19 December 2026, when the design became four phases.
- The code follows the decision: `backend/src/tracex/security/authorization.py` has no role, no membership and no
  sharing rule, and no module or test in the tree implements team roles, invitations or a matrix.

So the decision itself is recorded here, on the coordinator's instruction. The tree corroborates the state and dates the
removal, and it calls the model a product decision without saying whose or when; it does not state the decision.
[security.md](../security.md) cites this page for its roles sentence.

## The five requirements and three stories tracked outside the blueprint

These were declared by the blueprint before `73cf722b` (19 December 2026) and are declared by neither the register nor
the traceability table at `e7806e3`. `scripts/check_traceability.py` refuses a row for a requirement the blueprint does
not declare, so they are tracked here rather than in that table, and each row carries only what the tree or this record
supports.

| Id | What the blueprint said | Where it was declared | Status today |
|---|---|---|---|
| REQ-015 | Notifications on review completion: "a review is read where it is made; there is no delivery path, no preference and no publish hook" | the delivery chapter's "not what we build" list until `73cf722b`; its traceability row left on 12 December 2026 in `649bd47b` | not declared by the register or the table, and no module or test delivers a review-completion notification (a search of `backend/src` and `frontend/src` finds only the UI toast). Whether it ended by this decision or with the five-phase design is not recorded. |
| REQ-018 | A separately authorized, bounded live review (phase 5) | the product register row until `73cf722b`; story TRX-21 | not declared, and no module or test implements a live review. Not recorded as part of this decision. |
| REQ-019 | A scheduled review (phase 5) | the product register row until `73cf722b`; story TRX-22 | not declared, and no module or test implements a scheduled review. Not recorded as part of this decision. |
| REQ-020 | Project team roles, invitations and assignment, with membership revocation enforced on reads, jobs and exports (phase 6) | the product register row until it left on 12 December 2026; the "not what we build" line and story TRX-17 until `73cf722b` | ended by the decision above: no module or test implements a team, an invitation or a role. |
| REQ-032 | A break-glass access the project owner can see (phase 5) | the product register row until `73cf722b`; story TRX-23 named it | not declared, and no module or test implements a break-glass record. Not recorded as part of this decision. |
| TRX-17 | Share a project with teammates | the story table, marked `withdrawn`, until `73cf722b` | ended by the decision above. |
| TRX-21 | Authorize a bounded live review (REQ-018) | the story table until `73cf722b` | not declared, and the requirement it served is not declared either. |
| TRX-22 | Schedule a review (REQ-019) | the story table until `73cf722b` | not declared, and the requirement it served is not declared either. |

Six of the eight rows say what the blueprint said and that nothing in the tree implements it, and two say this decision
ended them. Four of the six add that whether the owner's decision reaches them is not recorded, rather than guessing:
if it did, the record needs that decision before those rows can say so.
