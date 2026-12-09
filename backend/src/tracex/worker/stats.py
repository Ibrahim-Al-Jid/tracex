"""Print the operating figures as JSON: ``python -m tracex.worker.stats [window_hours]`` (default 24)."""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime, timedelta

from tracex.core.settings import get_settings
from tracex.infrastructure.database.session import make_engine
from tracex.infrastructure.observability.stats import collect
from tracex.modules.reviews.stages import REPORT


def main(argv: list[str]) -> int:
    hours = float(argv[1]) if len(argv) > 1 else 24.0
    if not 0 < hours <= 24 * 90:
        print("window_hours must be between 0 and 2160", file=sys.stderr)
        return 2
    settings = get_settings()
    engine = make_engine(settings.database_url, statement_timeout_ms=settings.statement_timeout_ms,
                         idle_in_transaction_timeout_ms=settings.idle_in_transaction_timeout_ms)
    with engine.connect() as conn:
        print(json.dumps(collect(conn, datetime.now(UTC), timedelta(hours=hours), first_result_stage=REPORT), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
