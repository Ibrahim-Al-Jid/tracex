# Approved-unverified references: design and proposed baseline

Status: **review-only, dormant**. The mechanism this page describes is behind a flag, the flag is not set in CI, and
strict reference evaluation is off throughout this pull request. The baseline list beside this page
(`unverified-references.json`) is a **proposal for review**. Its presence in the branch is not approval, not enforcement
and not a pass, and nothing in this pull request activates it. Activation is a separate change, owned by Ibrahim's side,
after a merge, against a trusted list on `main`.

## Why the form exists

A record can name a path the repository cannot verify: the path is not in the tree, and the history that was examined
does not contain it either. Today such a reference is either a failure or falls under a page-wide exemption that approves
an unknown number of occurrences. This form replaces the page-wide exemption with approval of one occurrence at a time,
and it keeps two kinds of statement apart: something a checker established by reading git objects, and something a person
approved with a written reason.

## What an approval binds to

An approval binds to all of: the exact record path; the literal reference as written; a unique occurrence of it; the full
original reference line; and the nearest nonblank line above and the nearest nonblank line below. **Exactly one matching
window** is required for an approval to apply.

> An approval is bound to the literal reference, the full reference line and its two surrounding nonblank lines in the
> named file, not to a line number. Moving the intact window within that same file does not invalidate it; editing any
> part of the window, or duplicating it, does; and an occurrence outside the window inherits nothing.

Two consequences, stated because they are the design and not accidents of it:

- moving an intact window inside its own record is **accepted**, because the approver read those three lines and they
  arrived together;
- a second occurrence of the same reference **inherits nothing** and needs its own window, because the approver never
  read it.

## Where authority comes from

The list is read from a **trusted revision**, never from the tree under review: the checker reads it with `git show
<rev>:<path>`, so a change that extends the list cannot approve itself.

- There is no fallback. A missing list, unreadable JSON, an empty list or an entry that is not exactly the five parts of
  a window **fails closed** before a single document is read.
- The initial list reaches `main` through a change that is reviewed as a change, with its exact digest recorded outside
  the branch, so the digest is fixed by review rather than by the tree being judged.
- The initial list is small and enumerated, one entry per occurrence. A wholesale list would be the page-wide exemption
  under a new name.
- The enforcing checker should run from the base copy against the head tree, so a change cannot replace the control that
  judges it. That is a CI wiring decision, not part of this mechanism, and it is not done here.

## What the output says

Three numbers and three lists, every run, never one aggregate:

- `UNVERIFIED <record>:<line>: <reference> (approved unverified: ...)` - the references an approval covered;
- `PROVED` and `PASS` - the references the checker verified, and what verified them;
- `FAIL` - everything unresolved, which is what decides the exit status.

A covered reference is reported as **approved unverified**. It is never reported as verified, in the output, in the
ledger or in this page. The summary line reads: `N approved unverified, M verified, K unresolved`.

A green run means **no unexpected unresolved references**. It never means everything is verified. A verified pass is
something the checker established by reading git objects; an approved unverified reference is something nobody
established, carrying a written reason and a person's approval.

## How it fails closed

Each of these is a failure: a marker or entry not in the accepted form; an entry with no matching window (stale); an
occurrence with no entry; a window matching more than one place (ambiguous); an entry naming another record or reference;
an unreadable list or revision; and a second occurrence with no window of its own.

## Tests

In `backend/tests/test_check_docs_paths.py`, in two groups.

Accepted: the unchanged window is approved unverified and never verified; an unrelated distant edit in the same record
keeps the approval; moving the intact window inside the record keeps it.

Refused: a neighbour edited; the window duplicated; the reference text changed; a second occurrence without its own
window; no list at the trusted revision; a malformed entry; the reference line moved so its neighbours differ; a working
tree that adds an entry the trusted revision does not carry.

## What this does not do

- It does not verify anything. An approved unverified reference is still unverified.
- It does not replace the removal proof, the declared-target form or the resolution rule. It is the last resort for a
  reference whose path cannot be found in the history that was examined.
- It does not switch itself on, and it does not become evidence of enforcement by being present in this branch.

## Open questions for the owner

1. Who owns the review of the list, and is that owner required to differ from the author of a change that adds an entry?
2. Does the initial list carry the four occurrences proposed beside this page, or start empty and let strict evaluation
   fail until each one is approved separately?
3. Does the enforcing checker run from the base copy in CI, and is that a change to this pull request or to the
   activation change?
