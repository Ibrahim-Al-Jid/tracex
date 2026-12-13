# ADR-038: A per-project cache of deterministic tool results

Status: **accepted** (2026-12-09), Phase 1.6. Default on since the phase 2 update at the end of this record.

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

**Setting.** `TRACEX_TOOL_CACHE_ENABLED`, default `true` (it was `false` until the phase 2 change, see Update below).

## Limits
- The tool binary is identified by the version pinned in its definition, not hashed.
- A repeat scan of the very same artifact version is not possible today (source snapshot unique key), so a hit needs a
  new artifact version with identical bytes, which is the normal re-upload case.
- Cache entries are not part of backups and are not covered by backup retention.

## Consequences
A repeat scan of unchanged code skips the slowest stage. A stale hit would need an input that changes results but is not
in the key; the list above is the review checklist when a tool gains a new input.

## Update (9 December 2026)

Accepted on 9 December 2026, which is the date in the status line. The record is no longer a proposal: the cache it
describes is built, wired and shipped dark. `backend/src/tracex/deterministic/dispatch/cache.py` holds the key, the lookup, the write and the
expiry; the pipeline takes a `tool_cache` switch; `TRACEX_TOOL_CACHE_ENABLED` in `core/settings.py` turns it on and
defaults to `false`; the maintenance pass deletes expired entries and the project purge removes a project's entries and
objects; `tests/test_tool_cache.py` covers the key, a hit, a miss on a changed input and an altered object.

The limit the ADR already carries stays, and it is the reason this is not a bigger claim: off by default means no
production scan has exercised it yet. The first scans that turn it on are the proof, and the hit rate the stats report
records is where that will show.

## Update (phase 2 of the hybrid plan)

The default of `TRACEX_TOOL_CACHE_ENABLED` is now `true` in `core/settings.py`. Setting it to `false` restores the cold
baseline, and the pipeline's own `Attempt.tool_cache` field still defaults to `false`, so a caller that builds an
`Attempt` without the setting (the tests do) is unchanged. The worker passes the setting through (`worker/main.py:145`),
so this changes what a deployed worker does, not what the library does by itself.

What has and has not been shown: `tests/test_tool_cache_setting.py` pins the default and the override. The claim that a
run with the cache on yields the same findings as a cold run is covered by `test_a_second_review_of_the_same_archive_reuses_the_result_and_reports_the_same`
in `tests/test_tool_cache.py`, which needs a database and the real tool binaries. It was not run by the author of this
change. The first scans with the cache on, and the hit rate the stats report records, are still the live proof.

## Update (the binary the key does not hash)

The Limits section says the tool binary is identified by the version pinned in its definition, not hashed. That is still
true of the bytes on disk, and it used to be the whole story: the same version string was written in the record and in
every installer, so nothing connected the record to the binary a run actually executed.

Two things changed since. Each record now carries its binary's `sha256` and `url` (`catalog/tools/<id>.json`), and
`backend/Dockerfile.worker` verifies that digest at build time from the generated `catalog/tools/tool-pins.env`, so the
image the product runs holds exactly the bytes the record names. And the key hashes the whole tool record
(`cache.inputs`, the `tool_definition` input), not its version field, so a record whose binary digest changes at an
unchanged version is a miss: `tests/test_tool_cache.py::test_every_other_input_that_changes_a_result_misses[binary_digest]`.

What stays outside the key, written down so it is not assumed: an analyzer image built by something other than
`backend/Dockerfile.worker`. ADR-040 lets `TRACEX_ANALYZER_IMAGE` name any image holding the tools at
`TRACEX_ANALYZER_IMAGE_TOOL_ROOT`, and nothing in the key or at run time hashes what sits there. A run served from such
an image, whose binary differs at the same version, would be a hit from a tool this run never executed. The mitigation is
the image rather than the cache: build the analyzer image from the Dockerfile in this repository, which refuses a
download whose digest is not the record's.
