#!/bin/sh
# Orchestrate the existing isolated acceptance runners against one frozen source SHA.
set -eu
umask 077

usage() {
    cat >&2 <<'USAGE'
Usage:
  sh docs/final-delivery/evidence/run-rc-local-acceptance.sh \
    TEST_PYTHON TEST_PYTHON_DEPS BGE_PYTHON BGE_MODEL_DIR OFFLINE_NPM_CACHE POSTGRES_BIN_DIR PRIVATE_TEMP_ROOT

Inputs (absolute local paths; no downloads are performed):
  TEST_PYTHON          Python for integration regression and static packaging
  TEST_PYTHON_DEPS     Colon-separated import overlays for TEST_PYTHON
  BGE_PYTHON           Runtime Python with the real local BGE/Chroma dependencies
  BGE_MODEL_DIR        Local BGE model directory (runner verifies its weight hash)
  OFFLINE_NPM_CACHE    Already populated npm cache
  POSTGRES_BIN_DIR     Directory containing initdb, pg_ctl, createdb and psql
  PRIVATE_TEMP_ROOT    Existing private writable temp directory; all outputs stay below one run directory

This runs the four existing runners in order, using product source
db06e2b8978c73d990ed2dc1057e1b043cd4051e (not this delivery-tools commit):
  integration regression -> real BGE lifecycle -> restore drill -> static release
It does not run P4. P4 is a separate role-play and must be coordinated separately;
this entrypoint deliberately never starts or probes the P4 port.
USAGE
}

if [ "$#" -ne 7 ]; then
    usage
    exit 2
fi

test_python=$1
test_deps=$2
bge_python=$3
model=$4
npm_cache=$5
pg_bin=$6
temp_root=$7
source_sha=db06e2b8978c73d990ed2dc1057e1b043cd4051e
evidence="$PWD/docs/final-delivery/evidence"

for path in "$test_python" "$bge_python" "$model" "$npm_cache" "$pg_bin" "$temp_root"; do
    case "$path" in /*) ;; *) printf 'Input must be an absolute path: %s\n' "$path" >&2; exit 2 ;; esac
done
for file in "$test_python" "$bge_python" "$pg_bin/initdb" "$pg_bin/pg_ctl" "$pg_bin/createdb" "$pg_bin/psql"; do
    if [ ! -x "$file" ]; then printf 'Required executable is missing/not executable: %s\n' "$file" >&2; exit 2; fi
done
case "$test_deps" in :*|*:|*::*) printf 'TEST_PYTHON_DEPS must contain non-empty colon-separated paths.\n' >&2; exit 2 ;; esac
old_ifs=$IFS
set -f
IFS=:
for overlay in $test_deps; do
    case "$overlay" in /*) ;; *) printf 'Each TEST_PYTHON_DEPS overlay must be an absolute path: %s\n' "$overlay" >&2; exit 2 ;; esac
    if [ ! -d "$overlay" ]; then printf 'Python dependency overlay not found: %s\n' "$overlay" >&2; exit 2; fi
done
IFS=$old_ifs
set +f
for dir in "$model" "$npm_cache" "$temp_root"; do
    if [ ! -d "$dir" ]; then printf 'Required directory is missing: %s\n' "$dir" >&2; exit 2; fi
done
for runner in run-integration-regression.sh run-managed-index-bge-smoke.sh run-rc-restore-drill.sh run-showcase-static.sh; do
    if [ ! -f "$evidence/$runner" ]; then printf 'Existing runner not found: %s\n' "$evidence/$runner" >&2; exit 2; fi
done
if ! git rev-parse --verify "$source_sha^{commit}" >/dev/null 2>&1; then
    printf 'Frozen product source is unavailable in this repository: %s\n' "$source_sha" >&2
    exit 2
fi

run_stage() {
    name=$1
    shift
    log="$run_dir/$name.log"
    printf '\n[%s] START (log: %s)\n' "$name" "$log"
    if "$@" >"$log" 2>&1; then
        status=0
    else
        status=$?
    fi
    printf 'exit=%s\n' "$status" >> "$log"
    printf '[%s] EXIT %s\n' "$name" "$status"
    if [ "$status" -ne 0 ]; then
        tail -40 "$log" >&2
        printf 'Acceptance stopped at %s; remaining stages were not run. Evidence: %s\n' "$name" "$run_dir" >&2
        exit "$status"
    fi
}

run_dir=$(mktemp -d "$temp_root/rc-local-acceptance.XXXXXX")
clean_path="/opt/homebrew/opt/node@26/bin:$(dirname "$test_python"):$(dirname "$bge_python"):$pg_bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin"
for executable in "$test_python" "$bge_python" "$pg_bin/initdb" "$pg_bin/pg_ctl" "$pg_bin/createdb" "$pg_bin/psql" /opt/homebrew/opt/node@26/bin/node /usr/bin/env /usr/bin/sandbox-exec; do
    if [ ! -x "$executable" ]; then printf 'Required executable missing/not executable: %s\n' "$executable" >&2; exit 2; fi
done
mkdir "$run_dir/home-integration" "$run_dir/home-bge" "$run_dir/home-restore" "$run_dir/home-static"
printf 'Product source SHA: %s\nDelivery tools: %s\nEvidence directory: %s\n' \
    "$source_sha" "$(git rev-parse HEAD)" "$run_dir"
printf 'P4: separate role-play only; not run or probed by this entrypoint.\n'

run_stage integration env -i HOME="$run_dir/home-integration" LC_ALL=C PATH="$clean_path" PYTHONPATH="$test_deps" \
    sh "$evidence/run-integration-regression.sh" "$source_sha" "$test_python" "$test_deps" "$npm_cache" "$pg_bin" "$run_dir"
run_stage bge env -i HOME="$run_dir/home-bge" LC_ALL=C PATH="$clean_path" \
    sh "$evidence/run-managed-index-bge-smoke.sh" "$source_sha" "$bge_python" "$model" "$pg_bin" "$run_dir"
run_stage restore env -i HOME="$run_dir/home-restore" LC_ALL=C PATH="$clean_path" PYTHONPATH="$test_deps" \
    sh "$evidence/run-rc-restore-drill.sh" "$source_sha" "$test_python" "$pg_bin" "$run_dir"
run_stage static env -i HOME="$run_dir/home-static" LC_ALL=C PATH="$clean_path" PYTHONPATH="$test_deps" \
    sh "$evidence/run-showcase-static.sh" "$source_sha" "$test_python" "$npm_cache" "$run_dir"

printf '\nPASS: all four automated stages exited 0. P4 remains a separately coordinated role-play.\nEvidence directory: %s\n' "$run_dir"
