"""Liveness and readiness probes. Each answers from this process only: no remote call, no scan, no secret."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import Engine

from tracex.infrastructure.observability import health as health_mod


class ProbeOut(BaseModel):
    """What a probe reads: one field, and no part of the API's error shape.

    A probe is a machine asking whether it may send traffic, and it reads `status`. Dressing a 503 in the error body
    would describe an answer the probe never parses (TX-028).
    """

    status: str = Field(description="`ready` when every dependency answered, `not_ready` when one did not.")
    reason: str | None = Field(
        default=None,
        description="Why the probe is not ready, in words a person can act on. Absent when `status` is `ready`.")


def register(app: FastAPI, engine: Engine) -> None:
    @app.get("/v1/health")
    def health() -> dict[str, str]:
        return health_mod.liveness()  # kept for existing probes; same as /v1/health/live

    @app.get("/v1/health/live")
    def health_live() -> dict[str, str]:
        return health_mod.liveness()

    @app.get("/v1/health/ready", responses={
        200: {"model": ProbeOut, "description": "Ready to serve: every dependency answered."},
        503: {"model": ProbeOut, "description": "Not ready. The probe answers this status with its own body, not with "
                                                "the API's error shape."},
    })
    def health_ready() -> JSONResponse:
        reason = health_mod.readiness(engine)
        if reason is None:
            return JSONResponse(status_code=200, content={"status": "ready"})
        return JSONResponse(status_code=503, content={"status": "not_ready", "reason": reason})
