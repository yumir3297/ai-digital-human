from __future__ import annotations

import hashlib
import importlib.util
import os
import re
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.schema import UniqueConstraint


ROOT = Path(__file__).resolve().parents[2]
MASTER_HEAD = "c2a8e17f5b40"
E91_HEAD = "e91b4f7a23cd"
COMMON_ANCESTOR = "d12a77c0e40e"
MERGE_REVISION = "d4f1a8c2b7e9"
PRIOR_HEAD = "a806c1e7031a"
OPERATIONS_HEAD = "3ae56d2b790c"
CLAIM_HEAD = "b4e6c819d250"
CURRENT_HEAD = "82fd17bc9ae3"
UNDERSTANDING_TABLES = {
    "knowledge_document_blocks",
    "knowledge_understanding_runs",
    "knowledge_revision_evidence",
    "knowledge_revision_subject_links",
}
EXPECTED_COLUMNS = {
    "knowledge_document_blocks": {
        "id", "document_version_id", "block_index", "block_type", "title", "content",
        "locator_json", "content_hash", "created_at",
    },
    "knowledge_understanding_runs": {
        "id", "document_version_id", "input_hash", "state", "model", "prompt_version",
        "output_json", "error", "created_at", "completed_at",
    },
    "knowledge_revision_evidence": {
        "id", "revision_id", "document_block_id", "quote", "created_at",
    },
    "knowledge_revision_subject_links": {
        "id", "revision_id", "subject_entry_id", "created_at",
    },
}
EXPECTED_NULLABLE = {
    "knowledge_document_blocks": {
        "id": False, "document_version_id": False, "block_index": False,
        "block_type": False, "title": True, "content": False,
        "locator_json": True, "content_hash": False, "created_at": False,
    },
    "knowledge_understanding_runs": {
        "id": False, "document_version_id": False, "input_hash": False,
        "state": False, "model": True, "prompt_version": False,
        "output_json": True, "error": True, "created_at": False,
        "completed_at": True,
    },
    "knowledge_revision_evidence": {
        "id": False, "revision_id": False, "document_block_id": False,
        "quote": True, "created_at": False,
    },
    "knowledge_revision_subject_links": {
        "id": False, "revision_id": False, "subject_entry_id": False,
        "created_at": False,
    },
}
EXPECTED_FOREIGN_KEYS = {
    "knowledge_document_blocks": {
        ("document_version_id",): ("source_document_versions", ("id",), "CASCADE"),
    },
    "knowledge_understanding_runs": {
        ("document_version_id",): ("source_document_versions", ("id",), "CASCADE"),
    },
    "knowledge_revision_evidence": {
        ("revision_id",): ("knowledge_revisions", ("id",), "CASCADE"),
        ("document_block_id",): ("knowledge_document_blocks", ("id",), "CASCADE"),
    },
    "knowledge_revision_subject_links": {
        ("revision_id",): ("knowledge_revisions", ("id",), "CASCADE"),
        ("subject_entry_id",): ("knowledge_entries", ("id",), "CASCADE"),
    },
}
EXPECTED_SERVER_DEFAULTS = {
    "knowledge_document_blocks": {
        "block_type": "text", "created_at": "now()",
    },
    "knowledge_understanding_runs": {
        "state": "queued", "prompt_version": "knowledge-card-v1", "created_at": "now()",
    },
    "knowledge_revision_evidence": {
        "created_at": "now()",
    },
    "knowledge_revision_subject_links": {
        "created_at": "now()",
    },
}
EXPECTED_TYPES = {
    "knowledge_document_blocks": {
        "id": ("string", 36), "document_version_id": ("string", 36),
        "block_index": ("integer", None), "block_type": ("string", 32),
        "title": ("string", 200), "content": ("text", None),
        "locator_json": ("text", None), "content_hash": ("string", 64),
        "created_at": ("datetime", None),
    },
    "knowledge_understanding_runs": {
        "id": ("string", 36), "document_version_id": ("string", 36),
        "input_hash": ("string", 64), "state": ("string", 24),
        "model": ("string", 120), "prompt_version": ("string", 32),
        "output_json": ("text", None), "error": ("text", None),
        "created_at": ("datetime", None), "completed_at": ("datetime", None),
    },
    "knowledge_revision_evidence": {
        "id": ("string", 36), "revision_id": ("string", 36),
        "document_block_id": ("string", 36), "quote": ("text", None),
        "created_at": ("datetime", None),
    },
    "knowledge_revision_subject_links": {
        "id": ("string", 36), "revision_id": ("string", 36),
        "subject_entry_id": ("integer", None), "created_at": ("datetime", None),
    },
}
EXPECTED_REFLECTED_DEFAULTS = {
    "knowledge_document_blocks": {
        "block_type": ("literal", "text"), "created_at": ("now", None),
    },
    "knowledge_understanding_runs": {
        "state": ("literal", "queued"),
        "prompt_version": ("literal", "knowledge-card-v1"),
        "created_at": ("now", None),
    },
    "knowledge_revision_evidence": {"created_at": ("now", None)},
    "knowledge_revision_subject_links": {"created_at": ("now", None)},
}
IMPLICIT_UNIQUE_INDEXES = {
    "knowledge_document_blocks": {
        "name": "uq_document_block_order",
        "column_names": ["document_version_id", "block_index"],
        "unique": True,
        "duplicates_constraint": "uq_document_block_order",
    },
    "knowledge_revision_evidence": {
        "name": "uq_revision_evidence_block",
        "column_names": ["revision_id", "document_block_id"],
        "unique": True,
        "duplicates_constraint": "uq_revision_evidence_block",
    },
    "knowledge_revision_subject_links": {
        "name": "uq_revision_subject_link",
        "column_names": ["revision_id", "subject_entry_id"],
        "unique": True,
        "duplicates_constraint": "uq_revision_subject_link",
    },
}
EXPECTED_INDEXES = {
    "knowledge_document_blocks": {
        "ix_knowledge_document_blocks_document_version_id": ("document_version_id",),
        "ix_knowledge_document_blocks_content_hash": ("content_hash",),
    },
    "knowledge_understanding_runs": {
        "ix_knowledge_understanding_runs_document_version_id": ("document_version_id",),
        "ix_knowledge_understanding_runs_input_hash": ("input_hash",),
        "ix_knowledge_understanding_runs_state": ("state",),
    },
    "knowledge_revision_evidence": {
        "ix_knowledge_revision_evidence_revision_id": ("revision_id",),
        "ix_knowledge_revision_evidence_document_block_id": ("document_block_id",),
    },
    "knowledge_revision_subject_links": {
        "ix_knowledge_revision_subject_links_revision_id": ("revision_id",),
        "ix_knowledge_revision_subject_links_subject_entry_id": ("subject_entry_id",),
    },
}
EXPECTED_UNIQUES = {
    "knowledge_document_blocks": {frozenset({"document_version_id", "block_index"})},
    "knowledge_understanding_runs": set(),
    "knowledge_revision_evidence": {frozenset({"revision_id", "document_block_id"})},
    "knowledge_revision_subject_links": {frozenset({"revision_id", "subject_entry_id"})},
}


