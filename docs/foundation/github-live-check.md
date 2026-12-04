# GitHub intake: live check (R1.6 Stage B)

The intake code is tested offline against a stub and a mock transport. This page describes the one check that talks to
the real GitHub API, and what has and has not been run.

## Run it

You need the GitHub App's private key. It stays in the vault: do not put it in the repository, in a shell history or in
CI. Save it to a file only you can read, for example `chmod 600 /path/to/app.pem`.

The App id and installation id are not secrets. Values for the current App: id `6054458`, installation `188919860`
(Contents and Metadata, read-only).

```sh
cd backend
python -m venv .venv && . .venv/bin/activate      # skip if you already have one
pip install -c requirements.lock -e '.[dev]'      # the install CI uses for the backend job
export TRACEX_LIVE_GITHUB_APP_ID=6054458
export TRACEX_LIVE_GITHUB_INSTALLATION_ID=188919860
export TRACEX_LIVE_GITHUB_KEY_FILE=/path/to/app.pem
# optional: export TRACEX_LIVE_GITHUB_REPO=owner/name   # default: first repository the installation grants
pytest tests/test_github_live.py -v -rs
```

`-rs` prints why a test was skipped. A run that shows `3 passed` is the real check; `3 skipped` means a variable is missing.

Without the three variables every test in the file is skipped, so CI is unaffected.

The tests only read. They check that the installation grants contents and metadata read-only and is not suspended,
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
