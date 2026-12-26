# Bounded parallel static analysis (R1 phase 1.6, F3)

A review runs its static-analysis tools (Semgrep, and OSV-Scanner when there is a lockfile) through
`backend/src/tracex/deterministic/dispatch/run_all.py`. Two forms exist and they must give the same result.

- **Serial baseline (default).** `TRACEX_ANALYZER_PARALLELISM=1`. The tools run in order, in one thread, as they always did.
- **Bounded parallel.** `TRACEX_ANALYZER_PARALLELISM=N`, 2 to 8. Up to N tools run at once; the cap is 8 and a value
  outside 1 to 8 is refused at start-up.

## What is guaranteed

- Results come back in tool order, so the committed rows, the digest a resumed attempt checks and the report do not
  depend on which tool finished first.
- The failure raised is the first in tool order, so a repeated run fails the same way. The other tools are told to stop
  and are waited for before the run ends.
- A cancel reaches every running tool.
- Nothing about the sandbox changes. Each tool keeps its own memory, process and wall-clock limits.

## What it costs

Each running tool can use `analyzer_memory_bytes`, so N tools need up to N times that on the worker host. Size the host
before raising the setting. One worker still takes one job at a time.

## What was measured

`tests/test_static_parallel_parity.py`: results equal the serial baseline for bounds 2, 3, 5 and 8 over repeated runs
with uneven durations; the number of tools running at once never exceeds the bound; failure order, stop and wait, and
cancel; and one full review of the `positive` fixture gives the same report serial and with N=4, ignoring random ids.

Not measured: a speed-up. The fixtures trigger one tool, so the end-to-end test proves the wiring and the parity, not
the gain. A speed figure needs a repository with a lockfile and both tools on the machine that runs the stack (F4), and
belongs in the Phase 1.6 evidence. The specialist (model) stage is not parallel: it shares one review budget and is a
separate decision.
