"""OpenTelemetry spans for stage timings. No exporter is configured in the foundation (no-op SDK)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from opentelemetry import trace

_tracer = trace.get_tracer("tracex")


@contextmanager
def span(name: str, **attributes: str | int | float | bool) -> Iterator[None]:
    with _tracer.start_as_current_span(name) as s:
        for k, v in attributes.items():
            s.set_attribute(k, v)
        yield
