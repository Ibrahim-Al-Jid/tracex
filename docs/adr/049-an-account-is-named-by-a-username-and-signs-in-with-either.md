# ADR-049: An account is named by a username, and it signs in with either

Status: **accepted** (8 Dec 2026). Migration `0028`; `modules/identity/service.py`, `api/routes_auth.py`,
`api/routes_account.py`.

## Context
ADR-015 made the email address the identity and the only value a sign-in form accepted. The redesigned sign-in screen
asks for a username and the profile screen shows one, so an account needs a name of its own: an address is not something
a person chooses, it is long, and it is the thing you least want to type on a phone.

## Decision
- **A username is stored, unique and shaped.** `accounts.username`, unique as `uq_accounts_username`, stored lowercase,
  3 to 32 characters of `a-z`, `0-9`, `.`, `_` and `-`, first character alphanumeric. The shape excludes `@`, which is
  what makes the next rule unambiguous.
- **Sign-in accepts either.** A value containing `@` is normalised as an email and looked up as one; anything else is
  looked up as a username. The row is taken `FOR UPDATE` either way, so the lockout, the failure counter and the session
  rotation of ADR-015 are unchanged.
- **A taken username is a `409`**, `code: username_taken`, read from the unique constraint rather than from a pre-check,
  so two registrations racing cannot both pass a check and then collide.
- **A profile edit may set it.** `PATCH /v1/account` writes the display name and the username together, with the same
  shape check and the same conflict.
- **An account made before this change has no username.** The column is nullable and such an account signs in with its
  email; the first profile edit also chooses a username, because the request requires one. Nothing is backfilled, because
  a generated handle is a name the person did not choose.

## Consequences
- ADR-015's "the email address is the identity" is now half of it: the email stays the unique contact address and the
  password-reset target, and the username is the name a person signs in with and is shown by.
- A username can be enumerated by trying to take it, which the email already could through the same `409`, so this adds
  no new enumeration channel.
- Nothing about registration, reset delivery or the lockout changes.
