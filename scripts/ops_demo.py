"""Isolated synthetic SQLite demo. Never point this at an existing database."""
from __future__ import annotations

import argparse
import json
import os
import fcntl
import signal
import secrets
import sqlite3
import subprocess
import sys
import time
import uuid
import tempfile
from datetime import date, datetime, time as clock_time
from pathlib import Path

from ops_demo_dataset import SHANGHAI, build_dataset, utc_text

ROOT = Path(__file__).resolve().parents[1]
MARKER = ".ops-demo-directory.json"
DB = "ops-demo.sqlite3"
MAGIC = "ops-demo-isolated-sqlite-v1"
QUESTION = "演示咨询台的代号是什么？"
ANSWER = "在本机演示里，咨询台代号是青松。"


def checked_dir(path: Path) -> Path:
    if path.is_symlink() or not path.is_absolute():
        raise ValueError("demo directory must be an absolute non-symlink path")
    p = path.resolve(strict=True)
    if any(part.is_symlink() for part in (path, *path.parents)):
        raise ValueError("demo directory must not traverse symlinks")
    marker = p / MARKER
    if marker.is_symlink() or not marker.is_file():
        raise ValueError("missing demo directory marker")
    data = json.loads(marker.read_text())
    if set(data) != {"format", "directory", "instance_id"} or data["format"] != MAGIC or data["directory"] != str(p):
        raise ValueError("invalid demo directory marker")
    try:
        if str(uuid.UUID(data["instance_id"])) != data["instance_id"]:
            raise ValueError("invalid instance id")
    except (ValueError, TypeError, AttributeError):
        raise ValueError("invalid instance id") from None
    db = p / DB
    if db.is_symlink() or not db.is_file() or db.stat().st_nlink != 1:
        raise ValueError("missing or unsafe dedicated database")
    with sqlite3.connect(f"file:{db}?mode=ro", uri=True) as conn:
        identity = conn.execute("SELECT id, instance_id FROM ops_demo_identity").fetchall()
    if identity != [(1, data["instance_id"])]:
        raise ValueError("database identity mismatch")
    return p


def lock_demo(p: Path, exclusive: bool):
    lock_path = p / ".ops-demo.lock"
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    handle = os.fdopen(fd, "r+")
    try:
        fcntl.flock(handle, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        raise ValueError("demo is in use; stop it before reset")
    return handle


def create(path: Path) -> Path:
    if not path.is_absolute() or path.exists() or any(part.is_symlink() for part in (path, *path.parents)):
        raise ValueError("init requires a new absolute directory")
    path.mkdir(mode=0o700)
    p = path.resolve(strict=True)
    instance_id = str(uuid.uuid4())
    (p / MARKER).write_text(json.dumps({"format": MAGIC, "directory": str(p), "instance_id": instance_id}))
    db = p / DB
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE ops_demo_identity (id INTEGER PRIMARY KEY CHECK(id=1), instance_id TEXT NOT NULL)")
        conn.execute("INSERT INTO ops_demo_identity VALUES (1, ?)", (instance_id,))
    os.chmod(db, 0o600)
    return checked_dir(p)


def environment(p: Path) -> dict[str, str]:
    # Do not inherit any application settings, credentials, or proxy variables.
    p = checked_dir(p)
    env = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "TMPDIR", "SYSTEMROOT") if k in os.environ}
    instance_id = json.loads((p / MARKER).read_text())["instance_id"]
    with sqlite3.connect(f"file:{p / DB}?mode=ro", uri=True) as conn:
        has_generation = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ops_demo_generation'").fetchone()
        generation = conn.execute("SELECT generation FROM ops_demo_generation WHERE id=1").fetchone()[0] if has_generation else None
    if generation is not None and str(uuid.UUID(generation)) != generation:
        raise ValueError("invalid resource generation")
    assets = p / "generations" / generation if generation else p
    if generation and (assets.parent.is_symlink() or assets.is_symlink()):
        raise ValueError("unsafe resource generation path")
    env.update({"PYTHONPATH": os.pathsep.join((str(ROOT / "backend"), str(ROOT / "scripts"))), "DATABASE_URL": f"sqlite+aiosqlite:///{p / DB}",
                "ADMIN_DEMO_INSTANCE_ID": instance_id,
                "ADMIN_DEMO_MODE": "true", "ENABLE_SAMPLE_DATA": "false", "BOOTSTRAP_ON_STARTUP": "false",
                "AUTO_MIGRATE_ON_STARTUP": "false", "LLM_PROVIDER": "stub", "ASR_PROVIDER": "stub",
                "TTS_PROVIDER": "stub", "VISION_PROVIDER": "stub", "GUIDE_LOOP_ENABLED": "false",
                "GUIDE_LOOP_PILOT_ENABLED": "false", "GUIDE_LOOP_VISITOR_ENABLED": "false",
                "KNOWLEDGE_UNDERSTANDING_ENABLED": "false", "CASS_ENABLED": "false",
                "EMBEDDING_MODEL_NAME": "simple-dev-embedder", "RERANKER_MODEL_NAME": "none",
                "CHROMA_PERSIST_DIR": str(assets / "index"), "MODEL_CACHE_DIR": str(assets / "model-cache"),
                "ASR_UPLOAD_DIR": str(assets / "uploads/asr"), "KNOWLEDGE_UPLOAD_DIR": str(assets / "uploads/knowledge"),
                "UI_ASSET_UPLOAD_DIR": str(assets / "uploads/ui"), "UI_ASSET_MANIFEST_PATH": str(assets / "ui/manifest.json"),
                "HF_HOME": str(assets / "hf"), "XDG_CACHE_HOME": str(assets / "cache"),
                "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"})
    return env


