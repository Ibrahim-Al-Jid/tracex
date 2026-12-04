"""One alert check, for a scheduler or a person: ``python -m tracex.worker.alerts``.

Exit code 0 when both conditions are clear, 1 when either is firing (queue age over ``queue_age_alert_seconds``, a
leased job whose heartbeat is older than ``heartbeat_stale_seconds``). Each firing alert is one JSON line on stdout.
It reads the ``jobs`` table only, so it works whether or not the API or a worker is up.
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime

from tracex.core.limits import load_limits
from tracex.core.settings import get_settings
from tracex.infrastructure.database.session import make_engine
from tracex.infrastructure.observability.health import queue_alerts


def main() -> int:
    settings = get_settings()
    engine = make_engine(settings.database_url, statement_timeout_ms=settings.statement_timeout_ms,
                         idle_in_transaction_timeout_ms=settings.idle_in_transaction_timeout_ms)
    with engine.connect() as conn:
        firing = queue_alerts(conn, datetime.now(UTC), load_limits())
    for a in firing:
        print(json.dumps({"alert": a.name, "value_seconds": round(a.value_seconds, 1),
                          "threshold_seconds": a.threshold_seconds, "detail": a.detail}))
    return 1 if firing else 0


if __name__ == "__main__":
    sys.exit(main())
