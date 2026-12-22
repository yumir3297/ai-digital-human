#!/bin/bash
# Private loopback only. All mutable state and outputs are under a fresh directory.
set -euo pipefail
# Discard credentials, proxy settings and unrelated project variables.
if [ "${P4_CLEAN_ENV:-}" != 1 ]; then
  exec env -i P4_CLEAN_ENV=1 LC_ALL=C PATH="$PATH" TMPDIR="${TMPDIR:-/tmp}" SHA="${SHA:-}" PY="${PY:-}" PYDEPS="${PYDEPS:-}" NGINX="${NGINX:-}" MIME_TYPES="${MIME_TYPES:-}" CHROME="${CHROME:-}" NPM_CACHE="${NPM_CACHE:-}" P4_PACKAGED_STATIC="${P4_PACKAGED_STATIC:-0}" DEMO_DOCX_PATH="${DEMO_DOCX_PATH:-}" DEMO_SCAN_PATH="${DEMO_SCAN_PATH:-}" KNOWLEDGE_OCR_EXECUTABLE="${KNOWLEDGE_OCR_EXECUTABLE:-}" /bin/bash "$0" "$@"
fi
: "${SHA:?Set SHA to a frozen commit}" "${PY:?Set PY to Python with project dependencies}" "${NGINX:?Set NGINX to a local nginx executable}" "${CHROME:?Set CHROME to Chrome executable}" "${NPM_CACHE:?Set NPM_CACHE to an offline npm cache}" "${MIME_TYPES:?Set MIME_TYPES to nginx mime.types}"
case "${P4_PACKAGED_STATIC:-0}" in 0|1) ;; *) echo 'P4_PACKAGED_STATIC must be 0 or 1' >&2; exit 2 ;; esac
ROOT=$(git rev-parse --show-toplevel); SHA=$(git rev-parse --verify "$SHA^{commit}"); EVIDENCE=$(cd "$(dirname "$0")" && pwd)
D=$(mktemp -d "${TMPDIR%/}/product-gateway-worker.XXXXXXXX"); chmod 700 "$D"; echo "PRIVATE_RUN=$D SHA=$SHA"
mkdir "$D/home" "$D/sock" "$D/npm-cache" "$D/logs" "$D/nginx" "$D/nginx/logs"; git -C "$ROOT" archive "$SHA" | tar -x -C "$D"
# Copy, never write to the input dependency cache. Offline npm only.
ditto "$NPM_CACHE" "$D/npm-cache"
SB=(/usr/bin/sandbox-exec -p '(version 1)(allow default)(deny network-outbound)(allow network-outbound (remote ip "localhost:*"))')
PATH="/opt/homebrew/bin:/usr/bin:/bin:$PATH"; export PATH
export HOME="$D/home" PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="${PYDEPS:-}" HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 ANONYMIZED_TELEMETRY=false
export TMPDIR="$D/home"
export DATABASE_URL="postgresql+asyncpg://$(whoami)@127.0.0.1:15464/p4" APP_ENV=development ENABLE_SAMPLE_DATA=false EMBEDDING_MODEL_NAME=simple-dev-embedder
export LLM_PROVIDER=stub VISION_PROVIDER=stub ASR_PROVIDER=stub TTS_PROVIDER=stub ADMIN_PASSWORD=synthetic ADMIN_TOKEN_SECRET=synthetic-local-test-secret CASS_ENABLED=true DEMO_SYNTHETIC_CONFIRM=1
if [ -n "${DEMO_DOCX_PATH:-}${DEMO_SCAN_PATH:-}${KNOWLEDGE_OCR_EXECUTABLE:-}" ]; then
  : "${DEMO_DOCX_PATH:?Set an absolute path to the synthetic DOCX}" "${DEMO_SCAN_PATH:?Set an absolute path to the synthetic scan}" "${KNOWLEDGE_OCR_EXECUTABLE:?Set an absolute path to the local OCR executable}"
  for path in "$DEMO_DOCX_PATH" "$DEMO_SCAN_PATH" "$KNOWLEDGE_OCR_EXECUTABLE"; do
    case "$path" in /*) ;; *) echo "An absolute fixture or executable path is required" >&2; exit 1 ;; esac
    test -f "$path"
  done
  test -x "$KNOWLEDGE_OCR_EXECUTABLE"
  export KNOWLEDGE_OCR_ENABLED=true KNOWLEDGE_OCR_ENGINE=tesseract KNOWLEDGE_OCR_LANGUAGE=chi_sim LC_ALL=en_US.UTF-8
  shasum -a 256 "$DEMO_DOCX_PATH" "$DEMO_SCAN_PATH" >"$D/logs/import-fixtures.log"
fi
export LLM_BASE_URL=http://127.0.0.1:18765/v1 LLM_API_KEY=synthetic LLM_MODEL=synthetic
export MIME_TYPES
export ADMIN_URL=http://admin.localhost:18144 TOURIST_URL=http://guide.localhost:15144 PYTHON="$PY" BACKEND="$D/backend" CHROME
api= provider= nginx_started= pg_started=
cleanup() { set +e; [ -z "$nginx_started" ] || kill "$nginx_started"; [ -z "$api" ] || kill "$api"; [ -z "$provider" ] || kill "$provider"; [ -z "$pg_started" ] || pg_ctl -D "$D/pg" stop -m fast; echo "PRIVATE_EVIDENCE=$D/logs"; }
trap cleanup EXIT
for port in 15464 18044 18765 18144 15144; do if lsof -nP -iTCP:"$port" -sTCP:LISTEN | grep -q LISTEN; then echo "Port in use: $port" >&2; exit 1; fi; done
"$NGINX" -v 2>&1 | tee "$D/logs/versions.log"; "$PY" --version | tee -a "$D/logs/versions.log"; node --version | tee -a "$D/logs/versions.log"; pg_ctl --version | tee -a "$D/logs/versions.log"
(cd "$D/frontend"; "${SB[@]}" npm ci --offline --cache "$D/npm-cache" --no-audit --no-fund >"$D/logs/npm-ci.log" 2>&1; "${SB[@]}" npm run build >"$D/logs/build.log" 2>&1)
if [ "${P4_PACKAGED_STATIC:-0}" = 1 ]; then
  (
    cd "$D"
    for app in tourist admin; do
      "${SB[@]}" "$PY" -B scripts/package_frontend_release.py --app "$app" --release-id "p4-$app" \
        --source-sha "$SHA" --dist "frontend/dist/$app" --output "$D/packs/$app"
    done
    "$PY" - "$SHA" <<'PY'
import json
from pathlib import Path
import sys

apps = ("tourist", "admin")
packages = [json.loads(Path(f"packs/{app}/release.json").read_text()) for app in apps]
Path("backend.synthetic.json").write_text(json.dumps({
    "source_sha": sys.argv[1], "image_digest": "sha256:" + "0" * 64, "schema_head": "local-browser-test",
    "capabilities": sorted({cap for package in packages for cap in package["required_backend_capabilities"]}),
}))
PY
    for app in tourist admin; do
      "${SB[@]}" deploy/scripts/publish-static.sh --app "$app" --release-dir "$D/packs/$app" \
        --web-root "$D/web/$app" --backend-release "$D/backend.synthetic.json" --lock-file "$D/static.lock"
    done
  ) >"$D/logs/static-publish.log" 2>&1
fi
cp "$EVIDENCE/product-p4-browser.mjs" "$D/frontend/p4.mjs"
(cd "$D"; "$PY" -B scripts/render_api_policy.py --check --render-nginx "$D/nginx/generated" --tourist-host guide.localhost --admin-host admin.localhost) >"$D/logs/render.log" 2>&1
# The production map files remain byte-for-byte generated. Adapt local listen,
# root, snippet path, upstream and Host (retain port for Same-Origin checks).
"$PY" - "$D" "${P4_PACKAGED_STATIC:-0}" <<'PY'
from pathlib import Path
import sys, os
p=Path(sys.argv[1]); g=p/'nginx/generated'
for site,port in [('tourist',15144),('admin',18144)]:
 static_root=p/(f'web/{site}/current' if sys.argv[2]=='1' else f'frontend/dist/{site}')
 f=g/f'{site}.conf'; s=f.read_text().replace('listen 80;',f'listen 127.0.0.1:{port};').replace(f'/var/www/{site}/current',str(static_root)).replace('/etc/nginx/snippets/common-api.conf',str(g/'snippets/common-api.conf')); f.write_text(s)
f=g/'snippets/common-api.conf'; f.write_text(f.read_text().replace('http://api:8000','http://127.0.0.1:18044').replace('Host $host;', 'Host $http_host;'))
(p/'nginx/nginx.conf').write_text(f'''worker_processes 1;
pid {p}/nginx/nginx.pid;
error_log {p}/logs/nginx-error.log info;
events {{ worker_connections 1024; }}
http {{ include {os.environ["MIME_TYPES"]}; default_type application/octet-stream; access_log {p}/logs/nginx-access.log; include {g}/tourist-api-map.conf; include {g}/admin-api-map.conf; include {g}/tourist.conf; include {g}/admin.conf; }}
''')
PY
initdb -D "$D/pg" --no-locale --encoding=UTF8 --auth=trust >"$D/logs/initdb.log"; pg_ctl -D "$D/pg" -l "$D/logs/postgres.log" -o "-h 127.0.0.1 -p 15464 -c unix_socket_directories=" start; pg_started=1; createdb -h 127.0.0.1 -p 15464 p4
(cd "$D/backend"; exec "${SB[@]}" "$PY" -m uvicorn main:app --host 127.0.0.1 --port 18044) >"$D/logs/api.log" 2>&1 & api=$!
(cd "$D/backend"; exec "${SB[@]}" "$PY" scripts_local_demo_itinerary_provider.py) >"$D/logs/provider.log" 2>&1 & provider=$!
env -u NGINX "$NGINX" -p "$D/nginx/" -c nginx.conf -t >"$D/logs/nginx-test.log" 2>&1; env -u NGINX "${SB[@]}" "$NGINX" -p "$D/nginx/" -c nginx.conf -g "daemon off;" >"$D/logs/nginx-stdout.log" 2>&1 & nginx_started=$!
for n in $(seq 1 60); do if curl -fsS --noproxy '*' http://127.0.0.1:18044/health >"$D/logs/health.json"; then break; fi; sleep 1; done
curl -fsS --noproxy '*' http://127.0.0.1:18044/health >/dev/null
if [ -n "${DEMO_DOCX_PATH:-}" ]; then
  cp "$EVIDENCE/product-gateway-import.mjs" "$D/frontend/product-gateway-import.mjs"
  (cd "$D/frontend"; "${SB[@]}" node product-gateway-import.mjs) >"$D/logs/import-browser.log" 2>&1
fi
(cd "$D/frontend"; LLM_PROVIDER=demo_synthetic "${SB[@]}" node p4.mjs) >"$D/logs/browser.log" 2>&1
psql -h 127.0.0.1 -p 15464 -d p4 -c "select id,status,fence,base_revision from tool_jobs; select job_id,outcome,external_state from tool_attempts; select job_id,seq,event_type from tool_events order by job_id,seq;" >"$D/logs/db-proof.log"
psql -h 127.0.0.1 -p 15464 -d p4 -v ON_ERROR_STOP=1 -c "DO \$\$ BEGIN IF (SELECT count(*) FROM tool_jobs j JOIN tool_attempts a ON a.job_id=j.id WHERE j.status='succeeded' AND j.base_revision=2 AND a.outcome='succeeded' AND a.external_state='confirmed_success') <> 1 THEN RAISE EXCEPTION 'worker result missing'; END IF; END \$\$;" >>"$D/logs/db-proof.log"
echo 'GATEWAY WORKER PASS'
