#!/bin/sh
# Usage: sh run-private-offline-e2e.sh HANDOFF_DIR NODE PLAYWRIGHT_NODE_MODULES CHROME PRIVATE_TEMP_ROOT
set -eu
umask 077
repo_root=$(git rev-parse --show-toplevel)
handoff=${1:?handoff directory}
node=${2:?Node executable}
playwright_modules=${3:?node_modules directory containing playwright-core}
chrome=${4:?Chrome executable}
temp_root=${5:?private temp root}
test -x "$node" && test -x "$chrome"
test -f "$handoff/private-web.tar.gz"
test -d "$playwright_modules/playwright-core"
(cd "$handoff" && shasum -a 256 -c SHA256SUMS)
archive_sha=$(shasum -a 256 "$handoff/private-web.tar.gz" | awk '{print $1}')
expected=$(awk '$2 == "private-web.tar.gz" {print $1}' "$handoff/SHA256SUMS")
test "$archive_sha" = "$expected"
work=$(mktemp -d "$temp_root/private-offline.XXXXXX")
mkdir -p "$work/src" "$work/home" "$work/fixtures/frontend/node_modules"
archive="$work/private-web.tar.gz"
cp "$handoff/private-web.tar.gz" "$archive"
tar -xzf "$archive" -C "$work/src"
(cd "$work/src/private-web" && shasum -a 256 -c SHA256SUMS)
test "$(cat "$work/src/private-web/SOURCE_SHA")" = db06e2b8978c73d990ed2dc1057e1b043cd4051e
test -f "$work/src/private-web/tourist/p4-tourist/offline.html"
mkdir -p "$work/fixtures/frontend/tests/e2e" "$work/fixtures/frontend/scripts"
git -C "$repo_root" archive db06e2b8978c73d990ed2dc1057e1b043cd4051e frontend/tests/e2e/offline.e2e.mjs frontend/scripts/offline-test-server.mjs > "$work/source.tar"
tar -xf "$work/source.tar" -C "$work/fixtures"
(cd "$(dirname "$0")" && patch -p1 -d "$work/fixtures" < offline-private.patch)
# Resolve through a temporary symlink named playwright-core; no loader or repo dependency changes.
ln -s "$playwright_modules/playwright-core" "$work/fixtures/frontend/node_modules/playwright-core"
dist="$work/src/private-web/tourist/p4-tourist"
if env -i HOME="$work/home" PATH="$(dirname "$node"):/usr/bin:/bin" \
  OFFLINE_DIST_DIR="$dist" OFFLINE_PRIVATE_PACKAGE=1 OFFLINE_EVIDENCE_DIR="$work/evidence" \
  PLAYWRIGHT_EXECUTABLE_PATH="$chrome" \
  sandbox-exec -p '(version 1)(allow default)(deny network-outbound (remote ip "*:*"))(allow network-outbound (remote ip "localhost:*"))' \
  "$node" "$work/fixtures/frontend/tests/e2e/offline.e2e.mjs" > "$work/offline-e2e.log" 2>&1; then
  status=0
else
  status=$?
fi
printf 'exit=%s\n' "$status" > "$work/exit-code.txt"
cat "$work/offline-e2e.log"
printf 'Run evidence: %s\n' "$work"
exit "$status"
