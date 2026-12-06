# Live run: the GitHub App intake route, end to end (2026-12-06)

- Run by the agent against the local harness, not in CI, and not in a server: the API app, a real Postgres, the local
  encrypted secret store and the App private key, then the real GitHub API.
- App: `tracex-repository-review-official` (id 6054458), installation 188919860 on `Ibrahim-Al-Jid`, read-only. The key
  was put into the test's own local secret store and referenced from settings; it was never a setting, never printed and
  never written into the repository.
- Test: `backend/tests/test_github_intake_live.py`, passed in 6.5 s. The facts it recorded are committed beside this
  file as `2026-12-06-github-intake-route.json`.

## What the route did

| Step | Route | Result |
| --- | --- | --- |
| 1 | `POST /v1/github/installations` with the real installation id | 201, connection `active`, permissions read |
| 2 | `POST /v1/projects` and `POST /v1/projects/{id}/assets` | 201, asset `Ibrahim-Al-Jid/tracex` |
| 3 | `POST /v1/projects/{id}/github-intakes`, `Idempotency-Key: gh-live-1`, ref `HEAD` | 201, commit `ed912202b052520152a9679cb5af843921e804ed` |
| 4 | the same request with the same key | the stored answer, `Idempotency-Replayed: true`, GitHub not asked again |
| 5 | a new key at that commit | 201, `reused: true`: the same bytes, stored once |

The imported snapshot is the repository at `ed912202`, which is `main` after the merge of PR #231: 660 files,
13,150,523 bytes, digest `1319647b4e6226ce4621dd2758a5d0a3f404055cbcf77b6096fe24837ad7f1c1`, and the
`artifact_versions` row records `{"repository": "Ibrahim-Al-Jid/tracex", "commit": "ed912202...", "ref": "HEAD",
"installation_id": "188919860"}`. The bytes were read back from the object store and hashed to the digest the row
carries, so the artifact really holds what the row says.

## What this proves, and what it does not

- It proves the API intake route works against real GitHub with a real installation, a real key and a real commit,
  including the idempotent replay and the byte reuse, on a containerised database with no server in front.
- It does not prove the route under a second account, a private repository, a revoked installation or a rate-limited
  GitHub. Those paths are covered offline in `backend/tests/test_github_intake.py` against a stub client: repository not
  granted, ref not found, revoked access, oversized archive, and the cross-account 404s.
- It does not prove anything about a scan of the imported artifact in this run; the offline suite covers the parity of
  a GitHub import and an upload of the same files (`test_a_scan_of_a_github_import_matches_a_scan_of_the_same_upload`).
