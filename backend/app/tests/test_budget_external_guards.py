import asyncio
import time

import pytest

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import map_routes, weather
from app.core.config import Settings
from app.core.deps import get_app_settings
from app.schemas.itinerary import TourSnapshotV2
from app.services.itinerary.intent import IntentUnavailable, ItineraryIntentService
from app.services.provider_budget import ProviderBudget, provider_budget_scope


def test_budget_mode_blocks_uncached_weather_and_map_http(monkeypatch):
    app = FastAPI()
    app.include_router(weather.router, prefix="/weather")
    app.include_router(map_routes.router, prefix="/map")
    settings = Settings(provider_budget_enabled=True, qweather_api_key="test-key", amap_web_service_key="test-key")
    app.dependency_overrides[get_app_settings] = lambda: settings
    monkeypatch.setattr(weather, "_CACHE", {})
    monkeypatch.setattr(map_routes, "_CACHE", {})

    def forbidden(*args, **kwargs):
        raise AssertionError("unexpected external client")

    monkeypatch.setattr(weather.httpx, "AsyncClient", forbidden)
    client = TestClient(app)
    weather_response = client.get("/weather/current")
    map_response = client.post("/map/walking-route", json={"poi_ids": ["B01FE00DQ6", "B01FE199JX"]})
    assert weather_response.status_code == map_response.status_code == 200
    assert weather_response.json()["reason"] == "budget_generation_disabled"
    assert map_response.json() == {"available": False, "reason": "budget_generation_disabled"}


def test_budget_mode_can_return_existing_weather_and_map_cache(monkeypatch):
    app = FastAPI()
    app.include_router(weather.router, prefix="/weather")
    app.include_router(map_routes.router, prefix="/map")
    settings = Settings(provider_budget_enabled=True, qweather_api_key="test-key", amap_web_service_key="test-key")
    app.dependency_overrides[get_app_settings] = lambda: settings
    coords = f"{settings.qweather_default_lat:.4f},{settings.qweather_default_lon:.4f}"
    ids = ("B01FE00DQ6", "B01FE199JX")
    monkeypatch.setattr(weather, "_CACHE", {coords: (int(time.time()), {"cached": "weather"})})
    monkeypatch.setattr(map_routes, "_CACHE", {ids: (time.monotonic(), {"cached": "map"})})
    client = TestClient(app)
    assert client.get("/weather/current").json() == {"cached": "weather"}
    assert client.post("/map/walking-route", json={"poi_ids": list(ids)}).json() == {"cached": "map"}


def test_enabled_scope_blocks_uncounted_outbound_without_settings_flag(monkeypatch):
    settings = Settings(qweather_api_key="test-key", amap_web_service_key="test-key")
    monkeypatch.setattr(weather, "_CACHE", {})
    monkeypatch.setattr(map_routes, "_CACHE", {})

    def forbidden(*args, **kwargs):
        pytest.fail("unexpected outbound client")

    monkeypatch.setattr(weather.httpx, "AsyncClient", forbidden)

    async def run():
        with provider_budget_scope(ProviderBudget(enabled=True)):
            result = await weather.get_current_weather(lat=31.4, lon=120.1, settings=settings)
            assert result["reason"] == "budget_generation_disabled"
            route = await map_routes.get_walking_route(
                map_routes.WalkingRouteRequest(poi_ids=["B01FE00DQ6", "B01FE199JX"]), settings
            )
            assert route["reason"] == "budget_generation_disabled"
            with pytest.raises(IntentUnavailable):
                await ItineraryIntentService().propose("修改行程", TourSnapshotV2(), None, settings)

    asyncio.run(run())
