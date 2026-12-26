"""Paired checks of the real CASS decision route with fixed, synthetic weather."""

import asyncio
import json
import platform
import subprocess
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from unittest.mock import patch

from app.api import guide_context
from app.core.config import Settings
from app.schemas.guide_context import GuideDecisionRequest


NOW = datetime(2026, 11, 7, 2, tzinfo=UTC)
RAIN = {
    "source": "和风天气 QWeather",
    "fetched_at": NOW.isoformat(),
    "status": "available",
    "weather": {"iconCode": "305", "description": "小雨", "obsTime": NOW.isoformat()},
}
ALERT = {
    "id": "synthetic-orange",
    "severity": "Severe",
    "status": "active",
    "effectiveTime": (NOW - timedelta(minutes=5)).isoformat(),
    "expireTime": (NOW + timedelta(minutes=2)).isoformat(),
}


class FixedClock(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW.astimezone(tz)


def project(result):
    return {
        "action": result["decision"]["action"],
        "mode": result["data_mode"],
        "weather": result["evidence_status"]["weather"],
        "alerts": result["evidence_status"]["alerts"],
        "refs": [{"type": ref["type"], "time_fields": sorted(set(ref) & {"observed_at", "fetched_at"})}
                 for ref in result["evidence_refs"]],
        "adaptation": bool(result["weather_adaptation"]),
        "safety": len(result["safety_events"]),
    }


def worklist():
    standard = {"action": "full_narration", "mode": "partial", "weather": "unknown",
                "alerts": "none_verified", "refs": [], "adaptation": False, "safety": 0}
    rain = {**standard, "mode": "live", "weather": "available", "adaptation": True,
            "refs": [{"type": "weather_snapshot", "time_fields": ["observed_at"]}]}
    alert_only = {**RAIN, "weather": None, "alert": {"items": [ALERT]}}
    return [
        ("normal-31", 31, False, True, None, standard),
        ("time-30", 30, False, True, None, {**standard, "action": "short_narration"}),
        ("playback-busy", 31, True, True, None, {**standard, "action": "defer_narration"}),
        ("proactive-off", 31, False, False, None, {**standard, "action": "none"}),
        ("fresh-rain", 31, False, True, RAIN, rain),
        ("untrusted-source", 31, False, True, {**RAIN, "source": "合成未知源"}, standard),
        ("stale-fetch", 31, False, True, {**RAIN, "fetched_at": "2026-11-07T01:44:59Z"}, standard),
        ("stale-observation", 31, False, True,
         {**RAIN, "weather": {**RAIN["weather"], "obsTime": "2026-11-07T01:44:59Z"}}, standard),
        ("future-observation", 31, False, True,
         {**RAIN, "weather": {**RAIN["weather"], "obsTime": "2026-11-07T02:00:01Z"}}, standard),
        ("unavailable", 31, False, True, {**RAIN, "status": "unavailable"}, standard),
        ("active-alert-only", 31, True, True, alert_only,
         {**standard, "action": "none", "mode": "live", "alerts": "verified", "safety": 1,
          "refs": [{"type": "weather_alert", "time_fields": ["fetched_at"]}]}),
        ("cancelled-alert-only", 31, True, True,
         {**alert_only, "alert": {"items": [{**ALERT, "status": "cancelled"}]}},
         {**standard, "action": "defer_narration"}),
        ("expired-alert-only", 31, True, True,
         {**alert_only, "alert": {"items": [{**ALERT, "expireTime": NOW.isoformat()}]}},
         {**standard, "action": "defer_narration"}),
    ]


async def run():
    rows = []
    settings = Settings(cass_enabled=True, cass_demo_enabled=False)
    with patch.object(guide_context, "datetime", FixedClock):
        for case, minutes, busy, proactive, snapshot, expected in worklist():
            request = GuideDecisionRequest(
                preferences={"remaining_minutes": minutes, "proactive_enabled": proactive},
                playback_busy=busy,
            )
            with patch.object(guide_context, "get_current_weather", return_value=snapshot) as weather:
                result = await guide_context.guide_decision(request, settings, session=None)
                weather.assert_awaited_once_with(lat=None, lon=None, settings=settings)
            observed = project(result)
            rows.append({
                "case_id": case,
                "input": {"request": request.model_dump(), "weather": snapshot},
                "expected": expected,
                "observed": observed,
                "result": result,
                "passed": observed == expected,
            })
    return rows


if __name__ == "__main__":
    cases = asyncio.run(run())
    print(json.dumps({
        "source_sha": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "runner_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
        "platform": platform.platform(),
        "python": platform.python_version(),
        "dependencies": {name: version(name) for name in ("fastapi", "pydantic")},
        "fixed_time": NOW.isoformat(),
        "scope": "Route function, actual request schema and policy. Weather fetch and clock are controlled; no HTTP, supplier, browser or GPS.",
        "cases": cases,
    }, ensure_ascii=False, indent=2))
    raise SystemExit(0 if all(case["passed"] for case in cases) else 2)
