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

`corpus-owasp-python` runs `backend/scripts/corpus_owasp_python.py --archive /tmp/bp.tar.gz --check`. The corpus is
[`OWASP-Benchmark/BenchmarkPython`](https://github.com/OWASP-Benchmark/BenchmarkPython) at commit
`f1291485808b66e20ddb6b01b10dc71b3df8c8ba`: 1,230 cases, each one a single Python file, with the expected verdict in
`expectedresults-0.1.csv`. The benchmark is GPL-3.0 and every case is deliberately vulnerable code, so none of it is
vendored here. The CI job downloads the tarball, checks it against sha256
`0defda4cce2ea7675fbeae5b059b4d7cca7d49232529367133feb1adfb529096`, and scans it.

The benchmark's own scoring is the one the runner uses. A case is a true positive when the engine reports a finding on a
real vulnerability, a false positive when it reports one on a case the benchmark calls safe, a false negative when a
real vulnerability gets no finding, and a true negative when a safe case gets none. The score is `TPR - FPR`, and the
baseline is `docs/records/corpus/owasp-python-baseline.json`, which also records the per-category counts so a change in
one family is readable without rerunning the corpus.

Measured on 10 December 2026, the first run: 1,230 cases, 452 of them real vulnerabilities. The engine reported a
finding on 17 cases: 7 true positives and 10 false positives. That is a true positive rate of 0.0155, a false positive
rate of 0.0129, and a score of 0.0026. The score is low because the benchmark's categories are mostly ones this
catalogue does not target yet (path traversal, command injection, cross-site scripting, SQL injection, weak hashing);
it is a measurement of where the catalogue stands, not a target it is being held to. What matters for step 1.8 is the
per-category column: a capability's promotion record cites the category its rule answers, and a category where the
engine reports nothing is a category with no capability to promote.

## Why they are separate jobs

Both need the pinned analyzer binaries and a database, which is the expensive part of the tool shard, so they pay the
same setup cost. They are separate from `tool-e2e` because they answer a different question: `tool-e2e` asks whether a
case passes, and these ask what the numbers are. A measuring job that shared a shard with the gate would make a moved
number look like a failing test.
