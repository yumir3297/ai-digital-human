import json
import os
import subprocess
import sys
from pathlib import Path
import pytest

from sqlalchemy import create_engine

from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_chunk import KnowledgeChunk
from app.models.knowledge_workspace import KnowledgeRevision
from sqlalchemy.orm import Session

from app.services.qa import guide_evaluation_cli


def test_existing_output_blocks_before_run(tmp_path, monkeypatch):
    output = tmp_path / "output.json"
    output.write_text("existing")
    called = []
    async def run(*args):
        called.append(True)
    monkeypatch.setattr(guide_evaluation_cli, "_run", run)
    monkeypatch.setattr(sys, "argv", ["guide_evaluation_cli", "run", "--references", "refs", "--cases", "cases",
        "--run-id", "run", "--model-label", "model", "--output", str(output)])
    with pytest.raises(FileExistsError):
        guide_evaluation_cli.main()
    assert not called
    assert output.read_text() == "existing"


def test_cli_stub_evaluation_and_review_attachment(tmp_path):
    db = tmp_path / "synthetic.db"
    engine = create_engine(f"sqlite:///{db}")
    for table in (KnowledgeRevision.__table__, KnowledgeEntry.__table__, KnowledgeChunk.__table__):
        table.create(engine)
    with Session(engine) as session:
        session.add_all([
            KnowledgeEntry(id=1, title="示例", category="景点信息", content="合成资料", source="来源", aliases="", published_revision_id="r1"),
            KnowledgeRevision(id="r1", knowledge_entry_id=1, title="示例", category="景点信息", content="合成资料", source="来源", aliases=""),
            KnowledgeChunk(chunk_id="c1", source_entry_id=1, revision_id="r1", chunk_index=0, title="示例", category="景点信息", content="合成资料", source="来源"),
        ])
        session.commit()
    engine.dispose()
    refs, cases, output = (tmp_path / name for name in ("refs.json", "cases.json", "output.json"))
    refs.write_text(json.dumps([{"entry_id": 1, "revision_id": "r1", "chunk_id": "c1"}]))
    cases.write_text(json.dumps([{"case_id": "case", "turns": [{"query": "介绍示例", "session_id": "test", "text_only": True}]}]))
    cwd = Path(__file__).resolve().parents[1]
    env = {**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{db}", "LLM_PROVIDER": "stub"}
    cmd = [sys.executable, "-m", "app.services.qa.guide_evaluation_cli", "run", "--references", str(refs),
           "--cases", str(cases), "--run-id", "run", "--model-label", "stub", "--output", str(output)]
    subprocess.run(cmd, cwd=cwd, env=env, check=True, capture_output=True)
    result = json.loads(output.read_text())
    assert result["results"][0]["terminal_class"] in {"degraded", "local_or_stub"}
    assert result["evidence_manifest"]["snapshots"][0]["content"] == "合成资料"
    assert output.stat().st_mode & 0o077 == 0
    assert subprocess.run(cmd, cwd=cwd, env=env, capture_output=True).returncode != 0
    row = result["results"][0]
    answer = next(event["data"]["text"] for event in row["events"] if event["type"] == "text" and event["data"].get("is_complete"))
    reviews = tmp_path / "reviews.json"
    reviews.write_text(json.dumps([{"run_id": "run", "case_id": "case", "reviewer_id": "人工", "answer": answer,
        "claims": [], "topic": "pass", "directness": "pass", "ordering": "pass", "repetition": "not_applicable",
        "interaction": "not_applicable", "notes": "合成评估"}], ensure_ascii=False))
    attached = tmp_path / "reviewed.json"
    subprocess.run([sys.executable, "-m", "app.services.qa.guide_evaluation_cli", "attach-reviews", "--run", str(output),
        "--reviews", str(reviews), "--output", str(attached)], cwd=cwd, env=env, check=True, capture_output=True)
    assert len(json.loads(attached.read_text())["human_reviews"]) == 1
