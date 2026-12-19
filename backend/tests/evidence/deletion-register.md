# Deletion register

One row per removal from the lanes BE-04.03 covers, and one row per item the plan named that the tree does not
carry. The register is a checked artifact, not prose: `backend/tests/test_deletion_register.py` parses this table and
fails the build when a row stops being true.

Two directions are stale, and both fail:

* a row marked removed (a commit) whose symbol is still in the tree;
* a row still `pending` whose symbol is already gone, because the removal landed without recording its commit.

A plan-drift row is the same rule from the other side: it records something the plan named that the tree does not
have, so the check fails the day it comes back.

Classification vocabulary:

* `production-dead`: shipped code, reachable by import, that nothing reads.
* `unreachable`: shipped code behind a branch or flag that cannot be taken.
* `superseded`: replaced by another implementation that is in use.
* `plan-drift`: an item the plan names that this tree does not carry. Not a deletion; the check proves it stays absent.

Row-level probe limit: a row-level rejection is probed on `artifact_versions` (populated by `make_world`) and on
`model_connection_verification_history` through the existing `test_verification_history_is_append_only`. The other
tables are covered at trigger level only, because a BEFORE UPDATE trigger does not fire on an empty table.

Removing commit: `pending` while the symbol is still in the tree; `git:removal` once it is gone, which the check
resolves with `git log -S<symbol>` and fails if history holds no commit that removes it; or a full SHA.

Probe: `definition` (the symbol must not be defined at module level anywhere under `backend/src`), `file` (the path,
or the module a plan-drift row names in place of one, must not exist), `text` (the literal in the symbol cell must not
occur in the named file).

A plan-drift row names the module the plan called for instead of a path. The file was never written, and a document
that points at a path while saying it is absent is itself a claim about a path the tree does not have. The register's
own test resolves the module name to the two places it would live and asserts neither is there, so the absence is
asserted by this artifact's test rather than by an exemption in another check.

Both deletion rows were approved on Ibrahim's side on 9 December 2026 and removed on the same day. Each
row's removing commit is resolved from the history rather than typed into the table, and a clone that does not carry
that history fails the check instead of passing it. The three plan-drift rows record items the plan named that this
tree does not carry, and they stay absent by their own test.

| # | File and line | Symbol | Classification | Probe | Reference evidence | Regression test | Approving side | Removing commit |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `backend/src/tracex/infrastructure/database/schema.py:675` | `IMMUTABLE_TABLES` | production-dead | definition | A second copy of the truth that drifted: it stopped being updated when migration 0002 shipped frozen, and it accumulated names as later migrations landed. A tuple of 15 table names. The definition is gone from `schema.py`, and the only remaining mentions of the name are the guarded `hasattr` reference in `tests/test_be04_deletion_conditions.py` and this register. Migration 0002 owns the trigger list, and it lists 12 of those tables; the other three the tuple names (`finding_overrides`, `model_connection_verification_history`, `run_checkpoints`) are protected by migrations 0007, 0013 and 0015 under the same trigger name, so the tuple drifted past a frozen migration rather than naming an unprotected table. Nothing derives triggers from this tuple, and `test_immutable_tables_reject_update_and_delete` passes with the tuple deleted. | `tests/test_be04_deletion_conditions.py::test_append_only_enforcement_holds_without_the_tuple` | Ibrahim's side, 9 Dec 2026 | git:removal |
| 2 | `backend/src/tracex/agents/context.py:46-48` | `OMIT_CODE_SHARING_DISABLED`, `OMIT_UNSUPPORTED_LANGUAGE`, `OMIT_GENERATED` | production-dead | definition | Three aliases of strings `backend/src/tracex/agents/models/scope.py` owns (`CODE_SHARING_DISABLED:104`, `UNSUPPORTED_LANGUAGE:106`, `GENERATED_OR_VENDORED:107`). No module, test or script reads any of the three names, and the only document that names them is this register; the reasons the builder actually emits come from the plan's own exclusion reasons, which are the scope module's codes. The strings stay in `scope`. | `tests/test_be04_deletion_conditions.py::test_builder_reasons_come_from_scope` | Ibrahim's side, 9 Dec 2026 | git:removal |
| 3 | the module `tracex.core.clock`, for which `backend/src/tracex` never received a file | n/a | plan-drift | file | Plan v2.0 names the module. No Python file in the tree names it. The only mentions are a dated BE-01 review record and the `docs/gaps.md` paragraph describing the removal as landed, which is true of this tree. | `tests/test_deletion_register.py` | not requested | n/a (plan drift) |
| 4 | the module `tracex.infrastructure.observability.tracing`, for which `backend/src/tracex` never received a file | n/a | plan-drift | file | Plan v2.0 names the module. No Python file in the tree names it; same two records as row 3. | `tests/test_deletion_register.py` | not requested | n/a (plan drift) |
| 5 | `backend/src/tracex/modules/code_intelligence/indexer.py` (whole file) | `and False` | plan-drift | text | Plan v2.0 names an indexer loop disabled with `and False`. The file holds no occurrence of that literal, and `docs/gaps.md:76` describes the removal as landed and matches the tree. | `tests/test_deletion_register.py` | not requested | n/a (plan drift) |

