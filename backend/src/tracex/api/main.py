"""ASGI entrypoint: ``uvicorn --factory tracex.api.main:create``."""

from __future__ import annotations

from fastapi import FastAPI

from tracex.api.app import create_app
from tracex.core.limits import load_limits
from tracex.core.settings import get_settings
from tracex.infrastructure.database.session import make_engine


def create() -> FastAPI:
    settings = get_settings()
    return create_app(make_engine(settings.database_url), settings, load_limits())
