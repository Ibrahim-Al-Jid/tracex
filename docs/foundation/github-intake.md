# GitHub read-only intake (R1 phase 1.5)

## The GitHub App
Ibrahim Hamdy registered the App and installed it on his account. Facts as he gave them: App ID 6054458, installation ID 188919860, permissions Contents read-only and Metadata read-only. The private key is held in the vault, not in this repository, and no value from it is stored here.

## What exists
- **Connect GitHub** starts a GitHub App authorization bound to the current TraceX session. The callback exchanges the code on the server and finds the personal installation that belongs to the GitHub user. If that account has not installed the App, the flow goes through installation and then verifies the account again. The callback takes the browser back to the project intake screen.
- `GET /v1/github/installations` lists the caller's connections. `GET /v1/github/available-installations` supplies GitHub account names for those connections. Registration by a typed id is disabled for the deployed service.
- `GET /v1/github/installations/{id}/repositories/{owner}/{name}/refs` lists that repository's branches and tags, and `GET .../resolve?ref=` answers the 40-character commit the ref names right now, with no archive fetched and nothing written, together with `committed_at` (the committer date GitHub reports, ISO-8601, null when the payload carries none) so the confirmation before Start can show a date beside the hash. Together they let a screen show the immutable commit before a scan is started; both use an installation token limited to that one repository, and both answer `github_repository_not_granted` 422 for a repository the installation does not grant and `github_ref_not_found` 422 for a ref that does not exist.
- Rows live in `github_connections` (`install_id`, `permissions`, `state` active or revoked).
- An installation that grants more than read is refused, and so is one that reports no permissions at all: an empty set is not evidence of read-only access, so the check fails closed rather than accepting it. Access that GitHub withdraws (401, 403, 404, or a suspended installation) becomes `revoked`; a revoked connection answers 409 `github_access_revoked` and is not sent to GitHub again until it is registered again.
- `POST /v1/projects/{project_id}/github-intakes` (Idempotency-Key required) reads one repository the installation was granted into a project asset, at one commit. The body names the asset, the connection, `owner/name` and an optional ref (branch, tag or commit; the default branch when omitted). No URL is accepted and nothing is cloned. The request holds no database connection while GitHub is called: a short transaction checks the project, asset, installation and idempotency key, the fetch and archive checks run with nothing open, and a second short transaction takes the key's lock again, re-checks, stores and records. Two requests with one key can both fetch; only one writes and the other replays.
- The client asks GitHub for an installation token limited to that one repository and to contents and metadata read, resolves the ref to a 40-character commit, and downloads that commit's archive in chunks, stopping at `zip_max_compressed_bytes` (413). The commit id is stored in the artifact version's provenance (`github.repository`, `commit`, `ref`, `installation_id`).
- The archive goes through the same checks as an upload (`validate_zip`: unsafe paths, links, special entries, size and ratio limits), is stripped of GitHub's `owner-repo-sha/` wrapper and rewritten in sorted order with a fixed timestamp, then validated again. The bytes therefore depend only on the files, so a second import of the same commit reuses the stored bytes, and the same files uploaded as a ZIP normalise to the same bytes and the same `normalized_digest`. A scan then runs on the artifact like any other.
- `GET /v1/account` answers the signed-in account's name, email and avatar. No avatar is stored, so `avatar_url` is null
  until there is a source for it, and a name falls back to the part of the email before the `@`.
- Errors: `github_repository_not_granted` 422, `github_ref_not_found` 422, `archive_rejected` 422, 413 for an archive over the limit, 409 `github_access_revoked` (the connection is marked revoked and committed, as when listing), 503 when GitHub cannot be reached or no App is configured.
- The GitHub App ID, slug, OAuth client ID, OAuth client secret and private-key reference are configured on the server. The App's Callback URL and Setup URL both point to `/v1/github/install/callback` on the deployment origin. See [GitHub App configuration](../../README.md#github-app).

## What was verified, and what was not
- Run for the transaction split: no connection is checked out of the pool while the stub is called; a failed fetch leaves no row and no idempotency record; two requests with one key that both fetched write one artifact. Measured only against the stub: no real GitHub latency was involved.
- Run: `backend/tests/test_github_install_flow.py` and `backend/tests/test_account_profile.py`, offline, with GitHub
  mocked at the client boundary: the state is kept only as a hash, a second start issues a new one, a state issued to one
  session is refused for another, a replay registers nothing twice, an expired state is refused, an installation that
  grants more than read comes back with the reason, an organisation that approves by request waits, a foreign project id
  is a 404, and both routes need a session. Not run: the redirect itself against GitHub. The development App is
  registered by its owner and its key stays in their store, so no install has been started from this code and GitHub has
  never sent a browser back to the callback.