def migrate(p: Path, database: Path | None = None) -> None:
    code = """
import asyncio
from app.core.config import get_settings
from app.db.deployment import initialize_database, migrate_database
from app.db.session import engine

async def seed_defaults():
    try:
        await initialize_database(get_settings())
    finally:
        await engine.dispose()

migrate_database(get_settings())
asyncio.run(seed_defaults())
"""
    env = environment(p)
    if database is not None:
        env["DATABASE_URL"] = f"sqlite+aiosqlite:///{database}"
    subprocess.run([sys.executable, "-c", code], cwd=p, env=env, check=True)

def populate(p: Path, day: date, scale: str, database: Path | None = None, *, as_of: clock_time | None = None) -> None:
    now = datetime.now(SHANGHAI).replace(tzinfo=None, second=0, microsecond=0)
    cutoff = datetime.combine(day, as_of) if as_of is not None else None
    if cutoff is None and day == now.date():
        cutoff = now
    data = build_dataset(day, scale, cutoff=cutoff)
    with sqlite3.connect(database or p / DB) as conn:
        # Re-check identity on the same connection used for the transaction.
        instance_id = json.loads((p / MARKER).read_text())["instance_id"]
        if conn.execute("SELECT id, instance_id FROM ops_demo_identity").fetchall() != [(1, instance_id)]:
            raise ValueError("database identity mismatch")
        conn.execute("BEGIN IMMEDIATE")
        # Database is dedicated to the demo. Reset deliberately removes on-site
        # sessions as well as historical data; never use it for a business DB.
        for table in ("visitor_feedbacks", "visitor_profiles", "chat_logs", "knowledge_blind_spots", "faq_entries"):
            conn.execute(f"DELETE FROM {table}")
        conn.executemany("""INSERT INTO chat_logs
            (id, session_id, raw_query, normalized_query, answer, sources, hit_level, latency_ms,
             input_mode, text_emotion, audio_emotion, fused_emotion, emotion_confidence, emotion_intensity,
             emotion_conflict, emotion_modalities, response_strategy, created_at)
             VALUES (:id, :session_id, :raw_query, :normalized_query, :answer, :sources, :hit_level, :latency_ms,
             :input_mode, :text_emotion, :audio_emotion, :fused_emotion, :emotion_confidence, :emotion_intensity,
             :emotion_conflict, :emotion_modalities, :response_strategy, :created_at)""",
            (dict(c, sources=json.dumps(c["sources"], ensure_ascii=False),
                  emotion_modalities=json.dumps(c["emotion_modalities"])) for c in data["chats"]))
        conn.executemany("""INSERT INTO visitor_profiles (session_id, audience_type, preference_tags, last_seen_at)
                         VALUES (:session_id, :audience_type, :preference_tags, :last_seen_at)""",
                         (dict(v, preference_tags=json.dumps(v["preference_tags"], ensure_ascii=False)) for v in data["visitors"]))
        conn.executemany("""INSERT INTO visitor_feedbacks (chat_log_id, session_id, rating, reason_code, comment, is_demo, created_at)
                         VALUES (:chat_log_id, :session_id, :rating, :reason_code, :comment, :is_demo, :created_at)""", data["feedback"])
        timestamp = utc_text(datetime.combine(day, datetime.min.time()))
        conn.executemany("""INSERT INTO knowledge_blind_spots (normalized_query, raw_query_samples_json,
                         hit_count, status, category, first_seen_at, last_seen_at, resolution_type,
                         resolved_faq_id, resolved_knowledge_id, resolved_at)
                         VALUES (:normalized_query, :raw_query_samples_json, :hit_count, :status, :category,
                         :first_seen_at, :last_seen_at, :resolution_type, :resolved_faq_id, :resolved_knowledge_id, :resolved_at)""",
                         (dict(b, raw_query_samples_json=json.dumps(b["raw_query_samples"], ensure_ascii=False)) for b in data["blind_spots"]))
        conn.executemany("""INSERT INTO faq_entries (id, category, aliases_json, answer, sources_json, created_at, updated_at)
                         VALUES (:id, :category, :aliases_json, :answer, :sources_json, :created_at, :created_at)""",
                         (dict(f, aliases_json=json.dumps(f["aliases"], ensure_ascii=False),
                               sources_json=json.dumps(f["sources"], ensure_ascii=False)) for f in data["faqs"]))
        conn.execute("INSERT INTO faq_entries (id, category, aliases_json, answer, sources_json, created_at, updated_at) VALUES (?, 'demo', ?, ?, ?, ?, ?)",
                     ("ops-demo-baseline-faq", json.dumps([QUESTION, QUESTION.rstrip("？")], ensure_ascii=False),
                      ANSWER, json.dumps(["本机演示咨询台（合成资料）"], ensure_ascii=False), timestamp, timestamp))
    print(json.dumps({"database": str(p / DB), "seed_date": day.isoformat(), "scale": scale,
                      "shanghai_cutoff": cutoff.isoformat() if cutoff else "end-of-seed-day",
                      "counts": {k: len(data[k]) for k in ("chats", "visitors", "feedback", "blind_spots")}}, ensure_ascii=False))


