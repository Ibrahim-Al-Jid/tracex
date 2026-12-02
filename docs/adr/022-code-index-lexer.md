# ADR-022: Code index built on a small lexer, not a full parser

Status: **proposed** (needs review by the tech lead). It changes no dependency.

## Context
Blueprint 04 asks for a bounded code index in R1 (TOOL-006 lists Tree-sitter or the TypeScript compiler API as candidates): symbol spans, import edges, supported Express routes and middleware, unresolved edges kept separate, parser errors visible, and no execution of customer code.

## Decision
`backend/src/tracex/modules/code_intelligence/` uses a tokenizer written with the standard library (`lexer.py`) and reviewed extraction patterns (`indexer.py`). It understands comments, strings, template literals, regex literals and bracket matching, and finds declarations, imports, exports, router bindings and `router.get/post/use/...` calls.

Why not Tree-sitter or the TypeScript compiler now:
- Either one adds a dependency, so a new lock entry, a licence record (ADR-012) and a version manifest change, and the compiler API needs Node in the worker image.
- R1 needs routes, imports and spans, not types or whole-program flow.

## Consequences
- Edges are syntactic. They are not evidence of runtime reachability (Blueprint 04).
- Known limits, all recorded as unknown rather than guessed: computed route paths, `app.route(...)` chains, array handlers, aliased paths (`@/`), dynamic `require` and `import()`, handlers that are results of unresolved calls, files over `code_index_max_file_bytes`, TypeScript return types that contain `{`.
- Top-level declarations are indexed; nested local functions are not, except Express handlers written inline.
- A file the lexer cannot tokenize is `failed` with its error codes and has no symbols. The report lists it under limitations.
- If a later stage needs types or scope analysis, replace the lexer behind `index_snapshot` with Tree-sitter. `parser_version` is part of the index digest, so a parser change invalidates derived indexes as Blueprint 04 requires.
