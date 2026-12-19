"""Opt-in destructive-schema experiment for a disposable PostgreSQL database only."""
import asyncio
import hashlib
import os
import subprocess
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(not os.getenv('GUIDE_TEST_POSTGRES_URL') or not os.getenv('GUIDE_TEST_W02_REPO'), reason='requires disposable PostgreSQL and original W02 git repository')


def _historical_w02_source():
    # The branch name may have disappeared while the verified historical blob
    # remains in the object database. Never mutate the source repository.
    expected = '9fa9e78f05c452c9a35238bec347017f3550d499'
    source = subprocess.check_output(['git', 'cat-file', 'blob', expected], cwd=os.environ['GUIDE_TEST_W02_REPO'])
    assert hashlib.sha1(b'blob ' + str(len(source)).encode() + b'\0' + source).hexdigest() == expected
    return source


def test_w02_postgres_knowledge_migration_rollback_and_retry():
    url = make_url(os.environ['GUIDE_TEST_POSTGRES_URL'])
    assert url.drivername == 'postgresql+asyncpg'
    assert (url.database or '').startswith('guide_test_')
    assert not url.host and url.query.get('host', '').startswith('/private/tmp/')
    source = _historical_w02_source()
    versions = ROOT / 'alembic' / 'versions'
    names = ['b667a1ecf225_initial_schema.py', 'a1c7f2d9b4e0_add_visitor_memories.py', 'd7c4a81e5f20_add_tour_sessions.py', 'e9f4c2b8016a_add_tour_session_events.py']
    def load(code, label):
        namespace = {}
        exec(compile(code, label, 'exec'), namespace)
        return namespace['upgrade']
    upgrades = [load((versions / name).read_text(), name) for name in names]
    upgrades.append(load(source, 'original-w02-f1'))
    knowledge_upgrade = load((versions / 'c84d0f1a7b92_add_knowledge_workspace.py').read_text(), 'knowledge-c84')
    schema = 'w02_exp_' + uuid4().hex

    async def scenario():
        engine = create_async_engine(url)
        async with engine.connect() as conn:
            try:
                await conn.execute(text(f'CREATE SCHEMA "{schema}"'))
                await conn.execute(text(f'SET search_path TO "{schema}"'))
                await conn.commit()
                def invoke(sync, funcs):
                    with Operations.context(MigrationContext.configure(sync)):
                        for fn in funcs: fn()
                await conn.run_sync(invoke, upgrades)
                await conn.execute(text("INSERT INTO knowledge_entries (id,title,category,content,source,aliases,created_at,updated_at) VALUES (47,'test','test','original','test','',CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)"))
                await conn.execute(text("INSERT INTO knowledge_chunks (chunk_id,source_entry_id,chunk_index,title,category,content,source,created_at) VALUES ('c47',47,0,'test','test','chunk','test',CURRENT_TIMESTAMP)"))
                await conn.execute(text("INSERT INTO qa_cache_entries (normalized_query,answer,sources,expires_at,created_at) VALUES ('q','a','[]','2099-01-01',CURRENT_TIMESTAMP)"))
                await conn.commit()
                await conn.run_sync(invoke, [knowledge_upgrade])
                await conn.rollback()
                assert (await conn.execute(text("SELECT to_regclass('knowledge_revisions')"))).scalar_one() is None
                assert (await conn.execute(text('SELECT content FROM knowledge_entries WHERE id=47'))).scalar_one() == 'original'
                assert (await conn.execute(text("SELECT content FROM knowledge_chunks WHERE chunk_id='c47'"))).scalar_one() == 'chunk'
                assert (await conn.execute(text('SELECT count(*) FROM qa_cache_entries'))).scalar_one() == 1
                await conn.commit()
                await conn.run_sync(invoke, [knowledge_upgrade])
                row = (await conn.execute(text("SELECT e.published_revision_id, c.revision_id FROM knowledge_entries e JOIN knowledge_chunks c ON c.source_entry_id=e.id WHERE e.id=47"))).one()
                assert tuple(row) == ('legacy_47', 'legacy_47')
                assert (await conn.execute(text('SELECT count(*) FROM qa_cache_entries'))).scalar_one() == 0
                await conn.rollback()
            finally:
                await conn.rollback()
                await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
                await conn.commit()
        await engine.dispose()
    asyncio.run(scenario())


