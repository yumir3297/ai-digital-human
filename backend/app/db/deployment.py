from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
import sqlalchemy as sa
from sqlalchemy import create_engine, inspect

from app.core.config import Settings
from app.db.bootstrap import (
    bootstrap_avatar_configs,
    bootstrap_experience_demo_feedback,
    bootstrap_quick_topics,
    bootstrap_sample_data,
)


def migration_database_url(settings: Settings) -> str:
    url = settings.database_url.strip()
    return url.replace("postgresql+asyncpg://", "postgresql+psycopg://").replace(
        "sqlite+aiosqlite://", "sqlite://"
    )


def _alembic_config(settings: Settings) -> Config:
    backend_root = settings.backend_root
    config_path = backend_root / "alembic.ini"
    config = Config(str(config_path))
    config.set_main_option("script_location", str(backend_root / "alembic"))
    config.set_main_option("prepend_sys_path", str(backend_root).replace("%", "%%"))
    config.set_main_option("sqlalchemy.url", migration_database_url(settings).replace("%", "%%"))
    return config


_UNDERSTANDING_SCHEMA = {
    "knowledge_document_blocks": {
        "columns": {
            "id": {"type": ("string", 36), "nullable": False, "server_default": None},
            "document_version_id": {"type": ("string", 36), "nullable": False, "server_default": None},
            "block_index": {"type": ("integer", None), "nullable": False, "server_default": None},
            "block_type": {"type": ("string", 32), "nullable": False, "server_default": ("literal", "text")},
            "title": {"type": ("string", 200), "nullable": True, "server_default": None},
            "content": {"type": ("text", None), "nullable": False, "server_default": None},
            "locator_json": {"type": ("text", None), "nullable": True, "server_default": None},
            "content_hash": {"type": ("string", 64), "nullable": False, "server_default": None},
            "created_at": {"type": ("datetime", None), "nullable": False, "server_default": ("now", None)},
        },
        "foreign_keys": {
            ("document_version_id",): ("source_document_versions", ("id",), "CASCADE"),
        },
        "unique": {frozenset({"document_version_id", "block_index"})},
        "indexes": {
            "ix_knowledge_document_blocks_document_version_id": {
                "columns": ("document_version_id",), "unique": False, "partial": False,
            },
            "ix_knowledge_document_blocks_content_hash": {
                "columns": ("content_hash",), "unique": False, "partial": False,
            },
        },
    },
    "knowledge_understanding_runs": {
        "columns": {
            "id": {"type": ("string", 36), "nullable": False, "server_default": None},
            "document_version_id": {"type": ("string", 36), "nullable": False, "server_default": None},
            "input_hash": {"type": ("string", 64), "nullable": False, "server_default": None},
            "state": {"type": ("string", 24), "nullable": False, "server_default": ("literal", "queued")},
            "model": {"type": ("string", 120), "nullable": True, "server_default": None},
            "prompt_version": {"type": ("string", 32), "nullable": False, "server_default": ("literal", "knowledge-card-v1")},
            "output_json": {"type": ("text", None), "nullable": True, "server_default": None},
            "error": {"type": ("text", None), "nullable": True, "server_default": None},
            "created_at": {"type": ("datetime", None), "nullable": False, "server_default": ("now", None)},
            "completed_at": {"type": ("datetime", None), "nullable": True, "server_default": None},
        },
        "foreign_keys": {
            ("document_version_id",): ("source_document_versions", ("id",), "CASCADE"),
        },
        "unique": set(),
        "indexes": {
            "ix_knowledge_understanding_runs_document_version_id": {
                "columns": ("document_version_id",), "unique": False, "partial": False,
            },
            "ix_knowledge_understanding_runs_input_hash": {
                "columns": ("input_hash",), "unique": False, "partial": False,
            },
            "ix_knowledge_understanding_runs_state": {
                "columns": ("state",), "unique": False, "partial": False,
            },
        },
    },
    "knowledge_revision_evidence": {
        "columns": {
            "id": {"type": ("string", 36), "nullable": False, "server_default": None},
            "revision_id": {"type": ("string", 36), "nullable": False, "server_default": None},
            "document_block_id": {"type": ("string", 36), "nullable": False, "server_default": None},
            "quote": {"type": ("text", None), "nullable": True, "server_default": None},
            "created_at": {"type": ("datetime", None), "nullable": False, "server_default": ("now", None)},
        },
        "foreign_keys": {
            ("revision_id",): ("knowledge_revisions", ("id",), "CASCADE"),
            ("document_block_id",): ("knowledge_document_blocks", ("id",), "CASCADE"),
        },
        "unique": {frozenset({"revision_id", "document_block_id"})},
        "indexes": {
            "ix_knowledge_revision_evidence_revision_id": {
                "columns": ("revision_id",), "unique": False, "partial": False,
            },
            "ix_knowledge_revision_evidence_document_block_id": {
                "columns": ("document_block_id",), "unique": False, "partial": False,
            },
        },
    },
    "knowledge_revision_subject_links": {
        "columns": {
            "id": {"type": ("string", 36), "nullable": False, "server_default": None},
            "revision_id": {"type": ("string", 36), "nullable": False, "server_default": None},
            "subject_entry_id": {"type": ("integer", None), "nullable": False, "server_default": None},
            "created_at": {"type": ("datetime", None), "nullable": False, "server_default": ("now", None)},
        },
        "foreign_keys": {
            ("revision_id",): ("knowledge_revisions", ("id",), "CASCADE"),
            ("subject_entry_id",): ("knowledge_entries", ("id",), "CASCADE"),
        },
        "unique": {frozenset({"revision_id", "subject_entry_id"})},
        "indexes": {
            "ix_knowledge_revision_subject_links_revision_id": {
                "columns": ("revision_id",), "unique": False, "partial": False,
            },
            "ix_knowledge_revision_subject_links_subject_entry_id": {
                "columns": ("subject_entry_id",), "unique": False, "partial": False,
            },
        },
    },
}


