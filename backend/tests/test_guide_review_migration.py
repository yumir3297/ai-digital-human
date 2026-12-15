"""Migration checks against disposable SQLite files, not deployment databases."""
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError


def migration_config(db_path):
    root = Path(__file__).resolve().parents[1]
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "alembic"))
    config.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    return config


@pytest.mark.parametrize("forked", [False, True])
def test_fork_index_migration_preserves_existing_rows(tmp_path, forked):
    db_path = tmp_path / "migration.db"
    engine = create_engine(f"sqlite:///{db_path}")
    with engine.begin() as conn:
        # This test starts from the relevant pre-migration schema; it does not
        # claim to test the complete historical Alembic chain.
        conn.execute(text("CREATE TABLE guide_package_review_records "
                          "(record_id TEXT PRIMARY KEY, package_id TEXT NOT NULL, "
                          "previous_record_hash TEXT, record_hash TEXT NOT NULL)"))
        conn.execute(text("INSERT INTO guide_package_review_records VALUES ('root', 'p', NULL, 'r')"))
        if forked:
            conn.execute(text("INSERT INTO guide_package_review_records VALUES ('other', 'p', NULL, 's')"))
    config = migration_config(db_path)
    command.stamp(config, "b7d4f2a91c60")
    if forked:
        with pytest.raises(IntegrityError):
            command.upgrade(config, "e2f9a4c61b08")
        with engine.connect() as conn:
            assert conn.execute(text("SELECT count(*) FROM guide_package_review_records")).scalar_one() == 2
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "b7d4f2a91c60"
    else:
        command.upgrade(config, "e2f9a4c61b08")
        names = {item["name"] for item in inspect(engine).get_indexes("guide_package_review_records")}
        assert {"uq_guide_review_root", "uq_guide_review_successor"} <= names
        with pytest.raises(IntegrityError):
            with engine.begin() as conn:
                conn.execute(text("INSERT INTO guide_package_review_records VALUES ('other', 'p', NULL, 's')"))
        with engine.connect() as conn:
            assert conn.execute(text("SELECT count(*) FROM guide_package_review_records")).scalar_one() == 1
    engine.dispose()
