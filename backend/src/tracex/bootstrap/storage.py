"""The object store the application is configured with: one construction path for the API, the worker and the tests.

The local store is the only backend wired in. ``S3ObjectStore`` is implemented and held to the same contract by its
own tests, and switching a deployment to it is O4 in Phase 6 (``docs/gaps.md``): until that is approved, nothing here
chooses it, and nothing silently falls back to the local store when a bucket is configured.
"""

from __future__ import annotations

from tracex.core.settings import Settings
from tracex.infrastructure.storage.objects import LocalObjectStore, ObjectStore


def build_store(settings: Settings) -> ObjectStore:
    return LocalObjectStore(settings.object_store_dir)