def _config() -> Config:
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "alembic"))
    return config


def _run(database_url: str, operation, revision: str) -> None:
    previous = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = database_url
    try:
        operation(_config(), revision)
    finally:
        if previous is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = previous


def _upgrade(database_url: str, revision: str) -> None:
    _run(database_url, command.upgrade, revision)


def _tables(database_url: str) -> set[str]:
    engine = create_engine(database_url)
    try:
        return set(inspect(engine).get_table_names())
    finally:
        engine.dispose()


def _version(database_url: str) -> str:
    engine = create_engine(database_url)
    try:
        with engine.connect() as connection:
            return connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
    finally:
        engine.dispose()


def _versions(database_url: str) -> set[str]:
    engine = create_engine(database_url)
    try:
        with engine.connect() as connection:
            return set(connection.execute(text("SELECT version_num FROM alembic_version")).scalars())
    finally:
        engine.dispose()


def _test_normalized_type(column_type, dialect_name=None) -> tuple[str, object]:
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


def _test_normalized_default(value) -> tuple[str, object] | None:
    if value is None:
        return None
    text = str(value).strip()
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


def _test_has_predicate(value) -> bool:
    if value is None:
        return False
    if isinstance(value, bool):
        return value
    if isinstance(value, (str, bytes)):
        return bool(value.strip())
    return str(value).strip() != ""


def _test_index_partial(index) -> bool:
    if _test_has_predicate(index.get("where")):
        return True
    for key, value in (index.get("dialect_options") or {}).items():
        if (key == "where" or str(key).endswith("_where")) and _test_has_predicate(value):
            return True
    return False


def _assert_understanding_structure(inspector) -> None:
    assert UNDERSTANDING_TABLES <= set(inspector.get_table_names())
    default_schema = getattr(inspector, "default_schema_name", None)
    dialect_name = getattr(getattr(inspector, "dialect", None), "name", None)
    for table, columns in EXPECTED_COLUMNS.items():
        reflected_columns = {column["name"]: column for column in inspector.get_columns(table)}
        assert set(reflected_columns) == columns
        for name in columns:
            column = reflected_columns[name]
            assert bool(column.get("nullable")) is EXPECTED_NULLABLE[table][name]
            assert _test_normalized_type(column.get("type"), dialect_name) == EXPECTED_TYPES[table][name]
            assert _test_normalized_default(column.get("default")) == (
                EXPECTED_REFLECTED_DEFAULTS[table].get(name)
            )
        pk = inspector.get_pk_constraint(table) or {}
        assert list(pk.get("constrained_columns") or []) == ["id"]
        foreign_keys = {}
        for foreign_key in inspector.get_foreign_keys(table):
            referred_schema = foreign_key.get("referred_schema")
            assert referred_schema is None or referred_schema == default_schema
            foreign_keys[tuple(foreign_key.get("constrained_columns") or ())] = (
                foreign_key.get("referred_table"),
                tuple(foreign_key.get("referred_columns") or ()),
                str((foreign_key.get("options") or {}).get("ondelete") or "").upper(),
            )
        assert foreign_keys == EXPECTED_FOREIGN_KEYS[table]
        indexes = {
            index["name"]: index for index in inspector.get_indexes(table) if index.get("name")
        }
        for name, expected_columns in EXPECTED_INDEXES[table].items():
            assert name in indexes
            index = indexes[name]
            assert tuple(index.get("column_names") or ()) == expected_columns
            assert bool(index.get("unique")) is False
            assert _test_index_partial(index) is False
        uniques = {
            frozenset(constraint["column_names"])
            for constraint in inspector.get_unique_constraints(table)
        }
        assert uniques == EXPECTED_UNIQUES[table]


def _assert_understanding_schema(database_url: str) -> None:
    engine = create_engine(database_url)
    try:
        _assert_understanding_structure(inspect(engine))
    finally:
        engine.dispose()


def _schema_fingerprint(database_url: str) -> dict[str, object]:
    engine = create_engine(database_url)
    try:
        inspector = inspect(engine)
        fingerprint = {}
        for table in sorted(set(inspector.get_table_names()) - {"alembic_version"}):
            pk = inspector.get_pk_constraint(table) or {}
            fingerprint[table] = (
                tuple(
                    (column["name"], str(column["type"]), bool(column.get("nullable")), column.get("default"))
                    for column in inspector.get_columns(table)
                ),
                tuple(pk.get("constrained_columns") or ()),
                tuple(sorted(
                    (
                        tuple(foreign_key.get("constrained_columns") or ()),
                        foreign_key.get("referred_table"),
                        tuple(foreign_key.get("referred_columns") or ()),
                        str((foreign_key.get("options") or {}).get("ondelete") or "").upper(),
                    )
                    for foreign_key in inspector.get_foreign_keys(table)
                )),
                tuple(sorted(
                    tuple(sorted(constraint["column_names"]))
                    for constraint in inspector.get_unique_constraints(table)
                )),
                tuple(sorted(
                    (index["name"], tuple(index["column_names"]), bool(index.get("unique")))
                    for index in inspector.get_indexes(table)
                )),
            )
        return fingerprint
    finally:
        engine.dispose()


