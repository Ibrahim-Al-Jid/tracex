# GitHub intake: live check (Phase 1.5 Stage B)

The intake code is tested offline against a stub and a mock transport. This page describes the one check that talks to
the real GitHub API, and what has and has not been run.

## Run it

You need the GitHub App's private key. It stays in the vault: do not put it in the repository, in a shell history or in
CI. Save it to a file only you can read, for example `chmod 600 /path/to/app.pem`.

The App id and installation id are not secrets. Values for the current App: id `6054458`, installation `188919860`
(Contents and Metadata, read-only; the live installation also reports `actions: read`, see below).

```sh
cd backend
python -m venv .venv && . .venv/bin/activate      # skip if you already have one
pip install --require-hashes -r requirements.lock   # then, separately:
pip install --no-deps -e '.[dev]'
export TRACEX_LIVE_GITHUB_APP_ID=6054458
export TRACEX_LIVE_GITHUB_INSTALLATION_ID=188919860
export TRACEX_LIVE_GITHUB_KEY_FILE=/path/to/app.pem
# optional: export TRACEX_LIVE_GITHUB_REPO=owner/name   # default: first repository the installation grants
pytest tests/test_github_live.py -v -rs
```

`-rs` prints why a test was skipped. A run that shows `3 passed` is the real check; `3 skipped` means a variable is missing.

Without the three variables every test in the file is skipped, so CI is unaffected.

The tests only read. They check that the installation grants contents and metadata and every permission it has is read, and is not suspended,
that a pinned snapshot of the default branch resolves to a 40-character commit and normalises to identical bytes twice,
and that an unknown ref is reported as `RefNotFound` rather than as a server error.

## What was checked without the key

On 2026-12-04, against the public repository with no credentials:

- The zipball endpoint answers 401 without a token, then serves the archive from `codeload.github.com` once redirects
  are followed. The archive of commit `4748ac3` is 13 MB, 873 entries, wrapped in one `owner-repo-<sha>/` directory.
- `unwrap_and_normalise` accepts that real archive (729 files after the wrapper and directories are removed) and gives
  the same bytes on a second run.
- An unknown ref is answered 422 by the commits endpoint.

This does not exercise the App JWT, the installation token or the private-repository path. Those need the key.

## Not yet verified

- The App JWT and installation token exchange against GitHub.
- A private repository fetch and a revoked installation, end to end.

## Run with the App key on 2026-12-05 (real GitHub, Ibrahim Hamdy's own account)

Run by the agent, from `main` at `637b6d7`, with the App key read from the vault into a private file (not printed, not
committed). Not run in CI.

- `tests/test_github_live.py`: 3 passed after one test change. The first attempt failed on the installation test: the
  live installation reports `{actions: read, contents: read, metadata: read}`, and the test pinned the names to contents
  and metadata. The product only requires every level to be `read` and at least one to be reported (`only_reads`), so the product was
  right and the
  test was too strict. It now asserts contents and metadata are present and every level is read. Whether to remove
  `actions: read` from the App is the owner's decision; it is read-only and does not weaken the read-only rule.
- Through the real API and database with the real client (not the stub): `POST /v1/github/installations` for
  `188919860` answered 201 `active`; the repository list returned one repository, `Ibrahim-Al-Jid/tracex`
  (public, default branch `main`); `POST /v1/projects/{id}/github-intakes` for that repository answered 201 with
  commit `637b6d761d80406121815116c6f8f25cc7343931`, which is also what `GET /repos/Ibrahim-Al-Jid/tracex/commits/HEAD`
  returned from GitHub at the same time. A scan on the stored snapshot was accepted (202); its worker run was not
  executed in this check.
- `octocat/Hello-World` (outside the installation): 422 `github_repository_not_granted`. Ref `no-such-ref-x`: 422
  `github_ref_not_found`.

So the App JWT, the installation token exchange, the real zipball fetch and the two refusals are now verified. Not
verified at that time: a private repository, a revoked or suspended installation, and the
rate-limit paths. All three were run later on 5 Dec 2026: see `docs/foundation/live-runs/2026-12-05-r1-never-run-checks.md`.

## What was checked with the key (2026-12-06)

The key was taken from the vault into a private file and never printed. The App is id `6054458`, slug
`tracex-repository-review-official`, owner `Ibrahim-Al-Jid`.

- `GET /app` answered 200, so the key signs a JWT GitHub accepts. The entry that authenticates is the one stored as
  "GitHub App private key (TraceX) NEW"; the older vault entry no longer matches the App's key and answers 401
  "A JSON web token could not be decoded", so it is stale and should be removed.
- `GET /app/installations` answered 200: one installation, `188919860`, on `Ibrahim-Al-Jid`, not suspended,
  `repository_selection: selected`, permissions exactly `contents: read` and `metadata: read`.
- `GET /repos/Ibrahim-Al-Jid/tracex/installation` answered 200, so the App is installed on that repository, and an
  installation token was minted (201).
- `pytest tests/test_github_live.py -v` with `TRACEX_LIVE_GITHUB_APP_ID=6054458`,
  `TRACEX_LIVE_GITHUB_INSTALLATION_ID=188919860`, `TRACEX_LIVE_GITHUB_KEY_FILE=<the vault copy>` and
  `TRACEX_LIVE_GITHUB_REPO=Ibrahim-Al-Jid/tracex`: **3 passed in 4 s**. That is the installation read-only and active,
  a pinned snapshot of the default branch resolving to a 40-character commit and normalising to identical bytes twice,
  and an unknown ref reported as `RefNotFound`.

Still not run: the API intake route built on this client (repository import through `POST` on a running app), which
needs the app up against a database. The client path it calls is the one proven above.