def reset(p: Path, day: date, scale: str, *, as_of: clock_time | None = None) -> None:
    p = checked_dir(p)
    with lock_demo(p, True):
        p = checked_dir(p)
        # Never rename over active SQLite sidecars: external users bypassing our
        # launcher are unsupported and must be stopped first.
        if any((p / (DB + suffix)).exists() for suffix in ("-wal", "-shm", "-journal")):
            raise ValueError("SQLite sidecar exists; stop all database clients")
        fd, name = tempfile.mkstemp(prefix=".ops-demo-new-", suffix=".sqlite3", dir=p)
        os.close(fd)
        staged = Path(name)
        try:
            instance_id = json.loads((p / MARKER).read_text())["instance_id"]
            with sqlite3.connect(staged) as conn:
                conn.execute("CREATE TABLE ops_demo_identity (id INTEGER PRIMARY KEY CHECK(id=1), instance_id TEXT NOT NULL)")
                conn.execute("INSERT INTO ops_demo_identity VALUES (1, ?)", (instance_id,))
                conn.execute("CREATE TABLE ops_demo_generation (id INTEGER PRIMARY KEY CHECK(id=1), generation TEXT NOT NULL)")
                conn.execute("INSERT INTO ops_demo_generation VALUES (1, ?)", (str(uuid.uuid4()),))
            migrate(p, staged)
            populate(p, day, scale, staged, as_of=as_of)
            checked_dir(p)
            os.replace(staged, p / DB)
        finally:
            if staged.exists():
                staged.unlink()


