#!/bin/sh
# Run from the repository root. The loopback cluster and all inputs are disposable.
set -eu
umask 077

revision=${1:?usage: sh run-rc-restore-drill.sh REV PY PG_BIN PRIVATE_TEMP_ROOT}
python=${2:?absolute path to a backend Python interpreter}
pg=${3:?absolute path to the PostgreSQL binaries}
temp_root=${4:?absolute path to the private temporary root}
sha=$(git rev-parse --verify "$revision^{commit}")
work=$(mktemp -d "$temp_root/rc-restore.XXXXXX")
socket=$(mktemp -d /private/tmp/scenic-restore.XXXXXX)
port=18642
started=no
cleanup() {
    if [ "$started" = yes ]; then
        "$pg/pg_ctl" -D "$work/db" -m fast -w stop
    fi
    rmdir "$socket"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
printf 'Source: %s\nPrivate results: %s\n' "$sha" "$work"

mkdir "$work/src" "$work/home" "$work/uploads"
git archive "$sha" > "$work/source.tar"
tar -xf "$work/source.tar" -C "$work/src"
cd "$work/src"
export LC_ALL=C
role=rc_restore
source_db=guide_test_backup
target_db=guide_test_restore
password=$("$python" -c 'import secrets; print(secrets.token_hex(24))')
printf '%s\n' "$password" > "$work/pg-password"
"$pg/initdb" -D "$work/db" -E UTF8 -U "$role" --auth-local=trust --auth-host=scram-sha-256 \
    --pwfile="$work/pg-password" > "$work/initdb.log" 2>&1
rm "$work/pg-password"
"$pg/pg_ctl" -D "$work/db" -l "$work/server.log" -o "-h 127.0.0.1 -k $socket -p $port" -w start
started=yes

postgres() {
    tool=$1
    shift
    env -i HOME="$work/home" LC_ALL=C "$pg/$tool" -h "$socket" -p "$port" -U "$role" "$@"
}
postgres createdb "$source_db"
postgres createdb "$target_db"
(
    cd backend
    env -i HOME="$work/home" LC_ALL=C PATH="$pg:/usr/bin:/bin" PYTHONPATH="${PYTHONPATH:-}" \
        HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 ANONYMIZED_TELEMETRY=False \
        DATABASE_URL="postgresql+asyncpg://$role@/$source_db?host=$socket&port=$port" \
        "$python" -B -m app.cli.deployment migrate
) > "$work/migrate.log" 2>&1

postgres psql -X -q -v ON_ERROR_STOP=1 -d "$source_db" <<'SQL'
CREATE TABLE rc_restore_probe (id INT PRIMARY KEY, message TEXT NOT NULL);
INSERT INTO rc_restore_probe VALUES (1, 'synthetic candidate recovery');
SQL
printf 'synthetic upload for recovery\n' > "$work/uploads/probe.txt"
env -i HOME="$work/home" LC_ALL=C PATH="$pg:/usr/bin:/bin" \
    DATABASE_URL="postgresql://$role:$password@127.0.0.1:$port/$source_db" \
    "$python" deploy/scripts/dump_postgres.py --output "$work/db.dump"
unset password

backup() { "$python" deploy/scripts/backup_restore.py backup "$@"; }
restore() { "$python" deploy/scripts/backup_restore.py restore "$@"; }
if backup --database-snapshot "$work/db.dump" --output "$work/unquiesced.tar.gz" > "$work/reject-backup.log" 2>&1; then
    exit 1
fi
grep -q 'requires --quiesced' "$work/reject-backup.log"
backup --quiesced --database-snapshot "$work/db.dump" --state "uploads=$work/uploads" --output "$work/backup.tar.gz"
restore --archive "$work/backup.tar.gz" --target "$work/restore-checked"
if restore --archive "$work/backup.tar.gz" --target "$work/restore-checked" > "$work/reject-restore.log" 2>&1; then
    exit 1
fi
grep -q 'target must not exist' "$work/reject-restore.log"
cmp "$work/db.dump" "$work/restore-checked/database.snapshot"
cmp "$work/uploads/probe.txt" "$work/restore-checked/uploads/probe.txt"
postgres pg_restore --exit-on-error --no-owner --no-privileges -d "$target_db" "$work/restore-checked/database.snapshot"

for database in "$source_db" "$target_db"; do
    postgres psql -X -At -v ON_ERROR_STOP=1 -d "$database" > "$work/$database.txt" <<'SQL'
SELECT version_num FROM alembic_version;
SELECT to_jsonb(knowledge_state) FROM knowledge_state;
SELECT id, message FROM rc_restore_probe;
SQL
done
cmp "$work/$source_db.txt" "$work/$target_db.txt"
cat "$work/$target_db.txt"
printf 'PASS: migrated database, synthetic record and upload restored to isolated staging; unsafe flags and overlay rejected.\n'
