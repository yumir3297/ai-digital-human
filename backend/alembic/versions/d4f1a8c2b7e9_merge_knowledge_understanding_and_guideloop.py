"""Merge the AI knowledge understanding lineage with the GuideLoop mainline and verify its schema.

Revision ID: d4f1a8c2b7e9
Revises: c2a8e17f5b40, e91b4f7a23cd

This revision requires an online schema inspection. Offline SQL generation
(for example ``alembic upgrade --sql``) raises instead of emitting merge DDL
without structural verification; partial offline SQL must not be executed.
On SQLite, DDL is non-transactional: a failed upgrade may leave both branch
heads (e91b4f7a23cd and c2a8e17f5b40) recorded with partial changes. Do not
stamp such a database; repair the reported schema problems and rerun the
online upgrade and schema check.
"""

import re
from typing import Sequence, Union

from alembic import context, op
import sqlalchemy as sa


revision: str = "d4f1a8c2b7e9"
down_revision: Union[str, Sequence[str], None] = ("c2a8e17f5b40", "e91b4f7a23cd")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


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


def _understanding_schema_problems(inspector) -> list[str]:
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


def upgrade() -> None:
    if context.is_offline_mode():
        raise RuntimeError("Knowledge understanding schema check requires an online schema inspection")
    problems = _understanding_schema_problems(sa.inspect(op.get_bind()))
    if problems:
        raise RuntimeError(
            "Incomplete knowledge understanding schema after merge: " + "; ".join(problems)
        )


def downgrade() -> None:
    pass