def _normalized_column_type(column_type, dialect_name=None) -> tuple[str, object]:
    if isinstance(column_type, (sa.CHAR, sa.NCHAR)):
        return ("other", str(column_type))
    if isinstance(column_type, sa.Text):
        return ("text", None)
    if isinstance(column_type, (sa.SmallInteger, sa.BigInteger)):
        return ("other", str(column_type))
    if isinstance(column_type, sa.Integer):
        return ("integer", None)
    if isinstance(column_type, sa.DateTime):
        if getattr(column_type, "timezone", False):
            return ("datetime", None)
        if dialect_name == "sqlite" or type(column_type).__name__.upper() == "DATETIME":
            return ("datetime", None)
        return ("other", str(column_type))
    if isinstance(column_type, sa.String):
        return ("string", getattr(column_type, "length", None))
    return ("other", str(column_type))


def _normalized_server_default(value) -> tuple[str, object] | None:
    if value is None:
        return None
    text = str(value).strip()
    while text.startswith("(") and text.endswith(")"):
        depth = 0
        balanced = True
        for index, char in enumerate(text):
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
                if depth == 0 and index != len(text) - 1:
                    balanced = False
                    break
        if not balanced or depth != 0:
            break
        text = text[1:-1].strip()
    safe_cast = r"(?:character\s+varying|varchar|text)(?:\(\d+\))?"
    quoted = re.match(
        rf"^('(?:[^']|'')*'|\"(?:[^\"]|\"\")*\")(?:\s*::\s*{safe_cast})?$",
        text,
        re.S,
    )
    if quoted:
        literal = quoted.group(1)
        quote = literal[0]
        return ("literal", literal[1:-1].replace(quote * 2, quote))
    lowered = text.lower()
    if lowered in {"now()", "current_timestamp", "current_timestamp()", "transaction_timestamp()"}:
        return ("now", None)
    return ("raw", lowered)