def test_w02_postgres_business_records_survive_knowledge_rollback_and_retry():
    url = make_url(os.environ['GUIDE_TEST_POSTGRES_URL'])
    assert url.drivername == 'postgresql+asyncpg'
    assert (url.database or '').startswith('guide_test_')
    assert not url.host and url.query.get('host', '').startswith('/private/tmp/')
    source = _historical_w02_source()
    versions = ROOT / 'alembic' / 'versions'
    names = ['b667a1ecf225_initial_schema.py', 'a1c7f2d9b4e0_add_visitor_memories.py', 'd7c4a81e5f20_add_tour_sessions.py', 'e9f4c2b8016a_add_tour_session_events.py']
    def load(code, label):
        namespace = {}
        exec(compile(code, label, 'exec'), namespace)
        return namespace['upgrade']
    upgrades = [load((versions / name).read_text(), name) for name in names]
    upgrades.append(load(source, 'original-w02-f1'))
    knowledge_upgrade = load((versions / 'c84d0f1a7b92_add_knowledge_workspace.py').read_text(), 'knowledge-c84')
    schema = 'w02_exp_' + uuid4().hex

    async def scenario():
        engine = create_async_engine(url)
        async with engine.connect() as conn:
            try:
                await conn.execute(text(f'CREATE SCHEMA "{schema}"'))
                await conn.execute(text(f'SET search_path TO "{schema}"'))
                await conn.commit()
                def invoke(sync, funcs):
                    with Operations.context(MigrationContext.configure(sync)):
                        for fn in funcs: fn()
                await conn.run_sync(invoke, upgrades)
                await conn.execute(text("INSERT INTO knowledge_entries (id,title,category,content,source,aliases,created_at,updated_at) VALUES (47,'test','test','original','test','',CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)"))
                await conn.execute(text("INSERT INTO knowledge_chunks (chunk_id,source_entry_id,chunk_index,title,category,content,source,created_at) VALUES ('c47',47,0,'test','test','chunk','test',CURRENT_TIMESTAMP)"))
                await conn.execute(text("INSERT INTO qa_cache_entries (normalized_query,answer,sources,expires_at,created_at) VALUES ('q','a','[]','2099-01-01',CURRENT_TIMESTAMP)"))
                await conn.execute(text("INSERT INTO tour_identities (id,credential_digest,expires_at) VALUES ('owner','digest','2099-01-01')"))
                await conn.execute(text("INSERT INTO tour_sessions (id,owner_id,site_id,title,status,version) VALUES ('tour','owner','site','visit','draft',1)"))
                await conn.execute(text("INSERT INTO tour_session_revisions (id,session_id,version,snapshot_json) VALUES ('rev','tour',1,'{}')"))
                await conn.execute(text("INSERT INTO tool_jobs (id,principal_type,principal_id,site_id,target_type,target_id,tool_name,tool_version,workflow_schema_version,input_json,input_digest,base_revision,deadline_at) VALUES ('job','visitor','owner','site','tour','tour','test','1','1','{}','digest',1,'2099-01-01')"))
                await conn.execute(text("INSERT INTO tool_steps (id,job_id,step_key,input_digest) VALUES ('step','job','step','digest')"))
                await conn.commit()
                await conn.run_sync(invoke, [knowledge_upgrade])
                await conn.rollback()
                assert (await conn.execute(text("SELECT to_regclass('knowledge_revisions')"))).scalar_one() is None
                assert (await conn.execute(text('SELECT content FROM knowledge_entries WHERE id=47'))).scalar_one() == 'original'
                assert (await conn.execute(text("SELECT content FROM knowledge_chunks WHERE chunk_id='c47'"))).scalar_one() == 'chunk'
                assert (await conn.execute(text('SELECT count(*) FROM qa_cache_entries'))).scalar_one() == 1
                assert (await conn.execute(text("SELECT s.owner_id, j.target_id, t.job_id FROM tour_sessions s JOIN tool_jobs j ON j.target_id=s.id JOIN tool_steps t ON t.job_id=j.id WHERE s.id='tour'"))).one() == ('owner', 'tour', 'job')
                await conn.commit()
                await conn.run_sync(invoke, [knowledge_upgrade])
                row = (await conn.execute(text("SELECT e.published_revision_id, c.revision_id FROM knowledge_entries e JOIN knowledge_chunks c ON c.source_entry_id=e.id WHERE e.id=47"))).one()
                assert tuple(row) == ('legacy_47', 'legacy_47')
                assert (await conn.execute(text('SELECT count(*) FROM qa_cache_entries'))).scalar_one() == 0
                assert (await conn.execute(text("SELECT s.owner_id, j.target_id, t.job_id FROM tour_sessions s JOIN tool_jobs j ON j.target_id=s.id JOIN tool_steps t ON t.job_id=j.id WHERE s.id='tour'"))).one() == ('owner', 'tour', 'job')
                await conn.rollback()
            finally:
                await conn.rollback()
                await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
                await conn.commit()
        await engine.dispose()
    asyncio.run(scenario())


