"""Liveness and readiness probes. Each answers from this process only: no remote call, no scan, no secret."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import Engine

from tracex.infrastructure.observability import health as health_mod


def register(app: FastAPI, engine: Engine) -> None:
    @app.get("/v1/health")
    def health() -> dict[str, str]:
        return health_mod.liveness()  # kept for existing probes; same as /v1/health/live

    @app.get("/v1/health/live")
    def health_live() -> dict[str, str]:
        return health_mod.liveness()

    @app.get("/v1/health/ready")
    def health_ready() -> JSONResponse:
        if health_mod.readiness(engine):
            return JSONResponse(status_code=200, content={"status": "ready"})
        return JSONResponse(status_code=503, content={"status": "not_ready"})
