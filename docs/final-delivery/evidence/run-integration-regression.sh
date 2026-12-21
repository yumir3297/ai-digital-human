#!/bin/sh
# macOS local acceptance. Run from the integration repository root.
set -eu
umask 077

revision=${1:?usage: sh run-integration-regression.sh REV PY PYDEPS NPM_CACHE PG_BIN PRIVATE_TEMP_ROOT}
python=${2:?absolute path to the test Python interpreter}
pydeps=${3:?absolute path to the test dependency overlay}
npm_cache=${4:?absolute path to the populated offline npm cache}
pg=${5:?absolute path to the PostgreSQL binary directory}
temp_root=${6:?absolute path to a private temporary root}
node_bin=$(dirname "$(command -v node)")
test_path="$node_bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin"
sha=$(git rev-parse --verify "$revision^{commit}")
work=$(mktemp -d "$temp_root/integration-regression.XXXXXX")
mkdir "$work/src" "$work/backend-home" "$work/frontend-home"
printf 'Integration SHA: %s\nPrivate results: %s\n' "$sha" "$work"
git archive "$sha" > "$work/source.tar"
tar -xf "$work/source.tar" -C "$work/src"

run_backend() {
    env -i HOME="$work/backend-home" TMPDIR="$work/backend-home" PATH="$test_path" \
        PYTHONPATH="$pydeps" PYTHONDONTWRITEBYTECODE=1 ANONYMIZED_TELEMETRY=False \
        HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 \
        DATABASE_URL="$db" GUIDE_TEST_POSTGRES_URL="${pg_test_url:-}" \
        sandbox-exec -p '(version 1)(allow default)(deny network-outbound (remote ip "*:*"))(allow network-outbound (remote ip "localhost:*"))' \
        "$python" "$@"
}

run_frontend() {
    env -i HOME="$work/frontend-home" PATH="$test_path" npm_config_cache="$work/npm-cache" \
        npm_config_userconfig="$work/user-npmrc" npm_config_globalconfig="$work/global-npmrc" \
        sandbox-exec -p '(version 1)(allow default)(deny network-outbound (remote ip "*:*"))(allow network-outbound (remote ip "localhost:*"))' \
        "$@"
}

check() {
    log=$1
    shift
    printf 'Running %s\n' "${log##*/}"
    if "$@" > "$log" 2>&1; then
        printf 'Exit: 0\n' >> "$log"
    else
        status=$?
        printf 'Exit: %s\n' "$status" >> "$log"
        tail -45 "$log" >&2
        return "$status"
    fi
}

cd "$work/src/backend"
db="sqlite+aiosqlite:///$work/default.db"
check "$work/backend.log" run_backend -m pytest app/tests -vv -rs -p no:cacheprovider -o faulthandler_timeout=45

cd "$work/src/frontend"
cp -R "$npm_cache" "$work/npm-cache"
check "$work/frontend-install.log" run_frontend npm ci --offline --no-audit --no-fund --strict-peer-deps
check "$work/frontend-test.log" run_frontend npm test
check "$work/frontend-sse.log" run_frontend node tests/e2e/docx-import-sse-assertion-regression.mjs
check "$work/frontend-build.log" run_frontend npm run build

cd "$work/src"
check "$work/gateway-policy.log" run_backend -B scripts/render_api_policy.py --check --render-nginx "$work/nginx" \
    --tourist-host guide.example.test --admin-host admin.example.test --max-files 1 --max-file-bytes 52428800

cd "$work/src/backend"
sock=$(mktemp -d /private/tmp/scenic-regression.XXXXXX)
port=18641
pg_started=no
cleanup() {
    if [ "$pg_started" = yes ]; then
        "$pg/pg_ctl" -D "$work/db" -m fast -w stop
    fi
    rmdir "$sock"
}
trap cleanup EXIT
check "$work/postgres-init.log" "$pg/initdb" -D "$work/db" -E UTF8 --auth-local=trust --auth-host=scram-sha-256
"$pg/pg_ctl" -D "$work/db" -l "$work/postgres.log" -o "-c listen_addresses='' -k $sock -p $port" -w start
pg_started=yes

prepare_test_db() {
    name=$1
    "$pg/createdb" -h "$sock" -p "$port" "$name"
    db="postgresql+asyncpg:///$name?host=$sock&port=$port"
    pg_test_url=$db
    check "$work/$name-migrate.log" run_backend -m app.cli.deployment migrate
    check "$work/$name-schema.log" run_backend -m app.cli.deployment check-schema
}

prepare_test_db guide_test_acceptance
check "$work/postgres-tests.log" run_backend -m pytest -vv -rs -p no:cacheprovider -o faulthandler_timeout=25 \
    app/tests/test_catalog_postgres_lock_experiment.py app/tests/test_publication_api_postgres.py \
    app/tests/test_itinerary_cancel_postgres.py app/tests/test_understanding_import_postgres.py \
    app/tests/test_publication_postgres_lock.py app/tests/test_tool_execution_postgres.py \
    app/tests/test_recovery_pagination_postgres.py app/tests/test_itinerary_catalog_postgres.py

prepare_test_db guide_test_chroma
check "$work/chroma-tests.log" run_backend -m pytest -vv -rs -p no:cacheprovider -o faulthandler_timeout=25 \
    app/tests/test_vector_recovery_postgres_chroma.py app/tests/test_chroma_persistence_integration.py \
    app/tests/test_vector_store_p0_regressions.py