def test_w02_postgres_candidate_full_recovery_rollback_and_retry():
    url = make_url(os.environ['GUIDE_TEST_POSTGRES_URL'])
    assert url.drivername == 'postgresql+asyncpg'
    assert (url.database or '').startswith('guide_test_')
    assert not url.host and url.query.get('host', '').startswith('/private/tmp/')
    source = _historical_w02_source()
    versions = ROOT / 'alembic' / 'versions'
    names = ['b667a1ecf225_initial_schema.py', 'a1c7f2d9b4e0_add_visitor_memories.py', 'd7c4a81e5f20_add_tour_sessions.py', 'e9f4c2b8016a_add_tour_session_events.py']
    def load(code, label):
        namespace = {}
        exec(compile(code, label, 'exec'), namespace)
        return namespace['upgrade']
    upgrades = [load((versions / name).read_text(), name) for name in names]
    upgrades.append(load(source, 'original-w02-f1'))
    knowledge_upgrade = load((versions / 'c84d0f1a7b92_add_knowledge_workspace.py').read_text(), 'knowledge-c84')
    import_upgrade = load((versions / 'd12a77c0e40e_add_knowledge_import_batches.py').read_text(), 'imports')
    progress_upgrade = load((versions / '5c81a1e74f2b_add_tour_progress_and_proposals.py').read_text(), 'progress')
    schema = 'w02_exp_' + uuid4().hex

    async def scenario():
        engine = create_async_engine(url)
        async with engine.connect() as conn:
            try:
                await conn.execute(text(f'CREATE SCHEMA "{schema}"'))
                await conn.execute(text(f'SET search_path TO "{schema}"'))
                await conn.commit()
                def invoke(sync, funcs):
                    with Operations.context(MigrationContext.configure(sync)):
                        for fn in funcs: fn()
                await conn.run_sync(invoke, upgrades)
                await conn.execute(text("INSERT INTO knowledge_entries (id,title,category,content,source,aliases,created_at,updated_at) VALUES (47,'test','test','original','test','',CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)"))
                await conn.execute(text("INSERT INTO knowledge_chunks (chunk_id,source_entry_id,chunk_index,title,category,content,source,created_at) VALUES ('c47',47,0,'test','test','chunk','test',CURRENT_TIMESTAMP)"))
                await conn.execute(text("INSERT INTO qa_cache_entries (normalized_query,answer,sources,expires_at,created_at) VALUES ('q','a','[]','2099-01-01',CURRENT_TIMESTAMP)"))
                await conn.execute(text("INSERT INTO tour_identities (id,credential_digest,expires_at) VALUES ('owner','digest','2099-01-01')"))
                await conn.execute(text("INSERT INTO tour_sessions (id,owner_id,site_id,title,status,version) VALUES ('tour','owner','site','visit','draft',1)"))
                await conn.execute(text("INSERT INTO tour_session_revisions (id,session_id,version,snapshot_json) VALUES ('rev','tour',1,'{}')"))
                await conn.execute(text("INSERT INTO tool_jobs (id,principal_type,principal_id,site_id,target_type,target_id,tool_name,tool_version,workflow_schema_version,input_json,input_digest,base_revision,deadline_at) VALUES ('job','visitor','owner','site','tour','tour','test','1','1','{}','digest',1,'2099-01-01')"))
                await conn.execute(text("INSERT INTO tool_steps (id,job_id,step_key,input_digest) VALUES ('step','job','step','digest')"))
                await conn.commit()
                await conn.run_sync(invoke, [knowledge_upgrade, import_upgrade, progress_upgrade])
                await conn.execute(text("ALTER TABLE itinerary_proposals ADD COLUMN base_snapshot_json TEXT NOT NULL DEFAULT '{}'"))
                await conn.execute(text("ALTER TABLE itinerary_proposals ADD COLUMN execution_job_id VARCHAR(36)"))
                await conn.execute(text("CREATE INDEX ix_itinerary_proposals_execution_job_id ON itinerary_proposals (execution_job_id)"))
                await conn.execute(text("ALTER TABLE chat_logs ADD COLUMN speech_metadata TEXT"))
                await conn.rollback()
                assert (await conn.execute(text("SELECT to_regclass('knowledge_revisions')"))).scalar_one() is None
                assert (await conn.execute(text('SELECT content FROM knowledge_entries WHERE id=47'))).scalar_one() == 'original'
                assert (await conn.execute(text("SELECT content FROM knowledge_chunks WHERE chunk_id='c47'"))).scalar_one() == 'chunk'
                assert (await conn.execute(text('SELECT count(*) FROM qa_cache_entries'))).scalar_one() == 1
                assert (await conn.execute(text("SELECT s.owner_id, j.target_id, t.job_id FROM tour_sessions s JOIN tool_jobs j ON j.target_id=s.id JOIN tool_steps t ON t.job_id=j.id WHERE s.id='tour'"))).one() == ('owner', 'tour', 'job')
                await conn.commit()
                await conn.run_sync(invoke, [knowledge_upgrade, import_upgrade, progress_upgrade])
                await conn.execute(text("ALTER TABLE itinerary_proposals ADD COLUMN base_snapshot_json TEXT NOT NULL DEFAULT '{}'"))
                await conn.execute(text("ALTER TABLE itinerary_proposals ADD COLUMN execution_job_id VARCHAR(36)"))
                await conn.execute(text("CREATE INDEX ix_itinerary_proposals_execution_job_id ON itinerary_proposals (execution_job_id)"))
                await conn.execute(text("ALTER TABLE chat_logs ADD COLUMN speech_metadata TEXT"))
                assert (await conn.execute(text("SELECT to_regclass('tour_progress') IS NOT NULL AND to_regclass('knowledge_import_batches') IS NOT NULL"))).scalar_one()
                row = (await conn.execute(text("SELECT e.published_revision_id, c.revision_id FROM knowledge_entries e JOIN knowledge_chunks c ON c.source_entry_id=e.id WHERE e.id=47"))).one()
                assert tuple(row) == ('legacy_47', 'legacy_47')
                assert (await conn.execute(text('SELECT count(*) FROM qa_cache_entries'))).scalar_one() == 0
                assert (await conn.execute(text("SELECT s.owner_id, j.target_id, t.job_id FROM tour_sessions s JOIN tool_jobs j ON j.target_id=s.id JOIN tool_steps t ON t.job_id=j.id WHERE s.id='tour'"))).one() == ('owner', 'tour', 'job')
                await conn.rollback()
            finally:
                await conn.rollback()
                await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
                await conn.commit()
        await engine.dispose()
    asyncio.run(scenario())


