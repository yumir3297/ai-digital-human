from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.experience import ExperienceReport, ExperienceSuggestion
from app.services.operations import RANGE_DAYS, OperationsReport


class ExperienceReportService:
    """Compatibility adapter for the original visitor experience endpoint."""

    def __init__(self, session: AsyncSession, demo: bool = False) -> None:
        self.operations = OperationsReport(session, demo)

    async def build(self, range_key: str) -> ExperienceReport:
        key = range_key if range_key in RANGE_DAYS else "week"
        report = await self.operations.build(key, lambda path: path, extended=False)
        questions = await self.operations.hot_questions(key)
        reasons = report["negative_reasons"]
        suggestions = []
        if reasons:
            suggestions.append(ExperienceSuggestion(level="attention", title="复盘负向评价",
                                                    detail=f"规则建议：优先检查「{reasons[0]['label']}」对应的问答。"))
        if questions:
            suggestions.append(ExperienceSuggestion(level="keep", title="检查热门问答",
                                                    detail=f"规则建议：核对「{questions[0]['label']}」的资料是否仍有效。"))
        total = report["feedback_count"]
        report["sentiment_summary"] = f"当前问答收到 {total} 条有效评价。" if total else "当前问答没有有效评价。"
        report["feedback_coverage"] = report["feedback_coverage"] or 0.0
        report["trend"] = [dict(item, date=item["date"][5:]) for item in report["trend"]]
        return ExperienceReport(**report, hot_questions=questions, suggestions=suggestions)
