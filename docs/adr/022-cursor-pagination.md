# ADR-022: Cursor pagination on every list endpoint

Status: accepted (Phase 1.1, task A1). Closes the "pagination is limit/offset" gap recorded in known-gaps.md. Follows Blueprint 03, REST interface baseline: "cursor pagination with bounded page sizes".

## Decision
- Every list endpoint takes `limit` and `cursor` and returns `{items, next_cursor}`. `next_cursor` is null on the last page. Lists: projects, assets, artifacts, scans, findings, evidence, model connections.
- Paging is keyset: `WHERE (sort keys) > (cursor keys) ORDER BY sort keys LIMIT n + 1`. The extra row only proves another page exists. Orders: `(created_at, id)`, and `(weakness_id, finding_id, occurrence_id)` for findings. Rows added during a walk are neither repeated nor skipped, and rows with equal timestamps are ordered by id.
- A cursor is opaque: base64url of a 16-byte HMAC tag and a JSON key list. The tag covers a scope string (list name plus project, run or account), keyed with the session secret. A tampered cursor, a cursor from another list, project, run or account, or one with the wrong shape is `400 invalid_cursor` (standard error shape). It carries no data the caller could not already read.
- `limit` defaults to `page_size_default` (50) and is clamped to `page_size_max` (200), both from `configs/limits.json`. `limit` below 1 or not an integer is 422. The old `offset` parameter no longer exists and is ignored.
- The JSON export is a file of the whole saved report, not a list, and stays unpaged.

## Consequences
- Breaking change to response shape (`limit`/`offset` fields removed, `next_cursor` added). Nothing is released, so there is no compatibility shim. The web client type follows; owner 2 builds on the regenerated types.
- The evidence list is new and only exposes locators and digests, like the single-evidence route.
- Cursors die if the session secret changes (clients restart the walk). That is acceptable for a page token.