def serve(p: Path, api_port: int, tourist_port: int, admin_port: int, vite: Path) -> None:
    p = checked_dir(p)
    if len({api_port, tourist_port, admin_port}) != 3 or any(not 1024 <= x <= 65535 for x in (api_port, tourist_port, admin_port)):
        raise ValueError("three distinct unprivileged ports required")
    # Require the worktree's own node_modules. A symlink to a read-only installation
    # is acceptable; Vite's cache is explicitly redirected to the demo directory.
    if not vite.is_file():
        raise ValueError("vite executable not found")
    guard = lock_demo(p, True)
    previous = signal.getsignal(signal.SIGTERM)
    def stop(_signum, _frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop)
    processes = []
    try:
        env = environment(p)
        env.update({"OPS_DEMO_DIR": str(p), "OPS_DEMO_API_PORT": str(api_port),
                    "OPS_DEMO_CACHE_DIR": str(Path(env["XDG_CACHE_HOME"]) / "vite"),
                    "VITE_TOURIST_APP_URL": f"http://127.0.0.1:{tourist_port}",
                    "CORS_ORIGINS": f"http://127.0.0.1:{tourist_port},http://127.0.0.1:{admin_port}"})
        password = secrets.token_urlsafe(18)
        env.update(ADMIN_PASSWORD=password, ADMIN_TOKEN_SECRET=secrets.token_urlsafe(32))
        # Children keep the same lock alive even if the supervisor is killed.
        lock_fds = (guard.fileno(),)
        processes.append(subprocess.Popen([sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(api_port)], cwd=p, env=env, pass_fds=lock_fds))
        for app, port in (("tourist", tourist_port), ("admin", admin_port)):
            app_env = dict(env, OPS_DEMO_APP=app, OPS_DEMO_SITE_PORT=str(port))
            processes.append(subprocess.Popen([str(vite), "--config", str(ROOT / "scripts/ops_demo_vite.mjs")], cwd=p, env=app_env, pass_fds=lock_fds))
        print(f"SQLite demo: {p / DB}; API http://127.0.0.1:{api_port}; tourist http://127.0.0.1:{tourist_port}; admin http://127.0.0.1:{admin_port}\nTemporary local admin password: {password}", flush=True)
        while all(proc.poll() is None for proc in processes):
            time.sleep(0.5)
        raise RuntimeError("one demo process exited; stopping the others")
    finally:
        for proc in processes:
            if proc.poll() is None:
                proc.terminate()
        for proc in processes:
            proc.wait()
        guard.close()
        signal.signal(signal.SIGTERM, previous)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("init", "reset", "serve"))
    parser.add_argument("--dir", required=True, type=Path)
    parser.add_argument("--date", type=date.fromisoformat)
    parser.add_argument("--as-of", type=clock_time.fromisoformat, help="optional Shanghai local cutoff (HH:MM)")
    parser.add_argument("--scale", choices=("light", "full"), default="light")
    parser.add_argument("--api-port", type=int, default=18080)
    parser.add_argument("--tourist-port", type=int, default=15173)
    parser.add_argument("--admin-port", type=int, default=15174)
    parser.add_argument("--vite", type=Path, default=ROOT / "frontend/node_modules/.bin/vite")
    args = parser.parse_args()
    if args.action == "serve":
        serve(args.dir, args.api_port, args.tourist_port, args.admin_port, args.vite)
        return
    if args.date is None:
        parser.error("--date is required for init and reset")
    now = datetime.now(SHANGHAI).replace(tzinfo=None)
    if args.date > now.date() or (args.as_of is not None and
            (args.as_of.tzinfo is not None or datetime.combine(args.date, args.as_of) > now)):
        parser.error("seed date and local cutoff cannot be in the future or use a timezone offset")
    if args.action == "init":
        p = create(args.dir)
    else:
        p = checked_dir(args.dir)
    reset(p, args.date, args.scale, as_of=args.as_of)


if __name__ == "__main__":
    main()
