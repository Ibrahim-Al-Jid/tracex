"""The object store the application is configured with: one construction path for the API, the worker and the tests.

The local store is the only backend there is. It is the only one the application constructs, it is what the API, the
worker and the maintenance pass all get, and there is no setting that selects another: the project runs locally, on the
machine that owns the files (ADR-056).
"""

from __future__ import annotations

from tracex.core.settings import Settings
from tracex.infrastructure.storage.objects import LocalObjectStore, ObjectStore


def build_store(settings: Settings) -> ObjectStore:
    return LocalObjectStore(settings.object_store_dir)
