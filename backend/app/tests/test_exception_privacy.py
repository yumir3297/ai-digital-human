import logging
import asyncio
import socket
import threading
import time
from contextlib import closing

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.exceptions import register_exception_handlers
from app.api.knowledge_publications import _to_read
from types import SimpleNamespace
import uvicorn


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


def test_publication_item_error_uses_same_allowlist():
    from app.models.knowledge_workspace import PublicationItem
    from app.services.knowledge.publication import _to_publication_item

    marker = "SYNTHETIC-ITEM-SECRET"
    orm_item = PublicationItem(
        id="synthetic-item", job_id="synthetic-job", knowledge_entry_id=7,
        revision_id="synthetic-revision", expected_lock_version=1, state="failed", error=marker,
    )
    projection = _to_publication_item(orm_item)
    assert projection.error == "Publication failed due to an internal error."
    assert orm_item.error == marker  # projection must not dirty or rewrite legacy ORM state


def test_publication_rag_error_code_mapping_keeps_product_messages():
    from app.services.knowledge.publication import safe_publication_error

    assert safe_publication_error("RAG publication superseded.") == "RAG publication superseded."
    assert safe_publication_error("RAG generation changed during write.") == "RAG generation changed during write."
    assert safe_publication_error("RAG publication superseded.", error_code="rag_generation_conflict") == "RAG publication superseded."
    assert safe_publication_error("RAG generation changed during write.", error_code="rag_generation_conflict") == "RAG generation changed during write."
    assert safe_publication_error("untrusted message", error_code="rag_generation_conflict") == "Publication failed due to an internal error."


def test_uvicorn_redacts_before_headers_and_truncates_after_headers(caplog):
    marker = "SYNTHETIC-Uvicorn-SECRET"
    app = FastAPI()
    register_exception_handlers(app)

    @app.get("/before")
    async def before():
        raise RuntimeError(marker)

    @app.get("/after")
    async def after():
        async def body():
            yield b"prefix\n"
            raise RuntimeError(marker)
        from fastapi.responses import StreamingResponse
        return StreamingResponse(body(), media_type="text/plain")

    with closing(socket.socket()) as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error", lifespan="off")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 5
        while not server.started and time.monotonic() < deadline:
            time.sleep(0.01)
        with closing(socket.create_connection(("127.0.0.1", port), timeout=3)) as client:
            client.sendall(b"GET /before HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n")
            before_response = b""
            while chunk := client.recv(4096):
                before_response += chunk
        assert b"500 Internal Server Error" in before_response
        assert b"internal_server_error" in before_response
        with closing(socket.create_connection(("127.0.0.1", port), timeout=3)) as client:
            client.sendall(b"GET /after HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n")
            after_response = b""
            while chunk := client.recv(4096):
                after_response += chunk
        assert b"200 OK" in after_response and b"prefix" in after_response
        assert marker.encode() not in before_response + after_response
    finally:
        server.should_exit = True
        thread.join(timeout=5)
    assert marker not in caplog.text
    assert not any(record.exc_info for record in caplog.records)
