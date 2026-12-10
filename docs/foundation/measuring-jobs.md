# The measuring jobs (phase 5, step 1.7)

Two jobs in CI measure the engine rather than gate it. Both are reports: a low number is not a failure and never has
been. Each one compares its numbers to a baseline committed under `docs/records/`, and fails only when a number differs
from that baseline, because a number that moved is a change nobody has read yet. The fix for a moved number is to read
the diff, explain it in the record, and rewrite the baseline in the same change.

## The near-miss corpus

`corpus-near-miss` runs `backend/scripts/corpus_near_miss.py --check`. The corpus is the catalogue's own: every
capability that ships a `fixtures/near_miss/` tree, scanned in one run through the real pipeline. A near miss is a tree
that looks like the defect and is not one, so the number that matters is how many findings came back on those trees.

The runner records, per capability, the run's state, how many findings carried that capability's own weakness, and which
other weaknesses the run reported. The baseline is `docs/records/corpus/near-miss-baseline.json`.

It reports two things worth knowing and neither of them is a gate:

- **A capability reporting its own weakness on its near miss** is a false positive: the check fires on a tree that was
  written to look like the problem and not be it. That capability cannot honestly be promoted above `implemented` until
  the fixture or the rule is settled, whatever its positive fixture does.
- **Other weaknesses reported on the tree** are other capabilities' findings on a tree that was not written for them.
  They do not make the run wrong, and they are worth reading, because a tree built to be a near miss for one check is
  often a genuine hit for another.

Measured on 10 December 2026, the first run of the corpus: 37 trees, 2 findings on a near miss, both of them a
capability's own weakness (`CAP-WK-030-dockerfile-do-not-pass-secrets` and `CAP-WK-039-aws-s3-no-public-access-with-acl`).

## The OWASP Benchmark for Python

Not built yet. Step 1.7 asks for it as the second measuring job: a pinned benchmark corpus, scanned by this engine, with
its true positive rate, false positive rate and score recorded against a committed baseline the same way the near-miss
corpus is. It lands as `corpus-owasp-python` with its own runner and baseline, and the promotion records that step 1.8
writes cite its numbers.

## Why they are separate jobs

Both need the pinned analyzer binaries and a database, which is the expensive part of the tool shard, so they pay the
same setup cost. They are separate from `tool-e2e` because they answer a different question: `tool-e2e` asks whether a
case passes, and these ask what the numbers are. A measuring job that shared a shard with the gate would make a moved
number look like a failing test.
