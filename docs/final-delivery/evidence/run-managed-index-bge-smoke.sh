#!/bin/sh
set -eu
umask 077

# Run from the integration repository. Archive only the frozen backend candidate.
revision=${1:?usage: sh run-managed-index-bge-smoke.sh REV PY MODEL_DIRECTORY PG_BIN TEMP_ROOT}
python=${2:?absolute path to the runtime Python interpreter}
model=${3:?absolute path to the local BGE model}
pg=${4:?absolute path to the PostgreSQL executables}
temp=${5:?private temporary directory root}
smoke="$PWD/docs/final-delivery/evidence/managed-index-bge-smoke.py"
sha=$(git rev-parse --verify "$revision^{commit}")
expected_model_hash=354763b9b1357bc9c44f62c6be2276321081ed2567773608c0d0785b61d5a026
model_hash=$(shasum -a 256 < "$model/model.safetensors")
if [ "${model_hash%% *}" != "$expected_model_hash" ]; then
    printf 'Unexpected BGE weights SHA-256: %s\n' "${model_hash%% *}" >&2
    exit 1
fi
root=$(mktemp -d "$temp/i7-bge.XXXXXX")
sock=$(mktemp -d /private/tmp/scenic-i7.XXXXXX)
port=18637

pg_started=no
cleanup() {
    if [ "$pg_started" = yes ]; then
        "$pg/pg_ctl" -D "$root/db" -m fast -w stop
    fi
    rmdir "$sock"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

mkdir "$root/home" "$root/chroma" "$root/src"
git archive "$sha" backend > "$root/backend.tar"
tar -xf "$root/backend.tar" -C "$root/src"
"$pg/initdb" -D "$root/db" -E UTF8 --auth-local=trust --auth-host=scram-sha-256 >/dev/null
"$pg/pg_ctl" -D "$root/db" -l "$root/server.log" -o "-c listen_addresses='' -k $sock -p $port" -w start
pg_started=yes
"$pg/createdb" -h "$sock" -p "$port" guide_test_bge_smoke
printf 'Source: %s; logs: %s\nBGE weights SHA-256: %s\n' "$sha" "$root" "$expected_model_hash"
cd "$root/src/backend"

run_clean() {
    env -i HOME="$root/home" PATH=/usr/bin:/bin PYTHONPATH="$PWD" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
        DATABASE_URL="postgresql+asyncpg:///guide_test_bge_smoke?host=$sock&port=$port" \
        EMBEDDING_MODEL_NAME="$model" MODEL_CACHE_DIR="$root/model-cache" \
        RERANKER_MODEL_NAME="$root/no-cross-encoder" CHROMA_PERSIST_DIR="$root/chroma" \
        LLM_PROVIDER=stub VISION_PROVIDER=stub ASR_PROVIDER=stub TTS_PROVIDER=stub \
        AUTO_MIGRATE_ON_STARTUP=false BOOTSTRAP_ON_STARTUP=false SERVE_FRONTEND=false ENABLE_SAMPLE_DATA=false \
        UI_ASSET_UPLOAD_DIR="$root/ui-assets" UI_ASSET_MANIFEST_PATH="$root/ui-assets/display.json" \
        KNOWLEDGE_UPLOAD_DIR="$root/uploads" HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
        ANONYMIZED_TELEMETRY=False HF_HUB_DISABLE_TELEMETRY=1 \
        ADMIN_PASSWORD=local-test-only-bge ADMIN_TOKEN_SECRET=local-test-only-bge-admin-secret \
        sandbox-exec -p '(version 1)(allow default)(deny network-outbound (remote ip "*:*"))' "$python" "$@"
}

run_clean -m app.cli.deployment migrate > "$root/migrate.log" 2>&1 || { tail -25 "$root/migrate.log"; exit 1; }
run_clean -m app.cli.deployment check-schema
snapshot=$(env -i HOME="$root/home" PATH=/usr/bin:/bin "$pg/psql" \
    -X -Aqt -v ON_ERROR_STOP=1 -h "$sock" -p "$port" -d guide_test_bge_smoke <<'SQL'
SELECT 'alembic=' || version_num FROM alembic_version ORDER BY version_num;
SELECT concat_ws('|', 'policy=' || policy_key, version, rules_json,
    CASE WHEN candidate_id IS NULL THEN 'unlinked' ELSE 'linked' END)
FROM rag_evolution_policy ORDER BY policy_key;
SELECT 'history=' || concat_ws('|',
    (SELECT count(*) FROM rag_evolution_samples),
    (SELECT count(*) FROM rag_evolution_candidates),
    (SELECT count(*) FROM rag_evolution_evaluations),
    (SELECT count(*) FROM rag_evolution_releases));
SELECT 'knowledge_state=' || concat_ws('|', id, epoch, index_generation, index_profile)
FROM knowledge_state ORDER BY id;
SELECT 'managed_generation=' || concat_ws('|', id, generation, indexed_generation)
FROM knowledge_generations ORDER BY id;
SELECT 'knowledge_entries=' || count(*) FROM knowledge_entries;
SELECT 'knowledge_revisions=' || count(*) FROM knowledge_revisions;
SQL
)
printf 'Initial migrated snapshot:\n%s\n' "$snapshot"
expected='alembic=f8a1b2c3d4e5
policy=default|1|{}|unlinked
history=0|0|0|0
knowledge_state=1|1|1|current
managed_generation=1|1|0
knowledge_entries=0
knowledge_revisions=0'
if [ "$snapshot" != "$expected" ]; then
    printf 'Unexpected initial migrated snapshot\n' >&2
    exit 1
fi
run_clean "$smoke"
