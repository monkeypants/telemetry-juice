"""What an HTTP server's metrics carry, and so what a process holds.

The SDK keeps one sum for each set of attributes it has seen until the
process ends. If a request's path is one of them, every path a scanner
asks for is a sum the process keeps and sends each minute. These tests ask
an instrumented application for a thousand paths it does not serve and
count what it holds before and after.

Each runs in a clean interpreter: the instrumentation reads its choice of
conventions once per process, and the test session's has already been made.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from typing import Any

import pytest

from telemetry_juice import use_stable_http_conventions

# What the probe does after the app is built: one request for a route it
# serves and one for a path it does not, then a thousand more such paths.
_ASK = """
import json
from opentelemetry import metrics
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader

def held():
    out = {}
    for rm in reader.get_metrics_data().resource_metrics:
        for sm in rm.scope_metrics:
            for m in sm.metrics:
                out[m.name] = [dict(p.attributes) for p in m.data.data_points]
    return out

get("/items/1")
get("/nowhere/0")
before = held()
for i in range(1, 1001):
    get(f"/nowhere/{i}")
print(json.dumps({"before": before, "after": held()}))
"""

_FASTAPI = """
from fastapi import FastAPI
from fastapi.testclient import TestClient
from opentelemetry import metrics
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from telemetry_juice import TelemetryConfig, configure
from telemetry_juice.integrations.asgi import instrument_fastapi

configure(TelemetryConfig(service_name="probe"))
reader = InMemoryMetricReader()
metrics.set_meter_provider(MeterProvider(metric_readers=[reader]))
app = FastAPI()

@app.get("/items/{item_id}")
def item(item_id: int) -> dict[str, int]:
    return {"id": item_id}

instrument_fastapi(app)
get = TestClient(app).get
"""

_DJANGO = """
import logging
import django
from django.conf import settings
from django.http import HttpResponse
from django.urls import path
from opentelemetry import metrics
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from telemetry_juice import TelemetryConfig, configure
from telemetry_juice.integrations.clients import instrument_django

settings.configure(
    ALLOWED_HOSTS=["*"], ROOT_URLCONF=__name__, MIDDLEWARE=[], SECRET_KEY="x"
)
urlpatterns = [path("items/<int:item_id>", lambda r, item_id: HttpResponse("ok"))]
configure(TelemetryConfig(service_name="probe"))
reader = InMemoryMetricReader()
metrics.set_meter_provider(MeterProvider(metric_readers=[reader]))
instrument_django()
django.setup()
logging.disable(logging.WARNING)
from django.test import Client
client = Client()

def get(path):
    # gunicorn puts the path as asked in RAW_URI, and the WSGI
    # instrumentation takes http.target from it. The test client does not.
    return client.get(path, RAW_URI=path)
"""

# Attributes that are a request's path, or hold it.
_PATHS = {"http.target", "url.path", "url.full", "http.url", "url.query"}


def _probe(app: str) -> dict[str, Any]:
    env = {k: v for k, v in os.environ.items() if k != "OTEL_SEMCONV_STABILITY_OPT_IN"}
    env.pop("OTEL_EXPORTER_OTLP_ENDPOINT", None)
    result = subprocess.run(
        [sys.executable, "-c", app + _ASK],
        capture_output=True,
        text=True,
        env=env,
        timeout=300,
    )
    assert result.returncode == 0, result.stderr[-2000:]
    held: dict[str, Any] = json.loads(result.stdout.strip().splitlines()[-1])
    return held


@pytest.mark.parametrize(
    ("app", "route"),
    [(_FASTAPI, "/items/{item_id}"), (_DJANGO, "items/<int:item_id>")],
    ids=["fastapi", "django"],
)
def test_unserved_paths_add_nothing_the_process_holds(app: str, route: str) -> None:
    held = _probe(app)
    before, after = held["before"], held["after"]

    assert "http.server.request.duration" in after
    assert {name: len(points) for name, points in after.items()} == {
        name: len(points) for name, points in before.items()
    }
    for points in after.values():
        for attributes in points:
            assert not _PATHS & set(attributes)
    routes = {a.get("http.route") for a in after["http.server.request.duration"]}
    assert route in routes


class TestTheChoiceOfConventions:
    """What is added to the environment's own choice, and what is left."""

    def test_it_asks_for_the_current_conventions(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("OTEL_SEMCONV_STABILITY_OPT_IN", raising=False)
        use_stable_http_conventions()
        assert os.environ["OTEL_SEMCONV_STABILITY_OPT_IN"] == "http"

    def test_it_keeps_what_was_asked_for_other_signals(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("OTEL_SEMCONV_STABILITY_OPT_IN", "database/dup")
        use_stable_http_conventions()
        assert os.environ["OTEL_SEMCONV_STABILITY_OPT_IN"] == "database/dup,http"

    @pytest.mark.parametrize("asked", ["http", "http/dup", "database, http/dup"])
    def test_it_leaves_a_choice_already_made_for_http(
        self, monkeypatch: pytest.MonkeyPatch, asked: str
    ) -> None:
        monkeypatch.setenv("OTEL_SEMCONV_STABILITY_OPT_IN", asked)
        use_stable_http_conventions()
        assert os.environ["OTEL_SEMCONV_STABILITY_OPT_IN"] == asked
