# 054 Ask TraceX spends from its own budget, keyed to the conversation

**Status:** accepted, 13 December 2026. Phase 4. **Nothing here is built:** this records the decision so the work is not
re-litigated when it starts.

## Context

Ask TraceX answers questions over a stored report. It is a panel beside a review, not a review: a person asks a question,
the answer is generated from the report that was already published, and the conversation can go on for several turns.

The model spend in this product is counted in `review_budgets`, one row per run (`project_id`, `run_id`, unique together)
with a non-null foreign key to `review_runs`, and `SharedReviewBudget` spends against it: the ceilings and the spend are
in that row, and each dispatched attempt reserves its own `model_requests` row. Two properties of that shape are load
bearing for the review path: the caps bind across processes because the spend is a database row rather than a process
counter, and the reservation is what stops two workers from spending the same call twice.

A panel over a stored report has no run to spend against. The review that produced the report is finished, its attempt is
over, and its budget row records what that review spent; spending a question against it would charge a conversation to a
review that had already ended, and would make a finished review's cost move after the fact.

## Decision

Ask TraceX keeps its own budget table, keyed to the conversation rather than to a run.

It holds: the conversation, the project the report belongs to, the cap the conversation may spend (calls, tokens), what it
has spent so far, and the lease that makes a spend atomic across processes - the same two properties the review budget
has, in the table where a conversation can be found.

`review_budgets` is unchanged. Its `run_id` stays non-null and its uniqueness stays `(project_id, run_id)`: a nullable
`run_id` would let a row exist with nothing to charge it to, and the constraint that keeps every review's spend attached
to a review is worth more than one table.

## Consequences

- A conversation has a cap a person can understand: it is the thing they are spending when they keep asking, and it ends
  when the conversation ends rather than when a review does.
- There are two budget tables, and each names what it is for. A future feature that spends model calls has to say which of
  them it spends from, which is the question this decision exists to answer once.
- The review path's accounting is untouched, so nothing already proved about `SharedReviewBudget` needs re-proving.
- Phase 4's estimate grows by one table, one migration and the lease handling a conversation needs. That is the cost of not
  weakening the review's constraint, and it is recorded here rather than discovered during the work.
