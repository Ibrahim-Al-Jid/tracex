# ADR-046: An installation is connected by the person who owns it

Status: **accepted** (8 Dec 2026). `modules/github_intake/oauth.py`, `api/routes_github.py`, migration-free.

## Context
The install flow ended at a callback carrying a numeric `installation_id` that GitHub had echoed back with the state.
Registering it fetched the installation with the App's own credentials, which see every installation of the App, so the
number was the only thing tying the installation to the person who clicked. Anyone with a session and a number could
connect an installation they do not own, and the intake screen could list every installation the App could see.

## Decision
- **A browser flow that proves ownership.** `GET /v1/github/install/start` sends the browser to GitHub's authorize
  endpoint with a state bound to the session and a PKCE challenge; the callback exchanges the code for a short-lived
  user token, reads `GET /user` and `GET /user/installations`, and accepts only an installation whose account is that
  user. Three legs, in order: authorize, install the App if it is not installed yet, authorize again to read what the
  person now has.
- **Nothing new is stored to make PKCE work.** The code verifier is `HMAC(secret, state)`, so the server can recompute it
  from the state it already validated and a second column does not exist to leak. The state itself is stored hashed in
  the session, as before, with a phase prefix (`authorize.`, `install.`, `finish.`) so a state cannot be replayed into a
  leg it was not issued for, and the existing TTL applies.
- **The callback's query never reaches a log.** `nginx.conf` turns the access log off for that one location, and the
  log scrubber strips the query string from `uvicorn.access` records for it, because the code and the state are both in
  it.
- **Two settings, no default.** `TRACEX_GITHUB_APP_CLIENT_ID` and `TRACEX_GITHUB_APP_CLIENT_SECRET`. Without them the
  install screen redirects with `github_not_configured` rather than failing at GitHub.
- **The numeric-id route stays.** `POST /v1/github/installations` and `GET /v1/github/available-installations` behave as
  they did before this change, because the browser flow is additive and a documented route that starts answering 503 is
  a breaking change to anything already using it.

## What this does not decide
Registering an installation that another account already holds is still allowed: `register_installation` upserts on
`(account_id, install_id)`, so two accounts of the same team can connect the same installation and both read what it
grants. That was true before this change and it is a product question, not a code one: it is the same organisation's
repositories, and refusing it would block a second teammate from connecting an installation the first one already did.
It is recorded here so the next reader does not assume the ownership check covers it.

## Consequences
- A deployment that wants the browser flow configures the client id and secret. The App's private key is still what reads
  installations; the user token is used for nothing except proving who is asking.
- An installation is registered after the browser proves ownership, so the number a user types is no longer the only
  guard on that route.
- The extra round trip means an install takes two GitHub screens instead of one, and a person who has already installed
  the App is sent to the authorize screen once.