def _index_has_predicate(value) -> bool:
    if value is None:
        return False
    if isinstance(value, bool):
        return value
    if isinstance(value, (str, bytes)):
        return bool(value.strip())
    return str(value).strip() != ""


def _index_is_partial(index) -> bool:
    if _index_has_predicate(index.get("where")):
        return True
    for key, value in (index.get("dialect_options") or {}).items():
        if (key == "where" or str(key).endswith("_where")) and _index_has_predicate(value):
            return True
    return False


def _inspector_dialect_name(inspector) -> str | None:
    dialect = getattr(inspector, "dialect", None)
    name = getattr(dialect, "name", None)
    return str(name).lower() if name else None


def _inspector_foreign_keys(inspector, table):
    if _inspector_dialect_name(inspector) == "postgresql":
        return inspector.get_foreign_keys(table, postgresql_ignore_search_path=True)
    return inspector.get_foreign_keys(table)


def _knowledge_understanding_schema_problems(inspector) -> list[str]:
    problems: list[str] = []
    tables = set(inspector.get_table_names())
    default_schema = getattr(inspector, "default_schema_name", None)
    dialect_name = _inspector_dialect_name(inspector)
    for table, spec in _UNDERSTANDING_SCHEMA.items():
        if table not in tables:
            problems.append(f"{table}: missing table")
            continue
        reflected_columns = {column["name"]: column for column in inspector.get_columns(table)}
        expected_columns = spec["columns"]
        missing = sorted(set(expected_columns) - set(reflected_columns))
        unexpected = sorted(set(reflected_columns) - set(expected_columns))
        if missing:
            problems.append(f"{table}: missing columns {', '.join(missing)}")
        if unexpected:
            problems.append(f"{table}: unexpected columns {', '.join(unexpected)}")
        for name, expected in expected_columns.items():
            if name not in reflected_columns:
                continue
            column = reflected_columns[name]
            if bool(column.get("nullable")) != expected["nullable"]:
                problems.append(f"{table}.{name}: nullability mismatch")
            if _normalized_column_type(column.get("type"), dialect_name) != expected["type"]:
                problems.append(f"{table}.{name}: type mismatch")
            if _normalized_server_default(column.get("default")) != expected["server_default"]:
                problems.append(f"{table}.{name}: server default mismatch")
        pk_columns = list((inspector.get_pk_constraint(table) or {}).get("constrained_columns") or [])
        if pk_columns != ["id"]:
            problems.append(f"{table}: primary key mismatch {pk_columns!r}")
        actual_foreign_keys = {}
        for foreign_key in _inspector_foreign_keys(inspector, table):
            constrained = tuple(foreign_key.get("constrained_columns") or ())
            referred_schema = foreign_key.get("referred_schema")
            if referred_schema is not None and referred_schema != default_schema:
                problems.append(
                    f"{table}.{'.'.join(constrained)}: cross-schema foreign key references {referred_schema!r}"
                )
            actual_foreign_keys[constrained] = (
                foreign_key.get("referred_table"),
                tuple(foreign_key.get("referred_columns") or ()),
                str((foreign_key.get("options") or {}).get("ondelete") or "").upper(),
            )
        if actual_foreign_keys != spec["foreign_keys"]:
            problems.append(f"{table}: foreign keys or ondelete mismatch")
        actual_unique = {
            frozenset(constraint.get("column_names") or ())
            for constraint in inspector.get_unique_constraints(table)
        }
        if actual_unique != spec["unique"]:
            problems.append(f"{table}: unique constraints mismatch")
        actual_indexes = {}
        for index in inspector.get_indexes(table):
            name = index.get("name")
            if name:
                actual_indexes[name] = (
                    tuple(index.get("column_names") or ()),
                    bool(index.get("unique")),
                    _index_is_partial(index),
                )
        for name, expected_index in spec["indexes"].items():
            if name not in actual_indexes:
                problems.append(f"{table}: missing index {name}")
                continue
            columns, unique, partial = actual_indexes[name]
            if columns != expected_index["columns"] or unique != expected_index["unique"]:
                problems.append(f"{table}: index {name} mismatch")
            if partial != expected_index["partial"]:
                if expected_index["partial"] is False and partial:
                    problems.append(f"{table}: index {name} must not be partial")
                else:
                    problems.append(f"{table}: index {name} partial predicate mismatch")
    return problems


