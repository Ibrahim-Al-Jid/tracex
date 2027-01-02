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

## A note that quotes the reference it is about

A record may explain a reference by quoting it. The quotation is text about a reference, not a second reference, and it
is read that way only under a binding that can be checked:

- the quotation stands alone on its own line: the original's line number, then its token, byte for byte, and nothing
  else on that line. The explanation goes on the line below, so the form is the whole line and a line carrying anything
  after it is not a quotation;
- the line sits under a heading of its own naming that same line number, with a blank line between the heading and the
  quotation, so the form is the note syntax and not any sentence that happens to start the same way;
- the line it names is an occurrence the check itself reads - a prose line it reads as a claim, not a fenced block, not
  a declaration line, not a quotation itself - that is earlier in the record, and it carries that spelling as exactly
  one token of exactly one span, with no splitting and no normalisation of decoration or whitespace into a match;
- exactly one quotation names that original.

Nothing else counts. A heading, a marker or a copied sentence on its own suppresses nothing, because it is not bound to
an occurrence. If two quotations name the same original, or two originals could be meant, the binding is ambiguous and
every one of them is read as an ordinary reference. If a note names a path that was not already in the record, that is
an ordinary reference too: a note cannot introduce anything.

The original is never suppressed. It is checked on its own line, and its approval is matched from the trusted base list
like any other. A disposition belongs to the occurrence that earned it, and only one kind of disposition counts: the
original must be an approved unverified entry for that token on that line. A proved removal, a settled reference or a
path that exists on disk disposes of nothing, and neither does another reference that happens to share the line, so a
line carrying a resolving path beside the quoted one proves nothing about the quoted one. And a quotation of an original
that is unresolved and unapproved is an ordinary reference, failed by strict evaluation - so a note cannot launder a
reference nobody ruled on.

<!-- docs-paths: historical -->
Measured on 2026-12-26 in a scratch copy of this branch at `002233b8`, as the test of the property above rather than as a
reading of it: a note was appended to `docs/records/dead-files.md` quoting `backend/src/<distribution>.egg-info/` in the form
above, with the line it quoted left unapproved. The run answered two failures, not one - the quoted line still failed for
want of a removal proof, and the quotation line failed as `quotation (the quotation's original is unresolved and
unapproved)`. Writing the note made the record worse than leaving it alone, which is the behaviour the rule is for.

## Where authority comes from

The list is read from a **trusted revision**, never from the tree under review: the checker reads it with `git show
<rev>:<path>`, so a change that extends the list cannot approve itself.

- There is no fallback. A missing list, unreadable JSON, an empty list or an entry that is not exactly the five parts of
  a window **fails closed** before a single document is read.
- The initial list reaches `main` through a change that is reviewed as a change, with its exact digest recorded outside
  the branch, so the digest is fixed by review rather than by the tree being judged.
- The initial list is small and enumerated, one entry per occurrence. A wholesale list would be the page-wide exemption
  under a new name.

The proposed list carries **two** entries: the original reference in each of the two records. It carried four before the
quotation rule existed, and the two that came out were byte-exact quotations of an original that is approved on its own
line, so they never needed slots of their own. The list shrank because two occurrences stopped being references, not
because anything became verified: the same two references are still unverified, still approved by a person, and still
reported as approved unverified.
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

## A removal resolved by a merge

A merge commit does not prove a removal here. Two parents do not say which side a path came from, so the proof this
mechanism uses - present at the single parent, absent at the commit - cannot be made, and the reference is recorded as
unproved rather than guessed at. Strict evaluation fails it. A path difference relative to a named first parent would be
a different claim with a different name, and it is not made by this change: the sole-parent rule stays as it is until it
is decided separately, and no second-parent substitution is proposed.

## What the removal proof requires, and the limit that remains

The proof is three checked reads and nothing wider: the commit that deleted the path has exactly one parent; that exact
path is present in the parent's tree, read successfully; and that exact path is absent from the removing commit's tree,
read successfully. The read has to answer with one entry whose path is that exact path, in the same spelling, and with
one entry rather than several; a trailing slash names the same path in the tree, and it is the only spelling the read
normalises.

A read that cannot be performed is not evidence of absence. An unreadable object or tree, a non-zero status, an answer
for a different path, an answer of the wrong kind or an ambiguous answer makes the evidence invalid, and invalid evidence
fails the reference under strict evaluation: it is not counted as absence, it does not fall through to an approval, and
it does not leave the reference quietly open.

One limit remains, and this fix does not touch it: the removing commit is found by searching local history for a deletion
of the path, not by fetching a named object. That is not the limited object retrieval a shallow CI environment would
need, and whatever retrieval happens in CI is a separate question this change does not answer.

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
