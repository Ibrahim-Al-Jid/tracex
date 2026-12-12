# 055 The write grant is recorded per installation and per repository, and checked before each action

**Status:** accepted, 13 December 2026. Phase 4 (F2, "GitHub fixes"). **Nothing here is built:** this records the decision
so the work is not re-litigated when it starts.

## Context

TraceX reads a repository today and never writes to one. The intake client is a read-only seam by construction: it fetches
trees and files, and the permission it asks the GitHub App for is read. `github_permissions_not_read_only` is already a
refusal in the status map, so a connection whose installation carries a write permission is rejected rather than used.

F2 changes that. It lets TraceX open a fix against a customer's repository, which means the product would hold a
capability that can change someone else's code. Two things follow from that, and both are about where the authority is
recorded rather than about the code that uses it.

The first is scope. A GitHub App installation covers an account, and an account holds repositories the customer did not
mean to open. A grant that says "TraceX may write" at installation level would let a fix land anywhere the installation
reaches, which is a wider permission than any single review needs.

The second is time. A permission checked once at setup is a permission that stays true after the customer has changed
their mind, and there is nothing in the product that would notice.

## Decision

A write grant is recorded per installation and per repository, signed by the owner, and revocable. It is checked before
each write action rather than once when the integration is set up.

The record holds: who signed it, when, which installation and which repository it covers, which kind of write it permits,
and its revocation (who revoked it and when, or that it is live). A revoked grant is refused before anything is read, and
the refusal is the same one the status map already gives a permission that is not read-only.

The write path is a second client. The intake client stays read-only, and the write client refuses without a live grant
for that repository, so "read-only by construction" survives the feature that gives the product a write capability.

## Consequences

- A fix cannot reach a repository the owner did not name, even inside an installation that covers it.
- Revocation takes effect on the next action, not on the next setup: there is no window in which a withdrawn grant is
  still honoured.
- There are two GitHub clients, and the seam between them is the grant check. That is a boundary worth having, because the
  alternative is one client whose authority depends on which method you call.
- Phase 4's estimate grows by a grant table, the signing and revocation paths, and the second client. The approval bound to
  the repository, branch, base commit and diff that F2 also requires is a separate decision and is not taken here.
