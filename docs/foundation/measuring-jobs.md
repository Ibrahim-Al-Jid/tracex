# The measuring jobs (detection catalogue, step 1.7)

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

`corpus-owasp-python` runs `backend/scripts/corpus_owasp_python.py --archive /tmp/bp.tar.gz --check`. The corpus is
[`OWASP-Benchmark/BenchmarkPython`](https://github.com/OWASP-Benchmark/BenchmarkPython) at commit
`f1291485808b66e20ddb6b01b10dc71b3df8c8ba`: 1,230 cases, each one a single Python file, with the expected verdict in
`expectedresults-0.1.csv`. The benchmark is GPL-3.0 and every case is deliberately vulnerable code, so none of it is
vendored here. The CI job downloads the tarball, checks it against sha256
`0defda4cce2ea7675fbeae5b059b4d7cca7d49232529367133feb1adfb529096`, and scans it.

The runner follows the [OWASP scorecard's](https://github.com/OWASP-Benchmark/BenchmarkUtils) matching rule: a
finding counts only when the file and its expected CWE both match. Each category records true positives, false positives,
false negatives and true negatives. The topline rates are the means of the per-category rates, and the score is their
difference. The job refuses to use a partial scan as the baseline.

The initial file-only count was a diagnostic, not a scorecard. A finding in a case does not show that the expected
weakness was detected. Only a completed run using the corrected scorer supplies an OWASP number for promotion. A
benchmark category is not evidence for capabilities whose CWEs it does not cover, and a category row is not by itself
proof that a particular capability fired.

The first completed run using the corrected scorer (10 December 2026) recorded 6 true positives and 9 false
positives across 1,230 cases. Mean category TPR was 0.0123, mean category FPR was 0.0062, and the score was 0.0061.
See [the CI job](https://github.com/Ibrahim-Al-Jid/tracex/actions/runs/48596109426/job/149329739254) and the committed
baseline for the full counts. The run correctly reported drift against the old file-only baseline.

## Why they are separate jobs

Both need the pinned analyzer binaries and a database, which is the expensive part of the tool shard, so they pay the
same setup cost. They are separate from `tool-e2e` because they answer a different question: `tool-e2e` asks whether a
case passes, and these ask what the numbers are. A measuring job that shared a shard with the gate would make a moved
number look like a failing test.