def _corrupt_missing_table(database_url: str) -> None:
    engine = create_engine(database_url)
    with engine.begin() as connection:
        connection.execute(text("DROP TABLE knowledge_revision_evidence"))
    engine.dispose()


def _corrupt_missing_column(database_url: str) -> None:
    engine = create_engine(database_url)
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE knowledge_document_blocks DROP COLUMN locator_json"))
    engine.dispose()


def _corrupt_missing_index(database_url: str) -> None:
    engine = create_engine(database_url)
    with engine.begin() as connection:
        connection.execute(text("DROP INDEX ix_knowledge_understanding_runs_state"))
    engine.dispose()


def _corrupt_partial_index(database_url: str) -> None:
    engine = create_engine(database_url)
    with engine.begin() as connection:
        connection.execute(text("DROP INDEX ix_knowledge_document_blocks_content_hash"))
        connection.execute(text(
            "CREATE INDEX ix_knowledge_document_blocks_content_hash "
            "ON knowledge_document_blocks (content_hash) WHERE content_hash IS NOT NULL"
        ))
    engine.dispose()


def _rebuild_understanding_runs(
    database_url: str,
    *,
    model_type: str = "VARCHAR(120)",
    state_default: str | None = "'queued'",
    prompt_default: str | None = "'knowledge-card-v1'",
) -> None:
    state_clause = f" DEFAULT {state_default}" if state_default is not None else ""
    prompt_clause = f" DEFAULT {prompt_default}" if prompt_default is not None else ""
    engine = create_engine(database_url)
    with engine.begin() as connection:
        connection.execute(text("DROP TABLE knowledge_understanding_runs"))
        connection.execute(text(f"""
            CREATE TABLE knowledge_understanding_runs (
                id VARCHAR(36) NOT NULL PRIMARY KEY,
                document_version_id VARCHAR(36) NOT NULL,
                input_hash VARCHAR(64) NOT NULL,
                state VARCHAR(24){state_clause} NOT NULL,
                model {model_type},
                prompt_version VARCHAR(32){prompt_clause} NOT NULL,
                output_json TEXT,
                error TEXT,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
                completed_at DATETIME,
                FOREIGN KEY(document_version_id) REFERENCES source_document_versions(id)
                    ON DELETE CASCADE
            )
        """))
        connection.execute(text(
            "CREATE INDEX ix_knowledge_understanding_runs_document_version_id "
            "ON knowledge_understanding_runs (document_version_id)"
        ))
        connection.execute(text(
            "CREATE INDEX ix_knowledge_understanding_runs_input_hash "
            "ON knowledge_understanding_runs (input_hash)"
        ))
        connection.execute(text(
            "CREATE INDEX ix_knowledge_understanding_runs_state "
            "ON knowledge_understanding_runs (state)"
        ))
    engine.dispose()


def _corrupt_wrong_type_length(database_url: str) -> None:
    _rebuild_understanding_runs(database_url, model_type="VARCHAR(10)")


def _corrupt_wrong_server_default(database_url: str) -> None:
    _rebuild_understanding_runs(database_url, state_default="'pending'")


def _corrupt_missing_server_default(database_url: str) -> None:
    _rebuild_understanding_runs(database_url, state_default=None)


def _rebuild_subject_links(
    database_url: str, *, primary_key: bool, unique: bool, subject_cascade: bool
) -> None:
    id_definition = "id VARCHAR(36) NOT NULL PRIMARY KEY" if primary_key else "id VARCHAR(36) NOT NULL"
    unique_definition = (
        ", CONSTRAINT uq_revision_subject_link UNIQUE (revision_id, subject_entry_id)"
        if unique else ""
    )
    cascade = " ON DELETE CASCADE" if subject_cascade else ""
    engine = create_engine(database_url)
    with engine.begin() as connection:
        connection.execute(text("DROP TABLE knowledge_revision_subject_links"))
        connection.execute(text(f"""
            CREATE TABLE knowledge_revision_subject_links (
                {id_definition},
                revision_id VARCHAR(36) NOT NULL,
                subject_entry_id INTEGER NOT NULL,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
                FOREIGN KEY(revision_id) REFERENCES knowledge_revisions(id) ON DELETE CASCADE,
                FOREIGN KEY(subject_entry_id) REFERENCES knowledge_entries(id){cascade}{unique_definition}
            )
        """))
        connection.execute(text(
            "CREATE INDEX ix_knowledge_revision_subject_links_revision_id "
            "ON knowledge_revision_subject_links (revision_id)"
        ))
        connection.execute(text(
            "CREATE INDEX ix_knowledge_revision_subject_links_subject_entry_id "
            "ON knowledge_revision_subject_links (subject_entry_id)"
        ))
    engine.dispose()


def _corrupt_missing_primary_key(database_url: str) -> None:
    _rebuild_subject_links(database_url, primary_key=False, unique=True, subject_cascade=True)


def _corrupt_missing_unique(database_url: str) -> None:
    _rebuild_subject_links(database_url, primary_key=True, unique=False, subject_cascade=True)


def _corrupt_missing_cascade(database_url: str) -> None:
    _rebuild_subject_links(database_url, primary_key=True, unique=True, subject_cascade=False)


CORRUPTIONS = [
    pytest.param(_corrupt_missing_table, "knowledge_revision_evidence: missing table", id="missing-table"),
    pytest.param(_corrupt_missing_column, "knowledge_document_blocks: missing columns locator_json", id="missing-column"),
    pytest.param(_corrupt_missing_index, "ix_knowledge_understanding_runs_state", id="missing-index"),
    pytest.param(_corrupt_partial_index, "ix_knowledge_document_blocks_content_hash must not be partial", id="partial-index"),
    pytest.param(_corrupt_wrong_type_length, "knowledge_understanding_runs.model: type mismatch", id="wrong-type-length"),
    pytest.param(_corrupt_wrong_server_default, "knowledge_understanding_runs.state: server default mismatch", id="wrong-server-default"),
    pytest.param(_corrupt_missing_server_default, "knowledge_understanding_runs.state: server default mismatch", id="missing-server-default"),
    pytest.param(_corrupt_missing_primary_key, "primary key mismatch", id="missing-primary-key"),
    pytest.param(_corrupt_missing_unique, "unique constraints mismatch", id="missing-unique"),
    pytest.param(_corrupt_missing_cascade, "foreign keys or ondelete mismatch", id="missing-cascade"),
]


