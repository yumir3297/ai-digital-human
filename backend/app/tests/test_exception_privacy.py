import logging

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.exceptions import register_exception_handlers
from app.api.knowledge_publications import _to_read
from types import SimpleNamespace


def test_unexpected_error_response_and_server_log_do_not_expose_exception_text(caplog) -> None:
    app = FastAPI()
    register_exception_handlers(app)

    @app.get("/failure")
    async def failure():
        raise RuntimeError("SYNTHETIC-SECRET-ERROR-MARKER")

    with caplog.at_level(logging.ERROR):
        response = TestClient(app, raise_server_exceptions=False).get("/failure")

    assert response.status_code == 500
    assert "SYNTHETIC-SECRET-ERROR-MARKER" not in response.text
    assert response.json()["error"] == "internal_server_error"
    assert response.json()["request_id"]
    assert "RuntimeError" in caplog.text
    assert "SYNTHETIC-SECRET-ERROR-MARKER" not in caplog.text
    assert not any(record.exc_info for record in caplog.records)


def test_legacy_publication_response_sanitizes_failed_job_but_keeps_queue_and_id():
    marker = "SYNTHETIC-LEGACY-ERROR-MARKER"
    failed = _to_read(SimpleNamespace(id="synthetic-safe-job-id", state="failed", error=marker))
    queued = _to_read(SimpleNamespace(id="synthetic-safe-job-id", state="queued", error=None))
    assert failed.id == "synthetic-safe-job-id"
    assert failed.error == "Publication failed due to an internal error."
    assert marker not in str(failed.model_dump())
    assert queued.state == "queued" and queued.error is None
