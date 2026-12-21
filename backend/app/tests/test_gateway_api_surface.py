from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi import APIRoute, FastAPI
from fastapi.routing import Mount

from app.api.auth import require_admin_token
from main import app


ROOT = Path(__file__).resolve().parents[3]
SURFACE = ROOT / "deploy" / "api-surface.json"


def _api_routes(application: FastAPI) -> set[tuple[str, str]]:
    routes: set[tuple[str, str]] = set()
    for route in application.routes:
        path = getattr(route, "path", "")
        if not path.startswith("/api"):
            continue
        if not isinstance(route, APIRoute):
            raise AssertionError(f"Non-APIRoute registered below /api: {path}")
        routes.update((method, route.path) for method in (route.methods or set()))
    return routes


def test_registered_api_routes_match_gateway_surface() -> None:
    expected = {
        (route["method"], route["path"])
        for route in json.loads(SURFACE.read_text(encoding="utf-8"))["routes"]
    }
    assert _api_routes(app) == expected


def test_api_mount_is_rejected_explicitly() -> None:
    application = FastAPI()
    application.mount("/api/opaque", Mount("/", app=FastAPI()))

    with pytest.raises(AssertionError, match="Non-APIRoute registered below /api"):
        _api_routes(application)


def test_evolution_surface_is_admin_only_and_uses_admin_token_dependency() -> None:
    routes = json.loads(SURFACE.read_text(encoding="utf-8"))["routes"]
    evolution = [route for route in routes if route["path"].startswith("/api/evolution/")]
    assert evolution
    assert all(route["boundary"] == "admin-token" and route["sites"] == ["admin"] for route in evolution)

    evolution_routes = [route for route in app.routes if isinstance(route, APIRoute)
                        and route.path.startswith("/api/evolution/")]
    assert evolution_routes
    assert all(any(dependency.call is require_admin_token for dependency in route.dependant.dependencies)
               for route in evolution_routes)


def test_guide_loop_routes_are_admin_only_and_admin_token_protected() -> None:
    routes = json.loads(SURFACE.read_text(encoding="utf-8"))["routes"]
    guide_loop = [route for route in routes if route["path"].startswith("/api/admin/guide-loop/")]
    assert guide_loop
    assert all(route["boundary"] == "admin-token" and route["sites"] == ["admin"] for route in guide_loop)

    guide_loop_routes = [route for route in app.routes if isinstance(route, APIRoute)
                         and route.path.startswith("/api/admin/guide-loop/")]
    assert guide_loop_routes
    assert all(any(dependency.call is require_admin_token for dependency in route.dependant.dependencies)
               for route in guide_loop_routes)