- Run: `backend/tests/test_github_installations.py`, offline. The client is exercised against a fake HTTP transport and a stub; the App token is checked against its public key.
- Not run: any call to api.github.com. The real key has not been loaded by this code, `HttpGitHubClient` has not talked to GitHub, and the installation token request has not been seen accepted.
- Run for intake: `backend/tests/test_github_intake.py`, offline: the unwrapped archive equals the upload of the same files byte for byte; the extracted snapshot digest is equal; an unsafe archive is refused; import stores the commit and reuses bytes; the refusals above; scoping to the caller's project, asset and installation; revoked access recorded; idempotent replay; and, with Semgrep and bubblewrap present, a real scan of a GitHub import reports the same findings as a scan of the same files uploaded. Removing the wrapper removal fails the first two.
- Run live on 2026-12-06: `backend/tests/test_github_intake_live.py` drives the API app, a real Postgres, the local
  encrypted secret store and the real App key, registers the real installation, imports a real repository at a real
  commit through `POST /v1/projects/{id}/github-intakes` with an `Idempotency-Key`, and gets the stored answer on a
  replay without a second fetch. Record and numbers: `docs/records/live-runs/2026-12-06-github-intake-route.md`. That run measured
  real GitHub latency; the offline tests above still hold the failure paths.
- Verified on real GitHub on 2026-12-05 with the App key (see the live check below): the zipball and commits endpoints, the installation token exchange, a pinned commit equal to GitHub's HEAD, and the 422 refusals for a repository outside the installation and for an unknown ref. Not verified: a private repository, a revoked installation, rate limits, and any repository larger than the one public repository fetched.

## The live check

The intake code is tested offline against a stub and a mock transport. This page describes the one check that talks to
the real GitHub API, and what has and has not been run.

### Run it

You need the GitHub App's private key. It stays in the vault: do not put it in the repository, in a shell history or in
CI. Save it to a file only you can read, for example `chmod 600 /path/to/app.pem`.

The App id and installation id are not secrets. Values for the current App: id `6054458`, installation `188919860`
(Contents and Metadata, read-only; the live installation also reports `actions: read`, see below).

```sh
cd backend
python -m venv .venv && . .venv/bin/activate      ## skip if you already have one
pip install --require-hashes -r requirements.lock   ## then, separately:
pip install --no-deps -e '.[dev]'
export TRACEX_LIVE_GITHUB_APP_ID=6054458
export TRACEX_LIVE_GITHUB_INSTALLATION_ID=188919860
export TRACEX_LIVE_GITHUB_KEY_FILE=/path/to/app.pem
## optional: export TRACEX_LIVE_GITHUB_REPO=owner/name   ## default: first repository the installation grants
pytest tests/test_github_live.py -v -rs
```

`-rs` prints why a test was skipped. A run that shows `3 passed` is the real check; `3 skipped` means a variable is missing.

Without the three variables every test in the file is skipped, so CI is unaffected.

The tests only read. They check that the installation grants contents and metadata and every permission it has is read, and is not suspended,
that a pinned snapshot of the default branch resolves to a 40-character commit and normalises to identical bytes twice,
and that an unknown ref is reported as `RefNotFound` rather than as a server error.

### What was checked without the key

On 2026-12-04, against the public repository with no credentials:

- The zipball endpoint answers 401 without a token, then serves the archive from `codeload.github.com` once redirects
  are followed. The archive of commit `4748ac3` is 13 MB, 873 entries, wrapped in one `owner-repo-<sha>/` directory.
- `unwrap_and_normalise` accepts that real archive (729 files after the wrapper and directories are removed) and gives
  the same bytes on a second run.
- An unknown ref is answered 422 by the commits endpoint.

This does not exercise the App JWT, the installation token or the private-repository path. Those need the key.

### Not yet verified

- The App JWT and installation token exchange against GitHub.
- A private repository fetch and a revoked installation, end to end.

### Run with the App key on 2026-12-05 (real GitHub, Ibrahim Hamdy's own account)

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
rate-limit paths. All three were run later on 5 Dec 2026: see `docs/records/live-runs/2026-12-05-r1-never-run-checks.md`.

### What was checked with the key (2026-12-06)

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
