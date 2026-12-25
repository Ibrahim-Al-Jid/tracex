"""Provisional limits, loaded from the single source ``configs/limits.json``.

Every value here is read by something: a limit in a validated schema reads as enforced, so a declared value that
nothing reads is a claim the tree does not keep. Three did nothing and were removed rather than left to look enforced
(IMP-17): ``openapi_or_policy_bytes``, ``observations_max_bytes`` and ``observations_max_records``. The intake that
would read them was not built then; it is built now (E1.3), so the two are back and the observation import reads them.
``observations_max_request_bytes`` arrives with them: the raw entry cap that route's body needs at the envelope, which
the configuration did not carry, and which must not be the content ceiling under another name.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field


class Limits(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    comment: str | None = Field(default=None, alias="_comment")
    # Names the values below that are declared and validated but not read anywhere yet (ADR-016).
    unenforced: str | None = Field(default=None, alias="_unenforced")
    version: str
    zip_max_compressed_bytes: int = Field(gt=0)
    zip_max_expanded_bytes: int = Field(gt=0)
    zip_max_entries: int = Field(gt=0)
    zip_max_compression_ratio: int = Field(gt=0)
    model_eligible_file_bytes: int = Field(gt=0)
    active_reviews_per_account: int = Field(gt=0)
    analyzer_tasks_per_review: int = Field(gt=0)
    model_calls_per_review: int = Field(gt=0)
    total_tokens_per_review: int = Field(gt=0)
    review_wall_seconds: int = Field(gt=0)
    analyzer_timeout_seconds: int = Field(gt=0)
    analyzer_memory_bytes: int = Field(gt=0)
    analyzer_max_processes: int = Field(gt=0)
    analyzer_max_output_bytes: int = Field(gt=0)
    code_index_max_file_bytes: int = Field(gt=0)
    analyzer_scratch_bytes: int = Field(gt=0)
    temp_upload_ttl_seconds: int = Field(gt=0)
    idempotency_record_ttl_seconds: int = Field(gt=0)
    project_purge_grace_seconds: int = Field(ge=0)
    raw_diagnostic_ttl_seconds: int = Field(gt=0)
    dead_session_grace_seconds: int = Field(gt=0)
    export_retention_days: int = Field(gt=0)
    verification_history_per_connection: int = Field(gt=0)
    audit_retention_days: int = Field(gt=0)
    lease_seconds: int = Field(gt=0)
    heartbeat_stale_seconds: int = Field(gt=0)
    queue_age_alert_seconds: int = Field(gt=0)
    page_size_default: int = Field(gt=0)
    page_size_max: int = Field(gt=0)
    max_json_body_bytes: int = Field(gt=0)
    observations_max_bytes: int = Field(gt=0)
    observations_max_records: int = Field(gt=0)
    observations_max_request_bytes: int = Field(gt=0)
    openapi_or_policy_bytes: int = Field(gt=0)
    # The policy review's own budget (P6.3): a per-declaration share and a per-review ceiling, separate from the
    # specialist pool and the reviewer's third. Nothing here defaults them: a review that cannot read a value it
    # plans against has a configuration fault, not a smaller budget.
    policy_review_calls_per_declaration: int = Field(gt=0)
    policy_review_tokens_per_declaration: int = Field(gt=0)
    policy_review_calls_per_review: int = Field(gt=0)
    policy_review_tokens_per_review: int = Field(gt=0)


def repo_root() -> Path:
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "configs" / "limits.json").is_file():
            return parent
    raise FileNotFoundError("configs/limits.json not found above " + str(here))


@lru_cache(maxsize=1)
def load_limits(path: str | None = None) -> Limits:
    target = Path(path) if path else repo_root() / "configs" / "limits.json"
    return Limits.model_validate(json.loads(target.read_text(encoding="utf-8")))
