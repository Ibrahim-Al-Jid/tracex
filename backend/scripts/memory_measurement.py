"""NFR-003: what the analyzers actually cost in memory at the concurrency the limit allows.

`analyzer_tasks_per_review` is 2, and the memory ceiling each tool runs under is in `configs/limits.json`. What no run
had measured is the two of them at once: the ceiling is per tool, and the host pays for both. This script runs a real
review at the configured concurrency and samples the resident set of the analyzer processes while it runs, so the number
it prints is what the machine was holding rather than what the limit allows.

    cd backend
    python scripts/memory_measurement.py

It prints the peak combined resident set of the analyzer processes, the peak each tool reached on its own, how many ran
at once, and the verdict against the ceiling. The tools are found by the names their records carry, so it measures the
analyzers and not the worker, the database or the test harness.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from corpus_near_miss import admin_database  # noqa: E402
from tests.test_api_flow import env, fixture_zip  # noqa: E402
from tests.test_status_contract import NOW, TOOL_ROOT, _scan  # noqa: E402

from tracex.core.limits import load_limits, repo_root  # noqa: E402
from tracex.deterministic.catalog import load_registry  # noqa: E402
from tracex.engine.run import Attempt, process_job  # noqa: E402
from tracex.infrastructure.jobs import leases  # noqa: E402

#: The analyzer binaries, by the file name each tool record names.
TOOLS = ("semgrep", "trivy", "osv-scanner", "gitleaks")
PAGE = os.sysconf("SC_PAGE_SIZE")


def _tool_processes() -> list[tuple[str, int]]:
    """Every running analyzer process and its resident set, in KiB."""
    found: list[tuple[str, int]] = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            cmdline = (entry / "cmdline").read_bytes().replace(b"\x00", b" ").decode("utf-8", "replace")
        except OSError:
            continue
        name = next((tool for tool in TOOLS if f"/{tool}" in cmdline), None)
        if name is None:
            continue
        try:
            rss = int((entry / "statm").read_text().split()[1]) * PAGE // 1024
        except (OSError, IndexError, ValueError):
            continue
        found.append((name, rss))
    return found


class Sampler:
    """The peak resident set of the analyzers while a review runs, sampled rather than estimated."""

    def __init__(self) -> None:
        self.peak_total = 0
        self.peak_by_tool: dict[str, int] = {}
        self.samples = 0
        self.peak_concurrent = 0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        while not self._stop.is_set():
            found = _tool_processes()
            if found:
                self.samples += 1
                self.peak_total = max(self.peak_total, sum(rss for _name, rss in found))
                self.peak_concurrent = max(self.peak_concurrent, len(found))
                for name, rss in found:
                    self.peak_by_tool[name] = max(self.peak_by_tool.get(name, 0), rss)
            time.sleep(0.02)

    def __enter__(self) -> Sampler:
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._stop.set()
        self._thread.join(timeout=2)


def main() -> int:
    limits = load_limits()
    config = json.loads((repo_root() / "configs" / "limits.json").read_text())
    ceiling_kb = int(config["analyzer_memory_bytes"]) // 1024
    parallelism = limits.analyzer_tasks_per_review
    print(f"analyzer_tasks_per_review={parallelism} memory_bytes={ceiling_kb} KiB ({ceiling_kb / 1024 / 1024:.2f} GiB)")

    work = Path(tempfile.mkdtemp(prefix="tracex-mem-measure-"))
    try:
        with admin_database() as admin:
            os.environ["TRACEX_TEST_DATABASE_URL"] = str(admin)
            built = env.__wrapped__(str(admin), work)  # type: ignore[attr-defined]
            eng, store, login = next(built)
            try:
                _eng, _store, a, ha, pid, sid = _scan((eng, store, login), fixture_zip("positive"), "key-mem-measure")
                with eng.begin() as c:
                    job = leases.claim_next(c, "w1", NOW, 60)
                attempt = Attempt(engine=eng, job=job, store=store, reg=load_registry(),
                                  limits=limits, tool_root=TOOL_ROOT, now=NOW, parallelism=parallelism)
                with Sampler() as sampler:
                    state = process_job(attempt)
                print(f"review {sid} finished {state!r}")
            finally:
                eng.dispose()
                built.close()
    finally:
        shutil.rmtree(work, ignore_errors=True)

    if sampler.samples == 0:
        print("FAIL: no analyzer process was sampled, so nothing was measured", file=sys.stderr)
        return 1
    print(f"samples={sampler.samples} peak concurrent analyzers={sampler.peak_concurrent}")
    for name, rss in sorted(sampler.peak_by_tool.items()):
        print(f"  {name}: peak {rss} KiB ({rss / 1024:.1f} MiB)")
    print(f"peak combined {sampler.peak_total} KiB ({sampler.peak_total / 1024:.1f} MiB) "
          f"against a per-tool ceiling of {ceiling_kb} KiB")
    if sampler.peak_concurrent < parallelism:
        print(f"NOTE: the peak concurrency observed was {sampler.peak_concurrent}, below the {parallelism} the limit allows")
    ok = sampler.peak_total < ceiling_kb
    print("verdict: " + ("the analyzers at this concurrency stay under one tool's ceiling" if ok
                         else "the analyzers at this concurrency exceed one tool's ceiling"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
