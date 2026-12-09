"""Run the static-analysis tools of one review, one after another or a bounded few at a time (R1.7, F3).

The serial form is the baseline and stays the default: ``parallelism`` of 1 runs the tools in order, in this thread,
exactly as the pipeline did before this module existed. A larger value runs up to that many tools at once. Both forms
return the results in the order the tool ids were given, so everything that reads them (the committed rows, the digest
a resumed attempt checks, the report) sees the same input whichever form ran. ``tests/test_static_run.py`` and
``tests/test_static_parallel_parity.py`` hold that to account.

Rules the parallel form keeps:

* The bound is a hard cap on concurrent tools. Each tool is its own sandboxed process with its own memory, process
  and wall-clock limits, so ``parallelism`` tools use up to that many times the memory of one. Size it to the host.
* The first real failure, taken in tool order, is the one raised, so a repeat of the same run fails the same way. A
  cancel never hides a failure: when one tool fails, the others stop at their next poll and report a cancel, so the
  first failure in tool order can be a cancel the real failure caused. The real failure wins; a cancel is raised only
  when every failure is one, which is what a stop asked for by the owner looks like. The other tools are waited for:
  nothing keeps running after this function returns or raises.
* A cancel reaches every running tool through ``stop_requested``, as it does for one.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor

from tracex.deterministic.dispatch.failure import ToolCancelled

MAX_PARALLELISM = 8


def bounded(value: int) -> int:
    """A configured value forced into 1..MAX_PARALLELISM: below 1 is the serial baseline, above the cap is the cap."""
    return max(1, min(int(value), MAX_PARALLELISM))


def run_tools[T](tool_ids: Sequence[str], run_one: Callable[[str, Callable[[], bool]], T], stop_requested: Callable[[], bool],
              parallelism: int = 1) -> list[T]:
    """Run ``run_one(tool_id, stop_requested)`` for every tool and return the results in ``tool_ids`` order."""
    workers = min(bounded(parallelism), len(tool_ids))
    if workers <= 1:
        return [run_one(tool_id, stop_requested) for tool_id in tool_ids]
    failed = threading.Event()

    def stop() -> bool:
        return failed.is_set() or stop_requested()

    def guarded(tool_id: str) -> T:
        try:
            return run_one(tool_id, stop)
        except BaseException:
            failed.set()  # the siblings stop at their next poll instead of running to their own wall clock
            raise

    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="tx-tool") as pool:
        futures = [pool.submit(guarded, tool_id) for tool_id in tool_ids]
        outcomes: list[tuple[T | None, BaseException | None]] = []
        for future in futures:
            try:
                outcomes.append((future.result(), None))
            except BaseException as exc:  # noqa: BLE001 - re-raised below, in tool order
                outcomes.append((None, exc))
    failures = [failure for _, failure in outcomes if failure is not None]
    if failures:
        # A sibling's failure sets `failed`, and every other tool then stops at its next poll and reports a cancel. So
        # the first failure in tool order can be a cancel the real failure caused, and raising that would report a
        # genuine failure as a cancelled run. The real failure wins; a cancel is the answer only when nothing else
        # failed, which is what a stop asked for by the owner looks like.
        real = next((failure for failure in failures if not isinstance(failure, ToolCancelled)), None)
        raise real if real is not None else failures[0]
    return [result for result, _ in outcomes]  # type: ignore[misc]
