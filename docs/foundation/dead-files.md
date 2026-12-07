<!-- docs-paths: historical — this is the report of what was deleted; the paths it names are the evidence. -->
# Dead and unnecessary files

This is the report that has to exist before anything is deleted. It lists every candidate found, the proof that it
is unused today, whether a planned stage needs it, and what would break if it went. The deletions follow as their own
pull requests, one per group, each quoting the evidence here.

## How the candidates were found

- A scan of every file in the working tree (581 files, ignoring `.git`, `node_modules`, `__pycache__` and tool caches).
  For each file, its name, and for Python and TypeScript its module stem, was searched across every text file in the
  repository. A candidate is a file whose name no other file mentions.
- The loaders that read files without naming them, so a file reached that way is not dead. At the time of this scan the
  registry read `engine/weaknesses/`, `capabilities/` and `engine/tools/` by directory and every `rules/*/manifest.json`;
  the engine move has since deleted the capability folder and the rule packs, and the registry reads `engine/` alone. The
  analyzer runner reads `profiles/<name>.json` by the profile a tool definition names; pytest and vitest collect test
  files by pattern; alembic reads `script.py.mako`.
- The plan, to tell "unused today" from "needed later": `TraceX_Blueprint/02-architecture.md` (the backend layout and
  its rule about creating modules), `TraceX_Blueprint/03-data-and-contracts.md`, `docs/roadmap.md`,
  `docs/foundation/phase-boundary.md` (what is reference spike and what Phase 1 replaces) and the ADRs.

The rule applied, as set for this cleanup: a file that is unused today **and** needed by no planned stage is removed; a
file that is unused today but planned is marked as a placeholder instead of being left looking like dead code; a file
that is used through a loader stays, and is written down here so the next scan does not reopen it.

## 1. Delete: a duplicate test helper that nothing imports

`backend/tests/tex_helpers.py` (67 lines)

  module imports it, and pytest collects only `test_*.py`, so it is never loaded.
- What it is: `make_world(engine, *, with_second_run, with_job, with_artifact_version)` with the same signature and the
  same body as `tests/helpers.py::make_world`, which is the one the suite imports. `helpers.py` also carries
  `KeyedClient` and `seed_report`, so it is the superset. Both came from the stage-zero commit `5b5254e`; this one was
  superseded and left behind.
- Planned stage: none. It is a duplicate, not a placeholder.
- What would break: nothing. No import, no collection, no configuration file names it.

## 2. Delete or mark: five empty packages the blueprint says not to create yet

`backend/src/tracex/api/routes/`, `backend/src/tracex/contracts/`, `backend/src/tracex/modules/evidence/`,
`backend/src/tracex/modules/reporting/`, `backend/src/tracex/intelligence/orchestration/`

> Decided and done (3 Dec 2026): the first four are deleted. `intelligence/orchestration/` stays until the
> Phase 1.4 branch that fills it lands.

- Each is a directory holding a single 0-byte `__init__.py` and nothing else.
- Proof they are unused: nothing imports them. Searching the repository for `tracex.contracts`, `modules.evidence`,
  `modules.reporting`, `intelligence.orchestration` and `api.routes` finds no reference outside the directories
  themselves, and there is no `from . import routes` style relative import that could reach `api/routes/`.
- What the plan says: `TraceX_Blueprint/02-architecture.md` lists all five in the backend layout, and the paragraph
  under that layout says: "This is a planned layout, not scaffolding. Create modules when first needed." So the plan
  names them and explicitly does not want them created before their first module exists.
- Recommendation: delete all five. The package is created in the same commit as its first module, and the layout
  document from the structure work keeps the names, so nothing is lost. The alternative, if the user prefers to keep
  the shape visible, is a one-line docstring in each `__init__.py` naming the stage that will fill it, so they read as
  placeholders rather than as leftovers.
- What would break: nothing today. Ruff, mypy, pytest, the Docker build and the CI jobs reference none of them.

## 3. Keep: files that look dead and are not

| File | Why it is not dead |
| --- | --- |
| `capabilities/*.json`, `engine/weaknesses/*.json`, `engine/tools/*.json` | At the time of this scan `load_registry` read each directory and loaded every file in it, so a capability or weakness that nothing names by filename was still loaded, validated and used. The capability folder and the rule packs have since been deleted; `engine/weaknesses/` and `engine/tools/` are still read the same way. |
| `analyzer-runtime/profiles/live-gated.json`, `static-offline.json` | The runner reads `profiles/<name>.json` from the profile a tool definition names, not by a literal path. |
| `analyzer-runtime/tests/tool-definitions/isolation-probe.json`, `isolation-probe-db.json` | Loaded by `analyzer-runtime/tests/test_isolation.py` from its `TEST_TOOLS` directory. |
| `frontend/src/api/client.test.ts`, `frontend/src/app/app.test.tsx` | vitest collects them by pattern; nothing imports a test file. |
| `backend/migrations/script.py.mako` | Alembic's template for `alembic revision`; referenced by configuration, not by code. |
| `start.ps1`, `stop.ps1` | Windows equivalents of `start.sh` and `stop.sh`; unused on this machine, not unused in the project. |

## 4. Not in the repository at all

`backend/src/tracex.egg-info/` appears in a working copy after an editable install. It is untracked and `.gitignore`
already covers `*.egg-info/`, so there is nothing to delete from the repository.

## 5. `agent.md`, moved to the contributing notes

- `agent.md` (772 bytes, repository root) was titled "Repository guidance for coding agents" and held real technical
  rules: the test command and the database it needs, how schema changes are made, the sandbox rule, that evidence
  stores locators and digests rather than snippets, that limits come from `configs/limits.json` only, and that
- Its name and framing did not fit the repository: those rules apply to any contributor, and a root file addressed to
  coding agents read as though the project were assembled by them. The user decided on 3 Dec 2026 to keep the rules and
  drop the framing, so the content is in [contributing-notes.md](contributing-notes.md) under neutral wording and
  `agent.md` is gone.

## What this report does not cover

- Dead code inside a file: unused functions, fields and configuration keys. The `config_digest` pass was one of those
  and is its own pull request; a full sweep of unused symbols is a separate job with its own evidence.
- Generated files that collide across branches (the OpenAPI document and the TypeScript types). That is a structural
  question for the structure work, not a deletion.
