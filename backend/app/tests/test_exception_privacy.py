from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.exceptions import register_exception_handlers


def test_unexpected_error_response_does_not_expose_exception_text(caplog) -> None:
    app = FastAPI()
    register_exception_handlers(app)

    @app.get("/failure")
    async def failure():
        raise RuntimeError("SYNTHETIC-SECRET-ERROR-MARKER")

    response = TestClient(app, raise_server_exceptions=False).get("/failure")

    assert response.status_code == 500
    assert "SYNTHETIC-SECRET-ERROR-MARKER" not in response.text
    assert response.json()["error"] == "internal_server_error"
    assert response.json()["request_id"]
    assert "RuntimeError" in caplog.text
    assert "SYNTHETIC-SECRET-ERROR-MARKER" not in caplog.text
