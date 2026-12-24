import asyncio
from datetime import UTC, datetime, timedelta

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.api import insights
from app.api.auth import create_admin_token
from app.core.config import Settings
from app.core.deps import get_app_settings, get_db_session
from app.models.chat_log import ChatLog
from app.models.visitor_feedback import VisitorFeedback
from app.services.operations import OperationsReport
from app.tests.async_db import open_test_session


def test_shanghai_windows_feedback_attribution_and_evidence():
    async def scenario():
        engine, db = await open_test_session()
        async with db:
            midnight = datetime(2026, 12, 23, 16, tzinfo=UTC)
            now = midnight + timedelta(hours=12)
            for log_id, session, timestamp, path in (
                (1, "visitor-a", midnight, "faq_exact"),
                (2, "visitor-a", midnight + timedelta(hours=1), "rag_insufficient"),
                (3, "visitor-b", midnight - timedelta(days=2), "rag"),
                (4, "visitor-b", midnight - timedelta(days=29), "faq_fuzzy"),
                (5, "old", midnight - timedelta(days=30), "rag"),
                (6, "ops-demo:seed", midnight, "faq_exact"),
                (7, "future", midnight + timedelta(days=1), "rag"),
            ):
                db.add(ChatLog(id=log_id, session_id=session, raw_query=f"问{log_id}", normalized_query=f"问{log_id}",
                               answer="原回答", hit_level=path, created_at=timestamp,
                               sources='[{"title":"合成资料","revision_id":"v1","snippet":"原文"}]',
                               input_mode="voice" if log_id == 2 else "text",
                               emotion_confidence=0.9 if log_id == 2 else 0,
                               fused_emotion="confused", response_strategy="clarify"))
            await db.flush()
            # Match the precision of an existing row written by the server default.
            await db.execute(text("UPDATE chat_logs SET created_at='2026-12-23 16:00:00' WHERE id=1"))
            for chat_id, session, rating, submitted, demo in (
                (1, "visitor-a", "negative", midnight, False),
                (1, "visitor-a", "positive", midnight + timedelta(minutes=1), False),
                (1, "wrong", "negative", now, False),
                (2, "visitor-a", "positive", now + timedelta(days=1), False),
                (3, "visitor-b", "negative", now, False),
                (6, "ops-demo:seed", "positive", now, True),
                (None, "demo-judge-1", "negative", now, True),
            ):
                db.add(VisitorFeedback(chat_log_id=chat_id, session_id=session, rating=rating,
                                       reason_code="accuracy", created_at=submitted, is_demo=demo))
            await db.commit()
            operations = OperationsReport(db, False, now=now)
            today = await operations.build("today", str)
            assert (today["interaction_count"], today["service_sessions"], today["feedback_count"]) == (2, 1, 1)
            assert today["feedback_coverage"] == 50
            assert today["trend"] == [dict(date="2026-12-24", count=2, positive=1, negative=0, satisfaction_rate=100)]
            overview = await operations.build("today", str, view="overview")
            assert "open_issues" in overview and "top_sources" not in overview
            analysis = await operations.build("today", str, view="analysis")
            assert "open_issues" not in analysis and analysis["top_sources"] == today["top_sources"]
            assert analysis["diagnostics"] == {
                "input_modes": [dict(value="text", count=1), dict(value="voice", count=1)],
                "emotions": [dict(value="confused", count=1)],
                "strategies": [dict(value="clarify", count=1)],
            }
            week = await operations.build("week", str)
            assert len(week["trend"]) == 7
            assert [item["count"] for item in week["trend"]] == [0, 0, 0, 0, 1, 0, 2]
            month = await operations.build("month", str)
            assert (month["interaction_count"], month["service_sessions"], month["feedback_count"]) == (4, 2, 2)
            assert month["satisfaction_rate"] == 50
            assert len(month["trend"]) == 30
            assert sum(item["count"] for item in month["hit_distribution"]) == 4
            assert await operations.qa_trend(str) == {
                "daily_trend": [{key: item[key] for key in ("date", "count")} for item in month["trend"]],
                "hit_distribution": month["hit_distribution"],
            }
            first = await operations.questions("month", None, None, None, 2)
            second = await operations.questions("month", None, None, first["next_before_id"], 2)
            assert [item["id"] for item in first["items"] + second["items"]] == [4, 3, 2, 1]
            assert (await operations.questions("month", "rag", "negative", None, 2))["items"][0]["id"] == 3
            assert (await operations.detail(1))["sources"][0]["revision_id"] == "v1"
            assert await operations.detail(6) is None
            demo = await OperationsReport(db, True, now=now).build("today", str)
            assert (demo["synthetic_count"], demo["live_count"], demo["feedback_count"]) == (1, 2, 2)
            empty = await OperationsReport(db, False, now=now - timedelta(days=60)).build("month", str)
            assert empty["satisfaction_rate"] is None and empty["feedback_coverage"] is None
        await engine.dispose()

    asyncio.run(scenario())


