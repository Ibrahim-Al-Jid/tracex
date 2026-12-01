"""ASGI entrypoint: ``uvicorn --factory tracex.api.main:create``."""

from __future__ import annotations

from fastapi import FastAPI
from sqlalchemy import create_engine

from tracex.api.app import create_app
from tracex.core.limits import load_limits
from tracex.core.settings import get_settings


def create() -> FastAPI:
    settings = get_settings()
    return create_app(create_engine(settings.database_url, pool_pre_ping=True), settings, load_limits())
