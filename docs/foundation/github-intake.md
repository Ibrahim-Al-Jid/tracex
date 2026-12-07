# GitHub read-only intake (Phase 1.5)

## The GitHub App
Ibrahim Hamdy registered the App and installed it on his account. Facts as he gave them: App ID 6054458, installation ID 188919860, permissions Contents read-only and Metadata read-only. The private key is held in the vault, not in this repository, and no value from it is stored here.

## What exists
- `POST /v1/github/installations` registers an installation id for the signed-in account (Idempotency-Key required). `GET /v1/github/installations` lists them. `GET /v1/github/installations/{id}/repositories` lists what GitHub says the installation can read.
- `GET /v1/github/available-installations` lists what the App can see on GitHub (`GET /app/installations`, App JWT, no installation token), so a screen offers a list instead of asking for a numeric id. Each item carries the GitHub account the installation belongs to (`account_login`, and `account_type` as `User` or `Organization`) so a picker can name it, and says whether it is already `registered` by the caller, `claimed` by another account, `suspended`, and whether every reported permission is `read`. An installation another account holds is reported as claimed and is not offered: one grant stays with one account. This is what closes the manual-ID path: the id a returning browser carries from GitHub goes to `POST /v1/github/installations`, which already exists, and anything not carried is found here.
- `GET /v1/github/installations/{id}/repositories/{owner}/{name}/refs` lists that repository's branches and tags, and `GET .../resolve?ref=` answers the 40-character commit the ref names right now, with no archive fetched and nothing written, together with `committed_at` (the committer date GitHub reports, ISO-8601, null when the payload carries none) so the confirmation before Start can show a date beside the hash. Together they let a screen show the immutable commit before a scan is started; both use an installation token limited to that one repository, and both answer `github_repository_not_granted` 422 for a repository the installation does not grant and `github_ref_not_found` 422 for a ref that does not exist.
- Rows live in `github_connections` (`install_id`, `permissions`, `state` active or revoked).
- An installation that grants more than read is refused, and so is one that reports no permissions at all: an empty set is not evidence of read-only access, so the check fails closed rather than accepting it. Access that GitHub withdraws (401, 403, 404, or a suspended installation) becomes `revoked`; a revoked connection answers 409 `github_access_revoked` and is not sent to GitHub again until it is registered again.
- `POST /v1/projects/{project_id}/github-intakes` (Idempotency-Key required) reads one repository the installation was granted into a project asset, at one commit. The body names the asset, the connection, `owner/name` and an optional ref (branch, tag or commit; the default branch when omitted). No URL is accepted and nothing is cloned. The request holds no database connection while GitHub is called: a short transaction checks the project, asset, installation and idempotency key, the fetch and archive checks run with nothing open, and a second short transaction takes the key's lock again, re-checks, stores and records. Two requests with one key can both fetch; only one writes and the other replays.
- The client asks GitHub for an installation token limited to that one repository and to contents and metadata read, resolves the ref to a 40-character commit, and downloads that commit's archive in chunks, stopping at `zip_max_compressed_bytes` (413). The commit id is stored in the artifact version's provenance (`github.repository`, `commit`, `ref`, `installation_id`).
- The archive goes through the same checks as an upload (`validate_zip`: unsafe paths, links, special entries, size and ratio limits), is stripped of GitHub's `owner-repo-sha/` wrapper and rewritten in sorted order with a fixed timestamp, then validated again. The bytes therefore depend only on the files, so a second import of the same commit reuses the stored bytes, and the same files uploaded as a ZIP normalise to the same bytes and the same `normalized_digest`. A scan then runs on the artifact like any other.
- **Connecting is one click and nothing typed.** `GET /v1/github/install/start` answers a 302 to
  `https://github.com/apps/<slug>/installations/new` with a random `state`, and keeps only the state's hash on the
  session that asked for it, with the project the browser came from. The App's **Setup URL** is set to
  `GET /v1/github/install/callback`: GitHub appends `installation_id` and `setup_action` to it, the route compares the
  state it gets back with the one the session holds, refuses one older than ten minutes, spends it, registers the
  installation through the same read-only check as `POST /v1/github/installations`, and sends the browser to the intake
  screen with `github_connection=<id>`. A refusal travels the same way as `github_error`:
  `github_permissions_not_read_only`, `github_access_revoked`, `github_install_state_invalid` or
  `github_install_incomplete`, and `github_install_requested` when an organisation approves installs by request and the
  installation does not exist yet.
- `GET /v1/account` answers the signed-in account's name, email and avatar. No avatar is stored, so `avatar_url` is null
  until there is a source for it, and a name falls back to the part of the email before the `@`.
- Errors: `github_repository_not_granted` 422, `github_ref_not_found` 422, `archive_rejected` 422, 413 for an archive over the limit, 409 `github_access_revoked` (the connection is marked revoked and committed, as when listing), 503 when GitHub cannot be reached or no App is configured.
- Settings: `TRACEX_GITHUB_APP_ID` turns intake on; `TRACEX_GITHUB_APP_KEY_REF` is the secret-store reference of the key (required when the App id is set); `TRACEX_GITHUB_APP_SLUG` is the slug the install URL is built from, because GitHub routes an install by slug and not by the numeric id; `TRACEX_GITHUB_TIMEOUT_SECONDS` bounds a call. With no App id the routes answer 503. A key kept on one line is restored to PEM lines before signing.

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
- Verified on real GitHub on 2026-12-05 with the App key (see `github-live-check.md`): the zipball and commits endpoints, the installation token exchange, a pinned commit equal to GitHub's HEAD, and the 422 refusals for a repository outside the installation and for an unknown ref. Not verified: a private repository, a revoked installation, rate limits, and any repository larger than the one public repository fetched.
