# Why no run can produce a validated finding yet (5 December 2026)

Z3's closure evidence asks for a live multi-specialist run that produces a finding `validated`. That cannot happen with
the repository as it stands, and the reason is not the model, the provider or the live run: it is the maturity state of
the capabilities.

## The chain

1. `validated` is only reachable at evidence level E3 (`modules/validation/policy.py`, module docstring and
   `decide`): "E3 every family predicate holds, the capability behind it is `supported` and no contradiction stands".
2. The predicate that fails for every current candidate is `capability_supported` (`policy.py::_supported`): it passes
   only when every capability behind the candidate has `support_state == "supported"`, and otherwise reports
   "`<id>` is not supported yet".
3. Every capability record in `capabilities/*.json` (10 files) carries `"support_state": "implemented"`. The ladder in
   `intelligence/tools/registry.py` is `planned`, `implemented`, `integrated`, `functionally_verified`, `supported`,
   `unsupported`, so `implemented` is two states below the one E3 needs.

So the pipeline's validation stage is correctly built and correctly refuses: a rule-backed candidate ends `needs_review`
with evidence level E2, and a model claim cannot promote it, because the policy lets a model only add a rationale, add a
contradiction, or reject a claim that only a model made. The tests that pin the promotion path itself pass
(`test_d5_specialists.py:88`, `test_r15_secret_pins.py:96-98` drive E3 and `validated` with a supported capability), but
no capability in the tree is in that state, so the path is never taken outside those tests.

## What that means for Z3

- The live half of Z3 cannot close as written: a live run today produces `needs_review` findings, exactly as the 5
  December run recorded (`docs/foundation/live-runs/2026-12-05-first-scan-with-source-shown-nemotron.md`).
- The blocker is a maturity claim, not a code gap: moving a capability from `implemented` to `functionally_verified` or
  `supported` says its predicates and fixtures have been verified against real inputs. That is a product decision about
  the check, and it belongs to Ibrahim, not to a task agent.
- What is missing after that is only the live run: the reviewer path, the evidence gate, the validation policy and the
  report all work and are tested offline (`test_d5_specialists.py` runs the whole pipeline through `process_job` with a
  scripted model and asserts the stages, the agent records, the validation decisions and the report).

## What would close it

1. Ibrahim decides whether any capability is ready to move to `functionally_verified`/`supported`, and its fixtures and
   evidence requirements are recorded for that state.
2. A live multi-specialist run with a real provider key produces a `validated` finding, recorded with its date, model,
   calls, tokens and the run's state.
3. The record goes in `known-gaps.md` as that card's closure evidence.

Until then this stays open, and the ceiling is pinned by a test so it cannot move silently:
`backend/tests/test_validation_ceiling.py` asserts that no capability is `supported` today and that the policy refuses
E3 for an `implemented` capability. When a capability is promoted, that test fails on purpose and whoever promotes it
has to update this record and the card.
