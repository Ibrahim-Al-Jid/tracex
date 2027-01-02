# The organisation installation path is proven against a stub (21 December 2026)

<!-- docs-paths: historical -->

This was a section of the gap ledger, moved out of it on 2 January 2027 and unchanged, so that
[docs/gaps.md](../../gaps.md) carries only what is open. Its paths, counts and dates are as they were when it was
written.

ERR-07 (`6353aad6`) lets an installation on an organisation connect like any other installation the user can reach: the
selected installation id is matched against `GET /user/installations`, and there is no account-type test on that branch -
only the path that runs without an installation id still requires the caller's own `User` account. The recorded evidence
is six tests against a stubbed client in `backend/tests/test_github_organisation_install.py`. This change did not verify
the flow with a live organisation installation, so the path is reasoned from source and tested against a stub, not
observed end to end. Closing it needs one real App with an installation on an organisation and a browser pass over the
install leg.