def _load_merge_migration_module():
    path = (
        ROOT / "alembic" / "versions"
        / "d4f1a8c2b7e9_merge_knowledge_understanding_and_guideloop.py"
    )
    spec = importlib.util.spec_from_file_location("d4f_merge_guard_contract", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _pg_style_columns(table, columns):
    result = []
    for column in columns:
        item = dict(column)
        if item["name"] in {"created_at", "completed_at"}:
            item["type"] = sa.TIMESTAMP(timezone=True)
        if item.get("default") is not None:
            if item["name"] == "created_at":
                item["default"] = "now()"
            elif item["name"] == "block_type":
                item["default"] = "'text'::character varying"
            elif item["name"] == "state":
                item["default"] = "'queued'::character varying"
            elif item["name"] == "prompt_version":
                item["default"] = "'knowledge-card-v1'::character varying"
        result.append(item)
    return result


class _PostgresDialect:
    name = "postgresql"


class _PostgresStyleInspector:
    def __init__(
        self,
        base,
        *,
        column_mutator=None,
        default_schema_name="public",
        fk_schema="public",
        cross_schema=None,
        partial_index_names=(),
        top_level_where_names=(),
        drop_index_names=(),
        include_implicit_unique=True,
    ):
        self._base = base
        self.dialect = _PostgresDialect()
        self._column_mutator = column_mutator
        self._default_schema_name = default_schema_name
        self._fk_schema = fk_schema
        self._cross_schema = dict(cross_schema or {})
        self._partial_index_names = set(partial_index_names)
        self._top_level_where_names = set(top_level_where_names)
        self._drop_index_names = set(drop_index_names)
        self._include_implicit_unique = include_implicit_unique
        self.foreign_key_calls = []

    @property
    def default_schema_name(self):
        return self._default_schema_name

    def get_table_names(self):
        return list(self._base.get_table_names())

    def get_columns(self, table):
        columns = [dict(column) for column in self._base.get_columns(table)]
        if self._column_mutator is not None:
            columns = self._column_mutator(table, columns)
        return columns

    def get_pk_constraint(self, table):
        return self._base.get_pk_constraint(table)

    def get_unique_constraints(self, table):
        return self._base.get_unique_constraints(table)

    def get_foreign_keys(self, table, **kwargs):
        self.foreign_key_calls.append(dict(kwargs))
        ignore_search_path = kwargs.get("postgresql_ignore_search_path") is True
        foreign_keys = []
        for foreign_key in self._base.get_foreign_keys(table):
            item = dict(foreign_key)
            item["options"] = dict(item.get("options") or {})
            constrained = tuple(item.get("constrained_columns") or ())
            schema = self._cross_schema.get((table, constrained), self._fk_schema)
            if not ignore_search_path and schema not in (None, self._default_schema_name):
                schema = None
            item["referred_schema"] = schema
            foreign_keys.append(item)
        return foreign_keys

    def get_indexes(self, table):
        indexes = []
        for index in self._base.get_indexes(table):
            if index.get("name") in self._drop_index_names:
                continue
            item = {key: value for key, value in index.items() if key != "dialect_options"}
            if item.get("name") in self._partial_index_names:
                item["dialect_options"] = {
                    "postgresql_where": sa.text("content_hash IS NOT NULL")
                }
            if item.get("name") in self._top_level_where_names:
                item["where"] = sa.text("content_hash IS NOT NULL")
            indexes.append(item)
        if self._include_implicit_unique and table in IMPLICIT_UNIQUE_INDEXES:
            indexes.append(dict(IMPLICIT_UNIQUE_INDEXES[table]))
        return indexes


def test_revision_graph_keeps_historical_e91_and_merges_master_head() -> None:
    script = ScriptDirectory.from_config(_config())
    assert script.get_heads() == [CURRENT_HEAD]
    assert set(script.get_revision(CURRENT_HEAD).down_revision) == {OPERATIONS_HEAD, CLAIM_HEAD}
    assert script.get_revision(OPERATIONS_HEAD).down_revision == PRIOR_HEAD
    assert script.get_revision(CLAIM_HEAD).down_revision == "f8a1b2c3d4e5"
    assert script.get_revision(PRIOR_HEAD).down_revision == "f8a1b2c3d4e5"
    assert script.get_revision("f8a1b2c3d4e5").down_revision == "e7d4a8b1c2f3"
    assert script.get_revision("e7d4a8b1c2f3").down_revision == "f3e9a712bd40"
    assert script.get_revision("c54a6d2938e1").down_revision == "b6d17e3c42a8"
    assert script.get_revision("b6d17e3c42a8").down_revision == "a7c5e02d19f4"
    assert script.get_revision("a7c5e02d19f4").down_revision == MERGE_REVISION

    e91 = script.get_revision(E91_HEAD)
    assert e91 is not None
    assert e91.revision == E91_HEAD
    assert e91.down_revision == "d12a77c0e40e"
    e91_source = Path(e91.path).read_text(encoding="utf-8")
    assert 'revision: str = "e91b4f7a23cd"' in e91_source
    assert 'down_revision: Union[str, None] = "d12a77c0e40e"' in e91_source
    assert hashlib.sha256(Path(e91.path).read_bytes()).hexdigest() == (
        "e986f647e00b36c27348b8029571f8b45f46406d518236c00be92a20c7f2f8e3"
    )

    merge = script.get_revision(MERGE_REVISION)
    assert merge is not None
    assert set(merge.down_revision) == {MASTER_HEAD, E91_HEAD}
    assert script.get_revision(MASTER_HEAD).down_revision == "bd17a3f492c0"


def test_models_expose_understanding_tables_without_overwriting_existing_models() -> None:
    from app.db.base import Base
    from app.models import (
        DocumentBlock,
        RevisionEvidence,
        RevisionSubjectLink,
        UnderstandingRun,
    )

    expected = {
        DocumentBlock: "knowledge_document_blocks",
        UnderstandingRun: "knowledge_understanding_runs",
        RevisionEvidence: "knowledge_revision_evidence",
        RevisionSubjectLink: "knowledge_revision_subject_links",
    }
    for model, table_name in expected.items():
        assert model.__tablename__ == table_name
        assert table_name in Base.metadata.tables
    assert "guide_loop_revisions" in Base.metadata.tables
    assert "knowledge_import_batches" in Base.metadata.tables


def test_understanding_models_match_migration_structure_and_server_defaults(tmp_path) -> None:
    from app.models import (
        DocumentBlock,
        RevisionEvidence,
        RevisionSubjectLink,
        UnderstandingRun,
    )

    models = {
        DocumentBlock: "knowledge_document_blocks",
        UnderstandingRun: "knowledge_understanding_runs",
        RevisionEvidence: "knowledge_revision_evidence",
        RevisionSubjectLink: "knowledge_revision_subject_links",
    }
    for model, table_name in models.items():
        table = model.__table__
        assert {column.name for column in table.columns} == EXPECTED_COLUMNS[table_name]
        assert [column.name for column in table.primary_key.columns] == ["id"]
        for column in table.columns:
            assert bool(column.nullable) is EXPECTED_NULLABLE[table_name][column.name]
        foreign_keys = {
            (foreign_key.parent.name,): (
                foreign_key.column.table.name,
                (foreign_key.column.name,),
                (foreign_key.ondelete or "").upper(),
            )
            for foreign_key in table.foreign_keys
        }
        assert foreign_keys == EXPECTED_FOREIGN_KEYS[table_name]
        uniques = {
            frozenset(constraint.columns.keys())
            for constraint in table.constraints
            if isinstance(constraint, UniqueConstraint)
        }
        assert uniques == EXPECTED_UNIQUES[table_name]
        indexes = {
            index.name: (tuple(column.name for column in index.columns), bool(index.unique))
            for index in table.indexes
        }
        assert indexes == {
            name: (columns, False) for name, columns in EXPECTED_INDEXES[table_name].items()
        }
        server_defaults = {
            column.name: str(column.server_default.arg) if column.server_default is not None else None
            for column in table.columns
        }
        expected_defaults = EXPECTED_SERVER_DEFAULTS[table_name]
        assert {
            name: value for name, value in server_defaults.items() if value is not None
        } == expected_defaults

    database_url = f"sqlite:///{tmp_path / 'defaults.db'}"
    _upgrade(database_url, "head")
    engine = create_engine(database_url)
    try:
        with engine.begin() as connection:
            connection.execute(text("""
                INSERT INTO source_documents (id, name, created_at)
                VALUES ('doc-defaults', 'guide.docx', '2026-01-01 00:00:00')
            """))
            connection.execute(text("""
                INSERT INTO source_document_versions
                    (id, document_id, sha256, storage_path, original_filename, mime_type, parse_status, created_at)
                VALUES ('ver-defaults', 'doc-defaults', 'sha', 'guide.docx', 'guide.docx', 'application/pdf',
                    'parsed', '2026-01-01 00:00:00')
            """))
        with Session(engine) as session:
            block = DocumentBlock(
                id="block-defaults",
                document_version_id="ver-defaults",
                block_index=1,
                content="灵山大佛是景区地标。",
                content_hash="hash-defaults",
            )
            run = UnderstandingRun(
                id="run-defaults",
                document_version_id="ver-defaults",
                input_hash="input-defaults",
            )
            session.add_all([block, run])
            session.commit()
            session.expire_all()
            stored_block = session.get(DocumentBlock, "block-defaults")
            stored_run = session.get(UnderstandingRun, "run-defaults")
            assert stored_block is not None
            assert stored_run is not None
            assert stored_block.block_type == "text"
            assert stored_run.state == "queued"
            assert stored_run.prompt_version == "knowledge-card-v1"
            assert stored_block.created_at is not None
            assert stored_run.created_at is not None
    finally:
        engine.dispose()


@pytest.mark.parametrize("previous", [OPERATIONS_HEAD, CLAIM_HEAD])
def test_submission_upgrade_from_either_history(tmp_path, monkeypatch, previous) -> None:
    database_url = f"sqlite:///{tmp_path / 'prior.db'}"
    monkeypatch.setenv("DATABASE_URL", database_url)
    _upgrade(database_url, previous)
    _upgrade(database_url, "head")
    assert _versions(database_url) == {CURRENT_HEAD}
    engine = create_engine(database_url)
    try:
        inspector = inspect(engine)
        assert "knowledge_claim_reviews" in inspector.get_table_names()
        assert "verification_log_id" in {c["name"] for c in inspector.get_columns("knowledge_blind_spots")}
        assert "ix_chat_logs_created_at" in {i["name"] for i in inspector.get_indexes("chat_logs")}
    finally:
        engine.dispose()


def test_empty_database_upgrades_to_single_head_idempotently(tmp_path, monkeypatch) -> None:
    database_url = f"sqlite:///{tmp_path / 'empty.db'}"
    monkeypatch.setenv("DATABASE_URL", database_url)

    _upgrade(database_url, "head")
    assert _version(database_url) == CURRENT_HEAD
    _assert_understanding_schema(database_url)

    before = _tables(database_url)
    _upgrade(database_url, "head")
    assert _version(database_url) == CURRENT_HEAD
    assert _tables(database_url) == before


def test_master_head_upgrade_adds_understanding_tables_and_preserves_data(tmp_path, monkeypatch) -> None:
    database_url = f"sqlite:///{tmp_path / 'master.db'}"
    monkeypatch.setenv("DATABASE_URL", database_url)

    _upgrade(database_url, MASTER_HEAD)
    assert _version(database_url) == MASTER_HEAD
    assert not (UNDERSTANDING_TABLES & _tables(database_url))
    engine = create_engine(database_url)
    with engine.begin() as connection:
        connection.execute(text("""
            INSERT INTO knowledge_entries
                (id, title, category, content, source, aliases, metadata_json, created_at, updated_at)
            VALUES (47, '灵山大佛', '景点信息', '原有讲解', '导览手册', '', NULL,
                '2026-01-01 00:00:00', '2026-01-01 00:00:00')
        """))
    engine.dispose()

    _upgrade(database_url, "head")
    assert _version(database_url) == CURRENT_HEAD
    _assert_understanding_schema(database_url)
    engine = create_engine(database_url)
    try:
        with engine.connect() as connection:
            assert connection.execute(
                text("SELECT content FROM knowledge_entries WHERE id = 47")
            ).scalar_one() == "原有讲解"
    finally:
        engine.dispose()

    _upgrade(database_url, "head")
    assert _version(database_url) == CURRENT_HEAD


def test_e91_head_upgrade_adds_master_tables_and_preserves_data(tmp_path, monkeypatch) -> None:
    database_url = f"sqlite:///{tmp_path / 'e91.db'}"
    monkeypatch.setenv("DATABASE_URL", database_url)

    _upgrade(database_url, E91_HEAD)
    assert _version(database_url) == E91_HEAD
    _assert_understanding_schema(database_url)
    assert "guide_loop_revisions" not in _tables(database_url)
    engine = create_engine(database_url)
    with engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO source_documents (id, name, created_at) VALUES ('doc-1', 'guide.docx', '2026-01-01 00:00:00')"
        ))
        connection.execute(text("""
            INSERT INTO source_document_versions
                (id, document_id, sha256, storage_path, original_filename, mime_type, parse_status, created_at)
            VALUES ('ver-1', 'doc-1', 'aaaa', 'guide.docx', 'guide.docx', 'application/pdf', 'parsed',
                '2026-01-01 00:00:00')
        """))
        connection.execute(text("""
            INSERT INTO knowledge_document_blocks
                (id, document_version_id, block_index, block_type, content, content_hash, created_at)
            VALUES ('block-1', 'ver-1', 1, 'text', '灵山大佛是景区地标。', 'bbbb', '2026-01-01 00:00:00')
        """))
    engine.dispose()

    _upgrade(database_url, "head")
    assert _version(database_url) == CURRENT_HEAD
    tables = _tables(database_url)
    assert "guide_loop_revisions" in tables
    _assert_understanding_schema(database_url)
    engine = create_engine(database_url)
    try:
        with engine.connect() as connection:
            assert connection.execute(
                text("SELECT content FROM knowledge_document_blocks WHERE id = 'block-1'")
            ).scalar_one() == "灵山大佛是景区地标。"
            assert "knowledge_entry_id" in {
                column["name"] for column in inspect(connection).get_columns("guide_loop_revisions")
            }
    finally:
        engine.dispose()

    _upgrade(database_url, "head")
    assert _version(database_url) == CURRENT_HEAD


