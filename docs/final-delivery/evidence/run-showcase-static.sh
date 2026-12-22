#!/bin/sh
# macOS loopback acceptance. Run from the integration repository root.
set -eu
umask 077

revision=${1:?usage: sh run-showcase-static.sh REV PYTHON NPM_CACHE PRIVATE_TEMP_ROOT}
python=${2:?absolute path to the test Python interpreter}
npm_cache=${3:?absolute path to the populated offline npm cache}
temp_root=${4:?absolute path to a private temporary root}
node_bin=$(dirname "$(command -v node)")
test_path="$(dirname "$python"):$node_bin:/opt/homebrew/bin:/usr/bin:/bin"
evidence="$PWD/docs/final-delivery/evidence"
sha=$(git rev-parse --verify "$revision^{commit}")
work=$(mktemp -d "$temp_root/integration-static.XXXXXX")
printf 'Static acceptance source: %s; private evidence: %s\n' "$sha" "$work"
mkdir "$work/src" "$work/home"
printf '%s\n' "$sha" > "$work/sha"
git archive "$sha" > "$work/source.tar"
tar -xf "$work/source.tar" -C "$work/src"
cp -R "$npm_cache" "$work/npm-cache"
cd "$work/src"

run_offline() {
    env -i HOME="$work/home" PATH="$test_path" PUBLIC_BUILD_MODE="${PUBLIC_BUILD_MODE:-}" \
        npm_config_userconfig="$work/user-npmrc" npm_config_globalconfig="$work/global-npmrc" \
        PYTHONDONTWRITEBYTECODE=1 sandbox-exec -p '(version 1)(allow default)(deny network-outbound (remote ip "*:*"))' "$@"
}

build() {
    (cd frontend; run_offline npm run build) > "$work/build-$1.log" 2>&1
}

package() {
    for app in tourist admin; do
        run_offline "$python" scripts/package_frontend_release.py --app "$app" \
            --release-id "$app-v6-$1" --source-sha "$sha" --dist "frontend/dist/$app" \
            --output "$work/packs/$app-v6-$1"
    done
}

(cd frontend; run_offline npm ci --cache "$work/npm-cache" --offline --no-audit --no-fund --strict-peer-deps) > "$work/install.log" 2>&1
run_offline "$python" -m unittest scripts/test_static_release_contract.py -v > "$work/contracts.log" 2>&1 || { tail -45 "$work/contracts.log" >&2; exit 1; }
PUBLIC_BUILD_MODE= build default
package default
cp -R frontend/dist "$work/dist-default"
PUBLIC_BUILD_MODE=licensed build explicit
package explicit
PUBLIC_BUILD_MODE=internal build internal
for app in tourist admin; do
    if run_offline "$python" scripts/package_frontend_release.py --app "$app" --release-id "$app-internal" \
        --source-sha "$sha" --dist "frontend/dist/$app" --output "$work/packs/$app-internal" > "$work/reject-$app.log" 2>&1; then
        printf 'Internal package unexpectedly accepted: %s\n' "$app" >&2
        exit 1
    else
        test "$?" -eq 2
        grep -F 'internal-mode build is not packageable' "$work/reject-$app.log"
        test ! -e "$work/packs/$app-internal"
    fi
done
run_offline "$python" "$evidence/showcase-v6-release.py" "$work" > "$work/release.log" 2>&1 || { tail -40 "$work/release.log" >&2; exit 1; }

cp "$evidence/showcase-v6-sw.mjs" frontend/showcase-v6-sw.mjs
env -i HOME="$work/home" PATH="$test_path" V6_NATIVE_SANDBOX=0 sandbox-exec \
    -p '(version 1)(allow default)(deny network-outbound (remote ip "*:*"))(allow network-outbound (remote ip "localhost:*"))' \
    node frontend/showcase-v6-sw.mjs "$work" > "$work/sw.log" 2>&1 || { tail -40 "$work/sw.log" >&2; exit 1; }
cat "$work/release.log" "$work/sw.log"
