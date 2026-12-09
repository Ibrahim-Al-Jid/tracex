# Deletion register (BE-04.03), 9 December 2026

One register for both lanes. This file holds the rows for the lane that covers `modules/reviews/`,
`modules/code_intelligence/`, `worker/` and `docs/`. The rows for `api/`, `core/`, `infrastructure/`, `intelligence/`,
`modules/github_intake/` and `modules/model_connections/` belong to the other lane and are not here: **not entered by
this lane**. A candidate that spans both lanes goes to the integration owners, not into either lane's rows.

**Nothing has been deleted.** Every row below is a proposal, and a row is deleted only after the integration owners'
approval is recorded in its last column. All four are "not yet requested".

## How the rows were found

A read-only AST pass listed every top-level function, class and constant in the three code folders (310 symbols) and
counted word matches for each in `backend/src`, `backend/tests`, `scripts`, `engine` and the rest of the tree. A
candidate is a symbol whose only occurrence under `backend/src`, `scripts` and `engine` is its own definition. Four
symbols met that. A word match is not proof of use or of disuse: a symbol reached by a string, an entry point or a
loader would show no match, and the folders hold none of those among the four. `ruff check` on the three folders: all
checks passed. `mypy` on the three folders: success, 31 source files. No other analysis was run: Vulture was not used,
dependency and licence review was NOT RUN, and duplicate-helper review was NOT RUN.

## Rows

| # | Reference | Classification | What the search found | Proposed | Regression test that covers the behaviour (run on 8093161) | Approval |
|---|---|---|---|---|---|---|
| 1 | `backend/src/tracex/modules/reviews/pipeline.py:479` `_known_observations` | production-dead | no caller in `backend/src`, none in `backend/tests`; the only other mention is `docs/gaps.md` line 135, which says it is "kept for D5 test parity". No test mentions it, so that reason does not hold today | remove, and correct the `docs/gaps.md` line in the same change | `backend/tests/test_pipeline_e2e.py`, with `test_status_contract.py`, `test_code_index.py` and `test_code_index_duplicate_edges.py`: 48 passed, 0 failed, 0 skipped. No test names the filtering it did, which `checkpoints.publishable_observations` now does | not yet requested |
| 2 | `backend/src/tracex/modules/reviews/status.py:21` `TERMINAL_PUBLIC` | production-dead | defined once, referenced nowhere in the tree | remove | `backend/tests/test_status_contract.py::test_public_state_vocabulary_hides_internal_states` (same 48 passed run) | not yet requested |
| 3 | `backend/src/tracex/modules/code_intelligence/routes.py:12` `ROUTER_FACTORIES` | production-dead | defined once, referenced nowhere; `_routes` identifies routers from earlier passes, not from this set | remove | `backend/tests/test_code_index.py` (router mount assertion at line 89; same 48 passed run) | not yet requested |
| 4 | `backend/src/tracex/modules/reviews/status.py:20` `PUBLIC_RUN_STATES` | test-only | referenced only by `backend/tests/test_status_contract.py:68` | keep: the test that checks the public state vocabulary uses it | same test as row 2 | not applicable, kept |

Row 1 is the only one that needs a decision beyond approval: its test cover is indirect. The brief asks for the
regression test that proves the replacement, and the replacement (`publishable_observations`) has no test of its own
under that name in `backend/tests`. Whether to add one is a new test file and is not done here.

## Kept on purpose, so they are not re-found

The plan lists these as keep: `worker/main.py`, `purge.py`, `maintenance.py`, `stats.py` and `alerts.py` are
entry points run with `python -m`; `static_run.py`, `tool_cache.py` and `recovery.py` are pipeline and test code. Package
`__init__.py` files, migrations, profile and prompt files and `script.py.mako` are never removed for lacking a literal
import.
