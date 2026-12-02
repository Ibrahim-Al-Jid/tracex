# ADR-019: Privacy requirements (DRAFT, needs human decision)

Status: **draft, needs human decision**. No legal or privacy review has happened.

## Question
What must TraceX promise about uploaded source code and account data?

## What the code does today (facts)
- Uploaded archives and snapshots are stored in a local object store. Evidence holds locators and digests, not code (Blueprint rule).
- Model-provider keys go only through the secret store.
- Audit events keep ids, event type, decision and request id, no code and no passwords.
- Retention starting values (ADR-016): temp uploads 24 h, raw diagnostics 7 days, audit 90 days, backups 30 days.
- A project can be deleted, and the purge job that removes its rows and stored objects is built (ADR-024): it runs after
  `project_purge_grace_seconds` (24 h) and keeps audit and security events with the project reference cleared. Backups are
  not touched by it.
- Accounts hold an email address and a password hash (ADR-015).

## Decisions needed
1. Is customer source code allowed to leave the host (sent to a model provider)? Today only a fake provider exists.
2. Retention periods: keep, shorten or lengthen the values above.
3. Deletion: how fast after a user asks, and does it include backups.
4. Where data may be stored (region).
5. Which privacy rules apply (the product owner has not named any).

## Decision
_Not made._ Fill in: answers, date, who decided.
