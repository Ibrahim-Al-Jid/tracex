# ADR-038: A per-project cache of deterministic tool results

Status: **proposed** (2026-12-04), Phase 1.6. Default off.

## Context
A scan runs every deterministic tool (Semgrep, OSV-Scanner and the rest) from scratch, even when the archive, the rules
and the advisory snapshot are the same as the last scan of the same project. The blueprint says the initial cache is
deterministic-only (02-architecture, 04-intelligence). The `cache_entries` table already exists, is scoped to a project,
and is removed by the project purge, so no migration is needed.

## Decision
**What is cached.** The normalised result of one deterministic tool run, and only when its status is `ok`. Model results
are never cached. The per-scan code-sharing and model opt-in is therefore not part of the key and cannot leak between
opt-in states: a model stage always runs live, and it runs only when that scan opted in.

**Key.** A SHA-256 over these inputs, stored as readable JSON in `cache_entries.versions` next to the digest:
- result format, project id, and the artifact digest;
- tool id and the digest of its definition (which pins the tool version);
- rule pack name and digest;
- a content digest of the read-only trees the tool binds (the advisory snapshot, including `all.zip`);
- a digest of the runner and tool adapter code;
- the analyzer limits that change what a tool sees;
- the sorted target set.
If any input cannot be established, nothing is read or written. A changed rule digest and a changed advisory digest each
miss, and so does every other input (tests/test_tool_cache.py).

**Where the bytes live.** `projects/{project_id}/runs/tool-cache/{digest}.json`, with the object's SHA-256 recorded in the
entry. A lookup that finds an altered object is a miss. The object holds what the result already holds (findings, paths,
line numbers, tool payload). No source content is stored beyond that.

**Lifetime.** Entries expire after 7 days. The maintenance pass deletes expired entries and their bytes. The project
purge deletes every entry and object of the project inside the 48 hour retention. A write for a project that has been
purged removes its own object.

**Reporting.** A hit writes a `cache_hit:<tool>` usage row with zero cost. A miss writes the normal row and a
`cache_miss:<tool>` row. The stats report has a `cache` section with hits, misses and hit rate per tool.

**Setting.** `TRACEX_TOOL_CACHE_ENABLED`, default `false`.

## Limits
- The tool binary is identified by the version pinned in its definition, not hashed.
- A repeat scan of the very same artifact version is not possible today (source snapshot unique key), so a hit needs a
  new artifact version with identical bytes, which is the normal re-upload case.
- Cache entries are not part of backups and are not covered by backup retention.

## Consequences
A repeat scan of unchanged code skips the slowest stage. A stale hit would need an input that changes results but is not
in the key; the list above is the review checklist when a tool gains a new input.

## Update (9 December 2026)

The cache this ADR describes is built and wired, and the status line above is left as it was because accepting a record
is a decision rather than a state of the code. What the tree holds: `modules/reviews/tool_cache.py` (the key, the
lookup, the write and the expiry), the pipeline's `tool_cache` switch, `TRACEX_TOOL_CACHE_ENABLED` in
`core/settings.py` (default `false`), the maintenance pass deleting expired entries, the purge removing a project's
entries and objects, and `tests/test_tool_cache.py`. The one thing this note cannot settle is whether the ADR is
accepted, which is the product owner's call.
