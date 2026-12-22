#!/bin/bash
# macOS private P4 demo. Supply TMPDIR, PY, PYDEPS, NGINX, MIME_TYPES and PG_BIN.
# PRIVATE_WEB defaults to the delivery checkout's db06e2b handoff. Ctrl-C stops all services.
set -euo pipefail
umask 077
[[ $# == 0 ]] || exit 2
ROOT=$(cd "$(dirname "$0")/../../.." && pwd -P)
exec /usr/bin/env -i PATH=/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin LC_ALL=C ROOT="$ROOT" \
    TMPDIR="${TMPDIR:?}" PY="${PY:?}" PYDEPS="${PYDEPS:-}" NGINX_BIN="${NGINX:?}" \
    MIME_TYPES="${MIME_TYPES:?}" PG_BIN="${PG_BIN:?}" PRIVATE_WEB="${PRIVATE_WEB:-}" \
    KNOWLEDGE_OCR_EXECUTABLE="${KNOWLEDGE_OCR_EXECUTABLE:-}" \
    /usr/bin/sandbox-exec -p '(version 1)(allow default)(deny network-outbound)(allow network-outbound (remote ip "localhost:*"))' \
    /bin/bash -seu -o pipefail <<'ISOLATED_DEMO'
SHA=db06e2b8978c73d990ed2dc1057e1b043cd4051e
PRIVATE_WEB=${PRIVATE_WEB:-$ROOT/eval/results/competition-rc-db06e2b-handoff/private-web}
[[ $TMPDIR == /* && $PRIVATE_WEB == /* && -x $PY && -x $NGINX_BIN && -f $MIME_TYPES && -x $PG_BIN/postgres ]]
D=$(mktemp -d "${TMPDIR%/}/rc-demo.XXXXXXXX")
echo "PRIVATE_RUN=$D SHA=$SHA PID=$$"
mkdir "$D/home" "$D/logs" "$D/nginx" "$D/nginx/logs"
export HOME="$D/home" TMPDIR="$D/home" PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PYDEPS"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 ANONYMIZED_TELEMETRY=false
exec 2>"$D/logs/launcher.log"
api= provider= worker= gateway= pg=
cleanup() {
  local status=$? pid
  trap - EXIT
  trap '' INT TERM
  set +e
  for pid in $gateway $worker $api $provider; do kill -TERM "$pid"; done
  for pid in $gateway $worker $api $provider; do wait "$pid"; done
  if [[ -n $pg ]]; then
    kill -INT "$pg"
    wait "$pg"
  fi
  echo "Stopped (exit $status). Private logs: $D/logs"
  exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
check_children() {
  local pid
  for pid in $pg $provider $api $gateway $worker; do
    kill -0 "$pid" || { echo "Child $pid exited unexpectedly"; exit 1; }
  done
}
for port in 16244 19244 16564 19204 18966; do
  if /usr/sbin/lsof -nP -iTCP:"$port" -sTCP:LISTEN >"$D/logs/port-$port"; then
    echo "Port in use: $port"; exit 1
  fi
done
git -C "$ROOT" archive "$SHA" | tar -x -C "$D"
cd "$D"
"$PY" - "$SHA" "$PRIVATE_WEB" <<'PY'
import json, sys
from pathlib import Path

caps = set()
for app in ('tourist', 'admin'):
    pack = Path(sys.argv[2], app, 'p4-' + app)
    data = json.loads((pack / 'release.json').read_text())
    if (data['app'], data['release_id'], data['source_sha'], data['purpose']) != (app, pack.name, sys.argv[1], 'private'):
        raise SystemExit(f'Wrong private P4 release: {pack}')
    caps.update(data['required_backend_capabilities'])
Path('backend.synthetic.json').write_text(json.dumps({
    'source_sha': sys.argv[1], 'image_digest': 'sha256:' + '0'*64,
    'schema_head': 'local-browser-test', 'capabilities': sorted(caps),
}))
source = Path('backend/scripts_local_demo_itinerary_provider.py').read_text()
if source.count('18765') != 2 or 'ThreadingHTTPServer(("127.0.0.1", 18765), Handler)' not in source:
    raise SystemExit('Unexpected synthetic provider source')
Path('provider.py').write_text(source.replace('18765', '18966'))
PY
for app in tourist admin; do
  # The publisher checks the full file inventory, hashes and backend compatibility.
  "$PY" deploy/scripts/static_release.py publish --app "$app" --release-dir "$PRIVATE_WEB/$app/p4-$app" \
    --web-root "$D/web/$app" --backend-release "$D/backend.synthetic.json" --lock-file "$D/static.lock"
done >logs/static-publish.log 2>&1
"$PY" scripts/render_api_policy.py --check --render-nginx "$D/nginx/generated" \
  --tourist-host guide.localhost --admin-host admin.localhost >logs/render.log 2>&1
"$PY" - "$PRIVATE_WEB" <<'PY'
import json, os, sys
from pathlib import Path
p = Path.cwd()
g = p / 'nginx/generated'
def adapt(file, before, after):
    text = file.read_text()
    if before not in text:
        raise SystemExit(f'Missing {before} in {file}')
    file.write_text(text.replace(before, after))

for site, port in [('tourist', 16244), ('admin', 19244)]:
    root = p / 'web' / site / 'current'
    original = Path(sys.argv[1], site, 'p4-' + site, 'release.json')
    if json.loads(original.read_text()) != json.loads((root/'release.json').read_text()):
        raise SystemExit(f'Published manifest differs: {site}')
    f = g / f'{site}.conf'
    adapt(f, 'listen 80;', f'listen 127.0.0.1:{port};')
    adapt(f, f'/var/www/{site}/current', str(root))
    adapt(f, '/etc/nginx/snippets/common-api.conf', str(g/'snippets/common-api.conf'))
snippet = g/'snippets/common-api.conf'
adapt(snippet, 'http://api:8000', 'http://127.0.0.1:19204')
adapt(snippet, 'Host $host;', 'Host $http_host;')
(p/'nginx/nginx.conf').write_text(f'''worker_processes 1;
pid {p}/nginx/nginx.pid;
error_log {p}/logs/nginx-error.log info;
events {{ worker_connections 1024; }}
http {{
  include {os.environ['MIME_TYPES']};
  default_type application/octet-stream;
  access_log {p}/logs/nginx-access.log;
  include {g}/tourist-api-map.conf;
  include {g}/admin-api-map.conf;
  include {g}/tourist.conf;
  include {g}/admin.conf;
}}
''')
PY
"$NGINX_BIN" -p "$D/nginx/" -c nginx.conf -t >logs/nginx-test.log 2>&1
"$PG_BIN/initdb" -D "$D/pg" --no-locale --encoding=UTF8 --auth=trust >logs/initdb.log 2>&1
"$PG_BIN/postgres" -D "$D/pg" -h 127.0.0.1 -p 16564 -c unix_socket_directories= >logs/postgres.log 2>&1 & pg=$!
for ((i=0; i<60; i++)); do
  check_children
  "$PG_BIN/pg_isready" -h 127.0.0.1 -p 16564 -d postgres >/dev/null && break
  sleep 1
done
check_children
"$PG_BIN/createdb" -h 127.0.0.1 -p 16564 p4
export DATABASE_URL="postgresql+asyncpg://$(whoami)@127.0.0.1:16564/p4" APP_ENV=development ENABLE_SAMPLE_DATA=false
export EMBEDDING_MODEL_NAME=simple-dev-embedder LLM_PROVIDER=stub VISION_PROVIDER=stub ASR_PROVIDER=stub TTS_PROVIDER=stub
export ADMIN_PASSWORD=synthetic ADMIN_TOKEN_SECRET=synthetic-local-test-secret CASS_ENABLED=true DEMO_SYNTHETIC_CONFIRM=1
export LC_ALL=en_US.UTF-8
if [[ -n $KNOWLEDGE_OCR_EXECUTABLE ]]; then
  [[ $KNOWLEDGE_OCR_EXECUTABLE == /* && -x $KNOWLEDGE_OCR_EXECUTABLE ]]
  export KNOWLEDGE_OCR_ENABLED=true KNOWLEDGE_OCR_ENGINE=tesseract KNOWLEDGE_OCR_LANGUAGE=chi_sim
else
  unset KNOWLEDGE_OCR_EXECUTABLE
fi
cd "$D/backend"
"$PY" -m uvicorn main:app --host 127.0.0.1 --port 19204 >"$D/logs/api.log" 2>&1 & api=$!
get() { curl -sS --noproxy '*' --max-time 4 "$@"; }
for ((i=0; i<60; i++)); do
  check_children
  get -f http://127.0.0.1:19204/health >"$D/logs/health.json" && break
  sleep 1
done
[[ $i -lt 60 ]]
"$PY" -m app.cli.deployment check-schema >"$D/logs/schema.log" 2>&1
grep -qx 'f8a1b2c3d4e5' "$D/logs/schema.log"
code=$(get -o "$D/logs/ready.json" -w '%{http_code}' http://127.0.0.1:19204/ready)
[[ $code == 503 ]]
"$PY" - "$D/logs/ready.json" <<'PY'
import json, sys
if json.load(open(sys.argv[1])) != {'status':'not_ready', 'failures':['knowledge_chunks_empty']}:
    raise SystemExit('Unexpected initial readiness failure')
PY
echo 'API /health OK; schema checked; initial /ready 503 knowledge_chunks_empty (expected before import)'
"$PY" "$D/provider.py" >"$D/logs/provider.log" 2>&1 & provider=$!
LLM_PROVIDER=demo_synthetic LLM_BASE_URL=http://127.0.0.1:18966/v1 LLM_API_KEY=synthetic LLM_MODEL=synthetic \
  "$PY" -m app.services.tool_execution.worker --worker-id p4-independent >"$D/logs/worker.log" 2>&1 & worker=$!
"$NGINX_BIN" -p "$D/nginx/" -c nginx.conf -g 'daemon off;' >"$D/logs/nginx-stdout.log" 2>&1 & gateway=$!
for ((i=0; i<30; i++)); do
  check_children
  if get -f -H 'Host: guide.localhost:16244' http://127.0.0.1:16244/ >/dev/null &&
     [[ $(get -o /dev/null -w '%{http_code}' http://127.0.0.1:18966/) == 501 ]]; then break; fi
  sleep 1
done
[[ $i -lt 30 ]]
verify_site() {
  local app=$1 host=$2 port=$3 file
  for file in index.html release.json; do
    get -f -H "Host: $host:$port" "http://127.0.0.1:$port/${file#index.html}" >"$D/logs/$app-$file"
    cmp "$PRIVATE_WEB/$app/p4-$app/$file" "$D/logs/$app-$file"
  done
  echo "$app http://$host:$port/ (page and manifest verified)"
}
verify_site tourist guide.localhost 16244
verify_site admin admin.localhost 19244
check_children
echo "Demo running: worker=$worker api=$api provider=$provider nginx=$gateway postgres=$pg. Ctrl-C to stop."
while :; do sleep 1; check_children; done
ISOLATED_DEMO
