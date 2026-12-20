"""Cross-process operating figures read from the tables the pipeline already writes (F2).

The in-process counters in ``metrics`` only see their own process, and the API, the worker and the maintenance pass
are three. These queries read what the worker persisted, so one command answers for all of them:

* stage timings: p50 and p95 seconds of finished ``stage_runs``, per stage and outcome;
* analyzer time: p50 and p95 ``resource_usage.elapsed_ms`` per task;
* provider wait, tokens and cost: p50 and p95 ``model_usage.duration_ms`` per provider and model, with the tokens
  charged and the cost recorded (cost is null until the model catalogue carries prices, and is reported as null);
* queue: the age of the oldest queued job and the number of queued and leased jobs now;
* tool cache: hits, misses and hit rate per tool, from the ``cache_hit:`` and ``cache_miss:`` rows a review writes when the
  cache is on (all zero rows, so an empty list, while it is off).

* time to first usable result: seconds from the scan being requested (``review_runs.created_at``, so queue wait counts)
  to its report stage completing, for runs that published a report (completed or partial).

Only counts, durations, tokens, cost and the ids already in the tables' own vocabulary are returned: no project,
account or run identifier, no file name, no prompt.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Connection, text

_STAGES = """
SELECT stage_id, state, count(*) AS n,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch FROM ended_at - started_at)) AS p50,
       percentile_cont(0.95) WITHIN GROUP (ORDER BY extract(epoch FROM ended_at - started_at)) AS p95
FROM stage_runs WHERE started_at IS NOT NULL AND ended_at IS NOT NULL AND ended_at >= :since
GROUP BY stage_id, state ORDER BY stage_id, state
"""
_ANALYZERS = """
SELECT task_id, count(*) AS n, sum(tool_calls) AS tool_calls,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY elapsed_ms) AS p50_ms,
       percentile_cont(0.95) WITHIN GROUP (ORDER BY elapsed_ms) AS p95_ms
FROM resource_usage WHERE created_at >= :since AND task_id NOT LIKE 'cache\\_%' GROUP BY task_id ORDER BY task_id
"""
_CACHE = """
SELECT split_part(task_id, chr(58), 2) AS tool,
       count(*) FILTER (WHERE task_id LIKE 'cache\\_hit:%') AS hits,
       count(*) FILTER (WHERE task_id LIKE 'cache\\_miss:%') AS misses
FROM resource_usage WHERE created_at >= :since AND task_id LIKE 'cache\\_%' GROUP BY 1 ORDER BY 1
"""
_FIRST_RESULT = """
SELECT count(*) AS n,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch FROM s.ended_at - r.created_at)) AS p50,
       percentile_cont(0.95) WITHIN GROUP (ORDER BY extract(epoch FROM s.ended_at - r.created_at)) AS p95
FROM review_runs r JOIN stage_runs s ON s.project_id = r.project_id AND s.run_id = r.id
WHERE s.stage_id = :stage AND s.state = 'completed' AND s.ended_at IS NOT NULL AND s.ended_at >= :since
  AND r.state IN ('completed', 'partial')
"""
_MODELS = """
SELECT provider, COALESCE(model, '') AS model, status, count(*) AS n,
       sum(tokens_in) AS tokens_in, sum(tokens_out) AS tokens_out, sum(charged_tokens) AS charged_tokens,
       sum(cost) AS cost,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY duration_ms) AS p50_ms,
       percentile_cont(0.95) WITHIN GROUP (ORDER BY duration_ms) AS p95_ms
FROM model_usage WHERE created_at >= :since GROUP BY provider, model, status ORDER BY provider, model, status
"""
_QUEUE = """
SELECT count(*) FILTER (WHERE state = 'queued') AS queued, count(*) FILTER (WHERE state = 'leased') AS leased,
       min(created_at) FILTER (WHERE state = 'queued') AS oldest_queued
FROM jobs
"""


def _num(v: Any) -> float | None:
    return None if v is None else round(float(v), 3)


def collect(conn: Connection, now: datetime, window: timedelta = timedelta(hours=24), *,
            first_result_stage: str) -> dict[str, Any]:
    """The operating report. ``first_result_stage`` is the stage whose completion ends "time to first usable result".

    The caller names it (the worker passes the report stage from ``modules.reviews.stages``) because this module sits in
    the infrastructure layer and does not import the review modules that own the stage vocabulary.
    """
    since = now - window
    q = conn.execute(text(_QUEUE)).one()
    first = conn.execute(text(_FIRST_RESULT), {"since": since, "stage": first_result_stage}).one()
    return {
        "window_seconds": int(window.total_seconds()),
        "queue": {
            "queued": int(q.queued), "leased": int(q.leased),
            "oldest_queued_age_seconds": None if q.oldest_queued is None else round((now - q.oldest_queued).total_seconds(), 1),
        },
        "stages": [
            {"stage": r.stage_id, "state": r.state, "count": int(r.n), "p50_seconds": _num(r.p50), "p95_seconds": _num(r.p95)}
            for r in conn.execute(text(_STAGES), {"since": since})
        ],
        "analyzers": [
            {"task": r.task_id, "count": int(r.n), "tool_calls": int(r.tool_calls or 0),
             "p50_ms": _num(r.p50_ms), "p95_ms": _num(r.p95_ms)}
            for r in conn.execute(text(_ANALYZERS), {"since": since})
        ],
        "cache": [
            {"tool": r.tool, "hits": int(r.hits), "misses": int(r.misses),
             "hit_rate": round(int(r.hits) / (int(r.hits) + int(r.misses)), 3)}
            for r in conn.execute(text(_CACHE), {"since": since})
        ],
        "models": [
            {"provider": r.provider, "model": r.model, "status": r.status, "count": int(r.n),
             "tokens_in": int(r.tokens_in), "tokens_out": int(r.tokens_out), "charged_tokens": int(r.charged_tokens),
             "cost": _num(r.cost), "p50_provider_wait_ms": _num(r.p50_ms), "p95_provider_wait_ms": _num(r.p95_ms)}
            for r in conn.execute(text(_MODELS), {"since": since})
        ],
        "time_to_first_usable_result": {"count": int(first.n), "p50_seconds": _num(first.p50), "p95_seconds": _num(first.p95)},
        "not_measured": [],
    }
