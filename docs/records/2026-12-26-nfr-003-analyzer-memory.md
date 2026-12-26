# What the analyzers cost in memory at the configured concurrency (26 December 2026)

`analyzer_tasks_per_review` is 2 and each tool runs under a memory ceiling. Neither number had been measured against the
other: the ceiling is per tool, and the machine pays for both at once. This is the measurement.

## What ran

```
cd backend
python scripts/memory_measurement.py
```

The script builds a database through the product's own paths, runs the `positive` fixture review to completion at
`analyzer_tasks_per_review`, and samples the resident set of the analyzer processes every 20 ms while it runs. It finds
them by the names their tool records carry, so the worker, the database and the harness are not in the number.

## The numbers

```
analyzer_tasks_per_review=2 memory_bytes=8388608 KiB (8.00 GiB)
review c78a64c0-d1a7-40d3-8081-7a5fe56c1de4 finished 'completed'
samples=119 peak concurrent analyzers=6
  gitleaks: peak 61844 KiB (60.4 MiB)
  semgrep: peak 115972 KiB (113.3 MiB)
peak combined 320436 KiB (312.9 MiB) against a per-tool ceiling of 8388608 KiB
verdict: the analyzers at this concurrency stay under one tool's ceiling
```

- **312.9 MiB** was the most the analyzers held at once, against a per-tool ceiling of **8 GiB**: 26 times of headroom
  for the pair.
- The heaviest single tool was semgrep at **113.3 MiB**; gitleaks reached **60.4 MiB**.
- Six analyzer processes were alive at the peak because semgrep forks workers; the *tasks* at once were the two the
  limit allows, and the `parallelism` argument of the run was set to that limit.

## What it does not establish

- That a different tree costs the same. A larger source tree gives semgrep more to read, and this measured the positive
  fixture.
- Anything about the model layer or the worker's own footprint; the ceiling it measures against is the analyzer's.
- That the host's own limit (cgroup or container) is set to the same value. `configs/limits.json` is what the runner
  applies to a tool, and this measures what the tools used, not what the machine enforces.
