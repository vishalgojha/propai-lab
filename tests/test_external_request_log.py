"""The external access log must carry a duration for every external request."""
import logging

from fastapi import FastAPI
from fastapi.testclient import TestClient

from services.request_log import ExternalRequestLogMiddleware


def _app():
    app = FastAPI()
    app.add_middleware(ExternalRequestLogMiddleware)

    @app.get("/api/external/v1/thing")
    async def thing():
        return {"ok": True}

    @app.get("/api/external/v1/boom")
    async def boom():
        raise RuntimeError("kaboom")

    @app.get("/api/other/thing")
    async def other():
        return {"ok": True}

    return app


def _external_lines(caplog):
    return [r.getMessage() for r in caplog.records if r.name == "external_request"]


def test_external_request_logs_method_path_status_and_duration(caplog):
    caplog.set_level(logging.INFO, logger="external_request")
    client = TestClient(_app())
    response = client.get("/api/external/v1/thing")
    assert response.status_code == 200
    lines = _external_lines(caplog)
    assert len(lines) == 1
    line = lines[0]
    assert "GET /api/external/v1/thing" in line
    assert "status=200" in line
    assert "duration_ms=" in line
    duration = int(line.split("duration_ms=")[1].split()[0])
    assert duration >= 0


def test_query_string_is_not_logged(caplog):
    caplog.set_level(logging.INFO, logger="external_request")
    client = TestClient(_app())
    client.get("/api/external/v1/thing?q=powai%20office")
    line = _external_lines(caplog)[0]
    assert "powai" not in line
    assert "?" not in line


def test_non_external_paths_are_not_logged(caplog):
    caplog.set_level(logging.INFO, logger="external_request")
    client = TestClient(_app())
    client.get("/api/other/thing")
    assert _external_lines(caplog) == []


def test_failed_request_still_carries_a_duration(caplog):
    caplog.set_level(logging.INFO, logger="external_request")
    client = TestClient(_app(), raise_server_exceptions=False)
    response = client.get("/api/external/v1/boom")
    assert response.status_code == 500
    lines = _external_lines(caplog)
    assert len(lines) == 1
    assert "status=500" in lines[0]
    assert "duration_ms=" in lines[0]