def migrate_database(settings: Settings) -> None:
    """Apply Alembic migrations online and fail closed on an incomplete head schema.

    SQLite DDL is non-transactional: a failed upgrade can leave partial schema
    changes and both branch heads recorded. Do not stamp or reuse that database
    as healthy; repair the reported schema problems and rerun the online upgrade.
    """
    command.upgrade(_alembic_config(settings), "head")
    check_schema_head(settings)


def check_schema_head(settings: Settings) -> str:
    """Fail closed unless the database is at one head with the required structure.

    This check requires online schema inspection; it cannot be replaced by
    offline SQL generation or partial offline SQL. On SQLite, a failed merge
    may leave multiple branch heads in alembic_version; report every head and
    require schema repair plus rerun, never stamping.
    """
    config = _alembic_config(settings)
    script = ScriptDirectory.from_config(config)
    heads = script.get_heads()
    if len(heads) != 1:
        found_heads = f": {', '.join(sorted(heads))}" if heads else ""
        raise RuntimeError(f"Expected one schema revision head; found {len(heads)}{found_heads}")
    engine = create_engine(migration_database_url(settings), pool_pre_ping=True)
    try:
        with engine.connect() as connection:
            try:
                current_heads = tuple(MigrationContext.configure(connection).get_current_heads())
            except Exception as exc:
                raise RuntimeError("Could not read database schema revisions") from exc
            if len(current_heads) > 1:
                raise RuntimeError(
                    "Database schema revision is not a single head: "
                    f"found {len(current_heads)} heads [{', '.join(sorted(current_heads))}]; "
                    f"expected application head {heads[0]!r}. "
                    "Repair the reported schema problems and rerun the online upgrade; do not stamp."
                )
            current = current_heads[0] if current_heads else None
            if current != heads[0]:
                raise RuntimeError(f"Database schema revision {current!r} does not match application head {heads[0]!r}")
            try:
                problems = _knowledge_understanding_schema_problems(inspect(connection))
            except Exception as exc:
                raise RuntimeError("Could not inspect database schema structure") from exc
            if problems:
                raise RuntimeError(
                    "Incomplete knowledge understanding schema at head: " + "; ".join(problems)
                )
    except RuntimeError:
        raise
    except Exception as exc:
        raise RuntimeError("Could not read database schema revision") from exc
    finally:
        engine.dispose()
    return current


async def initialize_database(settings: Settings, *, include_demo: bool = False) -> None:
    """Insert only idempotent baseline rows; demo rows are development-only and opt-in."""
    await bootstrap_quick_topics()
    await bootstrap_avatar_configs()
    is_development = settings.app_env.strip().lower() in {"development", "dev", "test"}
    if include_demo and is_development and settings.enable_sample_data:
        await bootstrap_sample_data()
        await bootstrap_experience_demo_feedback()


async def prepare_startup_database(
    settings: Settings,
    *,
    migrate: Callable[[Settings], None] | None = None,
    initialize: Callable[..., Awaitable[None]] | None = None,
) -> None:
    """Keep the legacy development startup behavior configurable and production explicit."""
    if settings.auto_migrate_on_startup:
        (migrate or migrate_database)(settings)
    else:
        check_schema_head(settings)
    if settings.bootstrap_on_startup:
        initializer = initialize or initialize_database
        is_development = settings.app_env.strip().lower() in {"development", "dev", "test"}
        include_demo = is_development and settings.enable_sample_data
        await initializer(settings, include_demo=include_demo)


def legacy_frontend_dist(settings: Settings) -> Path:
    return settings.project_root / "frontend" / "dist"