def test_split_and_merged_histories_converge_to_identical_schema(tmp_path) -> None:
    fingerprints = {}
    for name, starting_revision in (
        ("empty", None),
        ("common_ancestor", COMMON_ANCESTOR),
        ("master_head", MASTER_HEAD),
        ("e91_head", E91_HEAD),
    ):
        database_url = f"sqlite:///{tmp_path / f'{name}.db'}"
        if starting_revision:
            _upgrade(database_url, starting_revision)
        _upgrade(database_url, "head")
        assert _version(database_url) == CURRENT_HEAD
        _assert_understanding_schema(database_url)
        fingerprints[name] = _schema_fingerprint(database_url)
    expected = fingerprints.pop("empty")
    assert fingerprints == {name: expected for name in fingerprints}


@pytest.mark.parametrize("corrupt,pattern", CORRUPTIONS)
def test_merge_guard_rejects_incomplete_e91_schema(tmp_path, corrupt, pattern) -> None:
    database_url = f"sqlite:///{tmp_path / 'broken-e91.db'}"
    _upgrade(database_url, E91_HEAD)
    corrupt(database_url)
    with pytest.raises(RuntimeError, match=pattern) as exc_info:
        _upgrade(database_url, "head")
    assert "Incomplete knowledge understanding schema after merge" in str(exc_info.value)
    assert MERGE_REVISION not in _versions(database_url)