Approvals in that column are decisions taken on Ibrahim's side under his standing instruction, and the stage
report is the record of them. A plan-drift row removes nothing, so it carries `not requested`.
| 6 | `backend/src/tracex/engine/stages/static.py` | `_known_observations` | production-dead | definition | Reviews, code_intelligence and worker lane. Defined once, no caller in `backend/src`, `backend/tests`, `scripts` or `engine`. `docs/gaps.md` had said it was kept for D5 test parity; no test references it, so that reason does not hold, and the line is corrected in the same pass. Found by an AST symbol pass over 310 symbols and confirmed by Vulture 2.14 at 60% confidence. | `tests/test_pipeline_e2e.py` | not requested | git:removal |
| 7 | `backend/src/tracex/engine/stages/validation.py` | `analyse` | production-dead | definition | Reviews, code_intelligence and worker lane. Defined once. `pipeline.py` calls `run_specialists` and `validate` itself, with a stage row between them, so this wrapper ("for callers that do not need a stage row between them") has no caller in `backend/src`, `backend/tests`, `scripts` or `engine`. Found by Vulture 2.14 at 60% confidence and confirmed by a search for `analyse(`. | `tests/test_pipeline_e2e.py` | not requested | git:removal |
| 8 | `backend/src/tracex/modules/reviews/status.py:21` | `TERMINAL_PUBLIC` | production-dead | definition | Reviews, code_intelligence and worker lane. Defined once; no module, test, script or document reads it. Its neighbour `PUBLIC_RUN_STATES` is read by a test and is kept, so it has no row. | `tests/test_status_contract.py::test_public_state_vocabulary_hides_internal_states` | not requested | git:removal |
| 9 | `backend/src/tracex/modules/code_intelligence/routes.py:12` | `ROUTER_FACTORIES` | production-dead | definition | Reviews, code_intelligence and worker lane. Defined once; no reader. `_routes` finds routers from the earlier index passes, not from this set. | `tests/test_code_index.py` | not requested | git:removal |
| 10 | `backend/src/tracex/modules/findings/lifecycle.py:27` | `FINISHED` | production-dead | definition | Findings lane. Defined once; `load_history` builds its own state filters, and no module, test, script or document reads the tuple. | `tests/test_risk_and_lifecycle.py` | Ibrahim's side, 19 Dec 2026 | git:removal |
| 11 | `backend/src/tracex/api/errors.py:15` | `INTERNAL_ERROR_CODE` | production-dead | definition | API edge. Defined once; the status mapping uses `STATUS_BY_CODE` and `INTERNAL_ERROR_STATUS`, and the code string is written inline where it is needed. | `tests/test_api_core.py` | Ibrahim's side, 19 Dec 2026 | git:removal |
| 12 | `backend/src/tracex/deterministic/families.py:31` | `FAMILY_NAMES` | production-dead | definition | Engine. Defined once; `FAMILY_DESCRIPTIONS` is what the generator and the check read, and the tuple of its keys is read by nothing. | `tests/test_fixture_suite.py` | Ibrahim's side, 19 Dec 2026 | git:removal |
