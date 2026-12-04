# GitHub read-only intake (R1.6)

## The GitHub App
Ibrahim Hamdy registered the App and installed it on his account. Facts as he gave them: App ID 6054458, installation ID 188919860, permissions Contents read-only and Metadata read-only. The private key is held in the vault, not in this repository, and no value from it is stored here.

## What exists
- `POST /v1/github/installations` registers an installation id for the signed-in account (Idempotency-Key required). `GET /v1/github/installations` lists them. `GET /v1/github/installations/{id}/repositories` lists what GitHub says the installation can read.
- Rows live in `github_connections` (`install_id`, `permissions`, `state` active or revoked).
- An installation that grants more than read is refused. Access that GitHub withdraws (401, 403, 404, or a suspended installation) becomes `revoked`; a revoked connection answers 409 `github_access_revoked` and is not sent to GitHub again until it is registered again.
- Settings: `TRACEX_GITHUB_APP_ID` turns intake on; `TRACEX_GITHUB_APP_KEY_REF` is the secret-store reference of the key (required when the App id is set); `TRACEX_GITHUB_TIMEOUT_SECONDS` bounds a call. With no App id the routes answer 503. A key kept on one line is restored to PEM lines before signing.

## What was verified, and what was not
- Run: `backend/tests/test_github_installations.py`, offline. The client is exercised against a fake HTTP transport and a stub; the App token is checked against its public key.
- Not run: any call to api.github.com. The real key has not been loaded by this code, `HttpGitHubClient` has not talked to GitHub, and the installation token request has not been seen accepted.
- Not built: reading files at a pinned commit, bounded fetch, and the ZIP parity check against the same deterministic result. Those are part 2.