@pytest.mark.parametrize("corrupt,pattern", CORRUPTIONS)
def test_check_schema_head_rejects_corrupted_existing_head(tmp_path, corrupt, pattern) -> None:
    from app.core.config import Settings
    from app.db import deployment

    database_path = tmp_path / "corrupted-head.db"
    database_url = f"sqlite:///{database_path}"
    settings = Settings(database_url=f"sqlite+aiosqlite:///{database_path}")
    deployment.migrate_database(settings)
    assert deployment.check_schema_head(settings) == CURRENT_HEAD
    corrupt(database_url)
    with pytest.raises(RuntimeError, match=pattern) as exc_info:
        deployment.check_schema_head(settings)
    assert "Incomplete knowledge understanding schema at head" in str(exc_info.value)


def test_merge_guard_does_not_mask_schema_inspection_failure(tmp_path, monkeypatch) -> None:
    import sqlalchemy

    database_url = f"sqlite:///{tmp_path / 'inspection-denied.db'}"
    _upgrade(database_url, MASTER_HEAD)

    def denied(*_args, **_kwargs):
        raise PermissionError("schema inspection denied")

    monkeypatch.setattr(sqlalchemy, "inspect", denied)
    with pytest.raises(PermissionError, match="schema inspection denied"):
        _upgrade(database_url, "head")


def test_guards_share_schema_contract() -> None:
    from app.db import deployment

    migration = _load_merge_migration_module()
    assert migration._UNDERSTANDING_SCHEMA == deployment._UNDERSTANDING_SCHEMA


def test_postgres_style_reflection_is_accepted_by_both_guards(tmp_path) -> None:
    from app.db import deployment

    migration = _load_merge_migration_module()
    database_url = f"sqlite:///{tmp_path / 'postgres-style.db'}"
    _upgrade(database_url, "head")
    engine = create_engine(database_url)
    try:
        inspector = _PostgresStyleInspector(
            inspect(engine),
            column_mutator=_pg_style_columns,
        )
        assert deployment._knowledge_understanding_schema_problems(inspector) == []
        assert inspector.foreign_key_calls
        assert all(
            call.get("postgresql_ignore_search_path") is True
            for call in inspector.foreign_key_calls
        )
        inspector.foreign_key_calls.clear()
        assert migration._understanding_schema_problems(inspector) == []
        assert inspector.foreign_key_calls
        assert all(
            call.get("postgresql_ignore_search_path") is True
            for call in inspector.foreign_key_calls
        )
        _assert_understanding_structure(inspector)
    finally:
        engine.dispose()