@pytest.mark.skipif(not os.getenv('GUIDE_TEST_POSTGRES_FRESH_URL'), reason='requires separate fresh test database')
def test_w02_candidate_schema_matches_fresh_migrated_database():
    from sqlalchemy import inspect
    import re
    old_url = make_url(os.environ['GUIDE_TEST_POSTGRES_URL'])
    fresh_url = make_url(os.environ['GUIDE_TEST_POSTGRES_FRESH_URL'])
    for url in (old_url, fresh_url):
        assert url.drivername == 'postgresql+asyncpg'
        assert (url.database or '').startswith('guide_test_')
        assert not url.host and url.query.get('host', '').startswith('/private/tmp/')
    assert old_url.database != fresh_url.database
    source = _historical_w02_source()
    versions = ROOT / 'alembic' / 'versions'
    def load(code, label):
        namespace = {}
        exec(compile(code, label, 'exec'), namespace)
        return namespace['upgrade']
    base = ['b667a1ecf225_initial_schema.py', 'a1c7f2d9b4e0_add_visitor_memories.py', 'd7c4a81e5f20_add_tour_sessions.py', 'e9f4c2b8016a_add_tour_session_events.py']
    recovery = ['c84d0f1a7b92_add_knowledge_workspace.py', 'd12a77c0e40e_add_knowledge_import_batches.py', '5c81a1e74f2b_add_tour_progress_and_proposals.py']
    schema = 'w02_compare_' + uuid4().hex
    def collect(sync, schema_name):
        inspector = inspect(sync)
        result = {}
        for table in sorted(set(inspector.get_table_names(schema=schema_name)) - {'alembic_version'}):
            def normalize_default(value):
                if value is None:
                    return None
                # Only strip the inspected schema from sequence regclass references;
                # retain the sequence name and all non-sequence defaults verbatim.
                return re.sub(r"(nextval\(')(?:\"?" + re.escape(schema_name) + r"\"?\.)([^']+'::regclass\))", r"\1\2", value)
            columns = {c['name']: (str(c['type']), c['nullable'], normalize_default(c['default'])) for c in inspector.get_columns(table, schema=schema_name)}
            indexes = {i['name']: (tuple(i['column_names']), i['unique']) for i in inspector.get_indexes(table, schema=schema_name)}
            foreign = sorted((tuple(f['constrained_columns']), f['referred_table'], tuple(f['referred_columns']), str(f.get('options', {}))) for f in inspector.get_foreign_keys(table, schema=schema_name))
            unique = sorted(tuple(u['column_names']) for u in inspector.get_unique_constraints(table, schema=schema_name))
            checks = sorted(c['sqltext'] for c in inspector.get_check_constraints(table, schema=schema_name))
            pk = tuple(inspector.get_pk_constraint(table, schema=schema_name)['constrained_columns'])
            result[table] = {'columns': columns, 'indexes': indexes, 'foreign': foreign, 'unique': unique, 'checks': checks, 'pk': pk}
        return result
    async def run():
        old_engine, fresh_engine = create_async_engine(old_url), create_async_engine(fresh_url)
        try:
            async with old_engine.connect() as conn, fresh_engine.connect() as fresh:
                try:
                    revisions = set((await fresh.execute(text('SELECT version_num FROM alembic_version'))).scalars())
                    assert revisions == {'f1b4c9d76e20'}, (
                        'fresh comparison database must be migrated to W02 revision f1b4c9d76e20'
                    )
                    await conn.execute(text(f'CREATE SCHEMA "{schema}"'))
                    await conn.execute(text(f'SET search_path TO "{schema}"'))
                    await conn.commit()
                    def invoke(sync, funcs):
                        with Operations.context(MigrationContext.configure(sync)):
                            for fn in funcs: fn()
                    funcs = [load((versions / n).read_text(), n) for n in base] + [load(source, 'original-w02-f1')] + [load((versions / n).read_text(), n) for n in recovery]
                    await conn.run_sync(invoke, funcs)
                    for sql in ["ALTER TABLE itinerary_proposals ADD COLUMN base_snapshot_json TEXT NOT NULL DEFAULT '{}'", 'ALTER TABLE itinerary_proposals ADD COLUMN execution_job_id VARCHAR(36)', 'CREATE INDEX ix_itinerary_proposals_execution_job_id ON itinerary_proposals (execution_job_id)', 'ALTER TABLE chat_logs ADD COLUMN speech_metadata TEXT']:
                        await conn.execute(text(sql))
                    candidate = await conn.run_sync(collect, schema)
                    reference = await fresh.run_sync(collect, 'public')
                    differences = {name: {'candidate': candidate.get(name), 'fresh': reference.get(name)} for name in sorted(candidate.keys() | reference.keys()) if candidate.get(name) != reference.get(name)}
                    assert not differences, f'candidate schema differences: {differences}'
                finally:
                    await conn.rollback()
                    await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
                    await conn.commit()
        finally:
            await old_engine.dispose(); await fresh_engine.dispose()
    asyncio.run(run())