def test_full_history_insights_preserve_legacy_payloads_and_demo_scope():
    from app.services.insights import build_emotion_insights

    async def scenario():
        engine, db = await open_test_session()
        async with db:
            now = datetime(2026, 12, 24, 4, tzinfo=UTC)
            for log_id, sources, modalities, audio, fused, session in (
                (1, '[" Z ", {"title":"Z"}, {"name":"A"}, 42]', '["text", "audio"]', "", "", "live"),
                (2, '[" Z ", {"title":"Z"}, {"name":"A"}, 42]', '["text", "audio"]', "", "unknown", "live"),
                (3, '[{"source":" A "}]', '{"audio":true}', "anxious", "urgent", "live"),
                (4, 'malformed', '["audio"', None, "confused", "live"),
                (5, '["synthetic-one"]', '["audio"]', "neutral", "urgent", "ops-demo:seed"),
                (6, '["synthetic-two"]', '[]', None, "dissatisfied", "demo-visitor-a"),
                (7, '["synthetic-three"]', '[]', None, "neutral", "showcase-visitor-a"),
                (8, '["old"]', '[]', None, "neutral", "live"),
            ):
                db.add(ChatLog(id=log_id, session_id=session, raw_query="问", normalized_query="问", answer="答",
                               sources=sources, fused_emotion=fused, audio_emotion=audio, emotion_modalities=modalities,
                               emotion_conflict=log_id in (1, 3),
                               created_at=now - timedelta(days=40) if log_id == 8 else now))
            db.add_all(ChatLog(id=log_id, session_id="live", raw_query="问", normalized_query="问", answer="答",
                               created_at=now - timedelta(days=20)) for log_id in range(9, 16))
            await db.commit()
            for demo in (False, True):
                settings = Settings(_env_file=None, admin_demo_mode=demo)
                report = await insights.get_emotion_summary(db=db, settings=settings)
                expected = (await db.scalars(select(ChatLog).where(
                    ChatLog.id.not_in((5, 6, 7)) if not demo else True
                ).order_by(ChatLog.created_at.desc(), ChatLog.id.desc()))).all()
                assert report == build_emotion_insights(list(expected))
                assert report.total_analyzed == (15 if demo else 12)
                assert report.multimodal_count == (4 if demo else 3)
                assert len(report.recent) == 10
                attention = await insights.get_spot_attention(db=db, settings=settings)
                assert [(item.name, item.count, item.ratio) for item in attention[:3]] == [
                    ("Z", 4, 0.31 if demo else 0.4), ("A", 3, 0.23 if demo else 0.3),
                    ("42", 2, 0.15 if demo else 0.2),
                ]
                assert [item.name for item in attention[3:]] == (
                    ["synthetic-one", "synthetic-two", "synthetic-three", "old"] if demo else ["old"]
                )
                operations = await OperationsReport(db, demo, now=now).build("month", str)
                assert [(item["name"], item["count"]) for item in operations["top_sources"]][:2] == [("A", 3), ("Z", 2)]
                assert operations["top_sources"][0]["ratio"] == (0.375 if demo else 0.6)
        await engine.dispose()

    asyncio.run(scenario())


def test_operations_requires_admin_and_feedback_rejects_wrong_session(tmp_path):
    async def scenario():
        engine, db = await open_test_session(str(tmp_path / "operations.sqlite"))
        async with db:
            db.add(ChatLog(id=1, session_id="visitor", raw_query="问", normalized_query="问", answer="答"))
            await db.commit()
        sessions = async_sessionmaker(bind=engine, expire_on_commit=False)

        async def db_dependency():
            async with sessions() as session:
                yield session

        app = FastAPI()
        app.include_router(insights.router, prefix="/api/insights")
        app.dependency_overrides[get_db_session] = db_dependency
        app.dependency_overrides[get_app_settings] = lambda: Settings(_env_file=None, admin_token_secret="operations-test")
        headers = {"Authorization": f"Bearer {create_admin_token('operations-test')}"}
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            for resource in ("operations", "operations/questions", "operations/questions/1", "operations/health"):
                assert (await client.get(f"/api/insights/{resource}")).status_code == 401
            assert (await client.get("/api/insights/operations/questions/1", headers=headers)).status_code == 200
            assert (await client.get("/api/insights/operations/questions?limit=51", headers=headers)).status_code == 422
            endpoint = "/api/insights/feedback"
            payload = dict(chat_log_id=1, session_id="visitor", rating="positive")
            assert (await client.post(endpoint, json=dict(payload, session_id="wrong"))).status_code == 404
            first, second = await asyncio.gather(client.post(endpoint, json=payload), client.post(endpoint, json=payload))
            assert first.status_code == second.status_code == 200
            assert first.json()["id"] == second.json()["id"]
            summary = (await client.get("/api/insights/operations?range=today", headers=headers)).json()
            response = await client.get("/api/insights/experience-report?range=today", headers=headers)
            assert response.status_code == 200
            experience = response.json()
            for key in ("timezone", "window_start", "window_end", "synthetic_count", "live_count",
                        "hit_distribution", "feedback_count"):
                assert experience[key] == summary[key]
            assert experience["feedback_count"] == 1
            assert experience["trend"][0]["date"] == summary["trend"][0]["date"][5:]
        async with sessions() as session:
            assert len((await session.scalars(select(VisitorFeedback))).all()) == 1
        await engine.dispose()

    asyncio.run(scenario())