def test_postgres_style_reflection_rejects_mismatches_in_both_guards(tmp_path) -> None:
    from app.db import deployment

    migration = _load_merge_migration_module()
    guards = (
        deployment._knowledge_understanding_schema_problems,
        migration._understanding_schema_problems,
    )
    database_url = f"sqlite:///{tmp_path / 'postgres-style-mismatch.db'}"
    _upgrade(database_url, "head")
    engine = create_engine(database_url)
    try:
        base = inspect(engine)

        missing_index = _PostgresStyleInspector(
            base,
            column_mutator=_pg_style_columns,
            drop_index_names={"ix_knowledge_understanding_runs_state"},
        )
        for guard in guards:
            assert any(
                "ix_knowledge_understanding_runs_state" in problem
                for problem in guard(missing_index)
            )

        cross_schema = _PostgresStyleInspector(
            base,
            column_mutator=_pg_style_columns,
            cross_schema={("knowledge_revision_evidence", ("revision_id",)): "other_schema"},
        )
        for guard in guards:
            assert any(
                "cross-schema foreign key" in problem and "other_schema" in problem
                for problem in guard(cross_schema)
            )

        partial_index = _PostgresStyleInspector(
            base,
            column_mutator=_pg_style_columns,
            partial_index_names={"ix_knowledge_document_blocks_content_hash"},
        )
        top_level_partial = _PostgresStyleInspector(
            base,
            column_mutator=_pg_style_columns,
            top_level_where_names={"ix_knowledge_document_blocks_content_hash"},
        )
        for guard in guards:
            assert any(
                "ix_knowledge_document_blocks_content_hash must not be partial" in problem
                for problem in guard(partial_index)
            )
            assert any(
                "ix_knowledge_document_blocks_content_hash must not be partial" in problem
                for problem in guard(top_level_partial)
            )

        def mutator_for(table_name, column_name, **changes):
            def mutate(table, columns):
                result = _pg_style_columns(table, columns)
                if table == table_name:
                    for column in result:
                        if column["name"] == column_name:
                            column.update(changes)
                return result
            return mutate

        wrong_type = _PostgresStyleInspector(
            base,
            column_mutator=mutator_for("knowledge_understanding_runs", "model", type=sa.VARCHAR(10)),
        )
        smallint_type = _PostgresStyleInspector(
            base,
            column_mutator=mutator_for(
                "knowledge_revision_subject_links", "subject_entry_id", type=sa.SMALLINT()
            ),
        )
        bigint_type = _PostgresStyleInspector(
            base,
            column_mutator=mutator_for(
                "knowledge_document_blocks", "block_index", type=sa.BIGINT()
            ),
        )
        char_type = _PostgresStyleInspector(
            base,
            column_mutator=mutator_for("knowledge_document_blocks", "id", type=sa.CHAR(36)),
        )
        no_timezone = _PostgresStyleInspector(
            base,
            column_mutator=mutator_for(
                "knowledge_document_blocks", "created_at", type=sa.TIMESTAMP(timezone=False)
            ),
        )
        wrong_default = _PostgresStyleInspector(
            base,
            column_mutator=mutator_for(
                "knowledge_understanding_runs", "state",
                default="'pending'::character varying",
            ),
        )
        concatenated_default = _PostgresStyleInspector(
            base,
            column_mutator=mutator_for(
                "knowledge_understanding_runs", "state",
                default="'queued'::character varying || 'evil'",
            ),
        )
        unknown_cast_default = _PostgresStyleInspector(
            base,
            column_mutator=mutator_for(
                "knowledge_understanding_runs", "state",
                default="'queued'::integer",
            ),
        )
        missing_default = _PostgresStyleInspector(
            base,
            column_mutator=mutator_for("knowledge_understanding_runs", "state", default=None),
        )
        for guard in guards:
            assert any(
                "knowledge_understanding_runs.model: type mismatch" in problem
                for problem in guard(wrong_type)
            )
            assert any(
                "knowledge_revision_subject_links.subject_entry_id: type mismatch" in problem
                for problem in guard(smallint_type)
            )
            assert any(
                "knowledge_document_blocks.block_index: type mismatch" in problem
                for problem in guard(bigint_type)
            )
            assert any(
                "knowledge_document_blocks.id: type mismatch" in problem
                for problem in guard(char_type)
            )
            assert any(
                "knowledge_document_blocks.created_at: type mismatch" in problem
                for problem in guard(no_timezone)
            )
            assert any(
                "knowledge_understanding_runs.state: server default mismatch" in problem
                for problem in guard(wrong_default)
            )
            assert any(
                "knowledge_understanding_runs.state: server default mismatch" in problem
                for problem in guard(concatenated_default)
            )
            assert any(
                "knowledge_understanding_runs.state: server default mismatch" in problem
                for problem in guard(unknown_cast_default)
            )
            assert any(
                "knowledge_understanding_runs.state: server default mismatch" in problem
                for problem in guard(missing_default)
            )
    finally:
        engine.dispose()


def test_sqlite_failed_merge_reports_multiple_heads_and_recovers_without_stamp(tmp_path) -> None:
    from app.core.config import Settings
    from app.db import deployment

    database_path = tmp_path / "recover.sqlite"
    database_url = f"sqlite:///{database_path}"
    settings = Settings(database_url=f"sqlite+aiosqlite:///{database_path}")
    _upgrade(database_url, E91_HEAD)
    _corrupt_missing_index(database_url)
    with pytest.raises(RuntimeError, match="Incomplete knowledge understanding schema after merge"):
        _upgrade(database_url, "head")
    assert _versions(database_url) == {E91_HEAD, MASTER_HEAD}

    with pytest.raises(RuntimeError) as exc_info:
        deployment.check_schema_head(settings)
    message = str(exc_info.value)
    assert "not a single head" in message
    assert E91_HEAD in message and MASTER_HEAD in message
    assert "do not stamp" in message

    engine = create_engine(database_url)
    with engine.begin() as connection:
        connection.execute(text(
            "CREATE INDEX ix_knowledge_understanding_runs_state "
            "ON knowledge_understanding_runs (state)"
        ))
    engine.dispose()

    _upgrade(database_url, "head")
    assert _versions(database_url) == {CURRENT_HEAD}
    assert deployment.check_schema_head(settings) == CURRENT_HEAD
    _assert_understanding_schema(database_url)


