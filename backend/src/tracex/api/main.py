"""ASGI entrypoint: ``uvicorn --factory tracex.api.main:create``."""

from __future__ import annotations

from fastapi import FastAPI

from tracex.api.app import create_app
from tracex.core.limits import load_limits
from tracex.core.settings import get_settings
from tracex.infrastructure.database.session import make_engine
from tracex.infrastructure.observability.logging import configure_logging, install_safe_excepthooks


def create() -> FastAPI:
    install_safe_excepthooks()  # a crash before logging is configured must not print an unscrubbed traceback
    settings = get_settings()
    configure_logging(settings.log_level)  # before anything can log: redaction must cover the first line too
    return create_app(make_engine(settings.database_url), settings, load_limits())
