"""FastAPI / Starlette instrumentation. Requires the ``fastapi`` extra."""

from __future__ import annotations

from typing import Any


def instrument_fastapi(app: Any, **kwargs: Any) -> None:
    """Auto-instrument a FastAPI app.

    Creates a server span per request with method, route and status, and
    metrics that carry the route and not the path (see
    :func:`~telemetry_juice.setup.use_stable_http_conventions`). Call
    after :func:`~telemetry_juice.setup.configure`; harmless when
    telemetry is disabled, since the spans go to the no-op provider.

    Args:
        app: The FastAPI application.
        **kwargs: Passed through, e.g. ``excluded_urls="/health,/ready"``
            to keep healthcheck spans out of the shared trace store.
    """
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

    from ..setup import use_stable_http_conventions

    use_stable_http_conventions()
    FastAPIInstrumentor.instrument_app(app, **kwargs)
