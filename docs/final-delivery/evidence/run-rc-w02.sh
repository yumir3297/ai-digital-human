#!/bin/sh
# Pinned, isolated W02 recovery experiment.
# Required environment: PRIVATE_TEMP_ROOT, PG_BIN, PY, PYDEPS.
set -eu
umask 077
: "${PRIVATE_TEMP_ROOT:?set PRIVATE_TEMP_ROOT to a private writable directory}"
: "${PG_BIN:?set PG_BIN to PostgreSQL 17 binaries}"
: "${PY:?set PY to an existing Python interpreter}"
: "${PYDEPS:?set PYDEPS to existing offline dependency paths}"

RUNTIME_SHA=db06e2b8978c73d990ed2dc1057e1b043cd4051e
PORT=18643
SOURCE_REPO=$(pwd -P)
for executable in "$PG_BIN/initdb" "$PG_BIN/pg_ctl" "$PG_BIN/createdb" "$PY"; do
    [ -x "$executable" ] || { echo "required executable unavailable: $executable" >&2; exit 2; }
done
command -v git >/dev/null 2>&1 || { echo 'git unavailable' >&2; exit 2; }
command -v tar >/dev/null 2>&1 || { echo 'tar unavailable' >&2; exit 2; }
command -v sandbox-exec >/dev/null 2>&1 || { echo 'sandbox-exec unavailable' >&2; exit 2; }
git -C "$SOURCE_REPO" cat-file -e "$RUNTIME_SHA^{commit}"

WORK=$(mktemp -d "$PRIVATE_TEMP_ROOT/rc-w02.XXXXXX")
SOCKET=$(mktemp -d /private/tmp/w02-XXXXXX)
STARTED=no
cleanup() {
    status=$?
    if [ "$STARTED" = yes ]; then
        "$PG_BIN/pg_ctl" -D "$WORK/db" -m fast -w stop || status=1
    fi
    rmdir "$SOCKET" || status=1
    echo "W02_WORK=$WORK" >&2
    exit "$status"
}
on_signal() { code=$1; trap - HUP INT TERM; exit "$code"; }
trap cleanup EXIT
trap 'on_signal 129' HUP
trap 'on_signal 130' INT
trap 'on_signal 143' TERM

mkdir "$WORK/src" "$WORK/pg-home" "$WORK/pg-tmp" "$WORK/py-home" "$WORK/py-tmp"
git -C "$SOURCE_REPO" archive "$RUNTIME_SHA" >"$WORK/runtime.tar"
tar -xf "$WORK/runtime.tar" -C "$WORK/src"
cd "$WORK/src/backend"

SANDBOX='(version 1)(allow default)(deny network-inbound (local ip "*:*"))(deny network-outbound (remote ip "*:*"))(deny network-bind (local ip "*:*"))'
PG_PATH="$PG_BIN:/usr/bin:/bin"
PY_PATH="$(dirname "$PY"):/usr/bin:/bin"
env -i HOME="$WORK/pg-home" TMPDIR="$WORK/pg-tmp" PATH="$PG_PATH" LC_ALL=C \
    "$PG_BIN/initdb" -D "$WORK/db" -E UTF8 --auth-local=trust --auth-host=scram-sha-256 >"$WORK/initdb.log" 2>&1
env -i HOME="$WORK/pg-home" TMPDIR="$WORK/pg-tmp" PATH="$PG_PATH" LC_ALL=C \
    "$PG_BIN/pg_ctl" -D "$WORK/db" -l "$WORK/postgres.log" \
    -o "-c listen_addresses='' -k $SOCKET -p $PORT" -w start
STARTED=yes
env -i HOME="$WORK/pg-home" TMPDIR="$WORK/pg-tmp" PATH="$PG_PATH" LC_ALL=C \
    "$PG_BIN/createdb" -h "$SOCKET" -p "$PORT" guide_test_w02_scratch
env -i HOME="$WORK/pg-home" TMPDIR="$WORK/pg-tmp" PATH="$PG_PATH" LC_ALL=C \
    "$PG_BIN/createdb" -h "$SOCKET" -p "$PORT" guide_test_w02_reference

SCRATCH_URL="postgresql+asyncpg:///guide_test_w02_scratch?host=$SOCKET&port=$PORT"
REFERENCE_URL="postgresql+asyncpg:///guide_test_w02_reference?host=$SOCKET&port=$PORT"
assert_safe_url() {
    env -i HOME="$WORK/py-home" TMPDIR="$WORK/py-tmp" PATH="$PY_PATH" LC_ALL=C \
        PYTHONPATH="$PYDEPS" PYTHONDONTWRITEBYTECODE=1 \
        sandbox-exec -p "$SANDBOX" "$PY" - "$1" "$SOCKET" <<'PY'
import sys
from sqlalchemy.engine import make_url
u = make_url(sys.argv[1])
assert u.drivername == "postgresql+asyncpg", u.drivername
assert u.database in {"guide_test_w02_scratch", "guide_test_w02_reference"}, u.database
assert not u.host, u.host
assert u.query.get("host") == sys.argv[2], u.query
assert sys.argv[2].startswith("/private/tmp/w02-"), sys.argv[2]
PY
}
assert_safe_url "$SCRATCH_URL"
assert_safe_url "$REFERENCE_URL"
test "$SCRATCH_URL" != "$REFERENCE_URL"

set +e
env -i HOME="$WORK/py-home" TMPDIR="$WORK/py-tmp" PATH="$PY_PATH" LC_ALL=C \
    PYTHONPATH="$PYDEPS" PYTHONDONTWRITEBYTECODE=1 DATABASE_URL="$REFERENCE_URL" \
    sandbox-exec -p "$SANDBOX" "$PY" -m alembic upgrade f1b4c9d76e20 >"$WORK/reference-migrate.log" 2>&1
migrate_status=$?
set -e
cat "$WORK/reference-migrate.log"
echo "REFERENCE_MIGRATE_EXIT=$migrate_status"
[ "$migrate_status" -eq 0 ] || exit "$migrate_status"

set +e
env -i HOME="$WORK/py-home" TMPDIR="$WORK/py-tmp" PATH="$PY_PATH" LC_ALL=C \
    PYTHONPATH="$PYDEPS" PYTHONDONTWRITEBYTECODE=1 DATABASE_URL="$SCRATCH_URL" \
    GUIDE_TEST_POSTGRES_URL="$SCRATCH_URL" GUIDE_TEST_POSTGRES_FRESH_URL="$REFERENCE_URL" \
    GUIDE_TEST_W02_REPO="$SOURCE_REPO" \
    sandbox-exec -p "$SANDBOX" "$PY" -m pytest \
    app/tests/test_w02_postgres_recovery_experiment.py -vv -rs -p no:cacheprovider \
    >"$WORK/w02-pytest.log" 2>&1
pytest_status=$?
set -e
cat "$WORK/w02-pytest.log"
echo "W02_PYTEST_EXIT=$pytest_status"
exit "$pytest_status"