def test_merge_guard_refuses_offline_sql_generation(tmp_path, monkeypatch) -> None:
    from alembic.util import CommandError

    migration = _load_merge_migration_module()

    class OfflineContext:
        @staticmethod
        def is_offline_mode():
            return True

    monkeypatch.setattr(migration, "context", OfflineContext())
    with pytest.raises(RuntimeError, match="requires an online schema inspection"):
        migration.upgrade()

    database_path = tmp_path / "offline.sqlite"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{database_path}")
    with pytest.raises((RuntimeError, CommandError), match="--sql mode|online schema inspection"):
        command.upgrade(_config(), "head", sql=True)
    assert not database_path.exists()


def test_check_schema_head_lists_all_repository_heads_when_ambiguous(tmp_path, monkeypatch) -> None:
    from app.core.config import Settings
    from app.db import deployment

    monkeypatch.setattr(ScriptDirectory, "get_heads", lambda self: ("head-a", "head-b"))
    with pytest.raises(RuntimeError, match="Expected one schema revision head; found 2: head-a, head-b"):
        deployment.check_schema_head(
            Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'unused.sqlite'}")
        )


def test_understanding_foreign_keys_and_cascades_enforced_with_sqlite_pragma(tmp_path) -> None:
    database_url = f"sqlite:///{tmp_path / 'foreign-keys.db'}"
    _upgrade(database_url, "head")
    engine = create_engine(database_url)

    @event.listens_for(engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    try:
        with engine.begin() as connection:
            assert connection.execute(text("PRAGMA foreign_keys")).scalar_one() == 1
            connection.execute(text("""
                INSERT INTO knowledge_entries
                    (id, title, category, content, source, aliases, metadata_json, created_at, updated_at)
                VALUES (5, '灵山大佛', '景点信息', '介绍', 'official', '', NULL,
                    '2026-01-01 00:00:00', '2026-01-01 00:00:00')
            """))
            connection.execute(text("""
                INSERT INTO source_documents (id, name, created_at)
                VALUES ('doc-fk', 'guide.docx', '2026-01-01 00:00:00')
            """))
            connection.execute(text("""
                INSERT INTO source_document_versions
                    (id, document_id, sha256, storage_path, original_filename, mime_type, parse_status, created_at)
                VALUES ('ver-fk', 'doc-fk', 'cccc', 'guide.docx', 'guide.docx', 'application/pdf', 'parsed',
                    '2026-01-01 00:00:00')
            """))
            connection.execute(text("""
                INSERT INTO knowledge_revisions
                    (id, knowledge_entry_id, title, category, content, source, aliases, created_at)
                VALUES ('rev-fk', 5, '灵山大佛', '景点信息', '介绍', 'official', '', '2026-01-01 00:00:00')
            """))
            connection.execute(text("""
                INSERT INTO knowledge_document_blocks
                    (id, document_version_id, block_index, content, content_hash, created_at)
                VALUES ('block-fk', 'ver-fk', 1, '灵山大佛是景区地标。', 'dddd', '2026-01-01 00:00:00')
            """))
            connection.execute(text("""
                INSERT INTO knowledge_understanding_runs
                    (id, document_version_id, input_hash, created_at)
                VALUES ('run-fk', 'ver-fk', 'eeee', '2026-01-01 00:00:00')
            """))
            connection.execute(text("""
                INSERT INTO knowledge_revision_evidence
                    (id, revision_id, document_block_id, quote, created_at)
                VALUES ('evidence-fk', 'rev-fk', 'block-fk', '灵山大佛是景区地标。', '2026-01-01 00:00:00')
            """))
            connection.execute(text("""
                INSERT INTO knowledge_revision_subject_links
                    (id, revision_id, subject_entry_id, created_at)
                VALUES ('link-fk', 'rev-fk', 5, '2026-01-01 00:00:00')
            """))

        with pytest.raises(IntegrityError):
            with engine.begin() as connection:
                connection.execute(text("""
                    INSERT INTO knowledge_revision_evidence
                        (id, revision_id, document_block_id, quote, created_at)
                    VALUES ('evidence-bad', 'missing-revision', 'block-fk', NULL, '2026-01-01 00:00:00')
                """))
        with pytest.raises(IntegrityError):
            with engine.begin() as connection:
                connection.execute(text("""
                    INSERT INTO knowledge_revision_subject_links
                        (id, revision_id, subject_entry_id, created_at)
                    VALUES ('link-bad', 'rev-fk', 9999, '2026-01-01 00:00:00')
                """))

        with engine.begin() as connection:
            connection.execute(text("DELETE FROM knowledge_revisions WHERE id = 'rev-fk'"))
        with engine.connect() as connection:
            assert connection.execute(text("SELECT COUNT(*) FROM knowledge_revision_evidence")).scalar_one() == 0
            assert connection.execute(text("SELECT COUNT(*) FROM knowledge_revision_subject_links")).scalar_one() == 0
            assert connection.execute(text("SELECT COUNT(*) FROM knowledge_document_blocks")).scalar_one() == 1
            assert connection.execute(text("SELECT COUNT(*) FROM knowledge_understanding_runs")).scalar_one() == 1

        with engine.begin() as connection:
            connection.execute(text("DELETE FROM source_document_versions WHERE id = 'ver-fk'"))
        with engine.connect() as connection:
            assert connection.execute(text("SELECT COUNT(*) FROM knowledge_document_blocks")).scalar_one() == 0
            assert connection.execute(text("SELECT COUNT(*) FROM knowledge_understanding_runs")).scalar_one() == 0
    finally:
        engine.dispose()
