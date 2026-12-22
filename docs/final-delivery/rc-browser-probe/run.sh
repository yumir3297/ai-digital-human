#!/bin/bash
# Run from the clean product worktree. Only an isolated copy of P4 is instrumented.
set -euo pipefail
umask 077
: "${SHA:?Set the full candidate SHA}" "${TMPDIR:?Set an approved private temporary root}"
: "${DEMO_DOCX_PATH:?Set the local synthetic P4 DOCX}" "${DEMO_SCAN_PATH:?Set the local synthetic P4 PDF}"
: "${KNOWLEDGE_OCR_EXECUTABLE:?Set the local OCR executable}"
root=$(git rev-parse --show-toplevel)
probe_dir=$(cd "$(dirname "$0")" && pwd)
if [[ "$SHA" != "$(git -C "$root" rev-parse --verify "$SHA^{commit}")" ]]; then
  echo 'SHA must be a full commit ID' >&2
  exit 2
fi
if [[ -n "$(git -C "$root" status --porcelain)" || "$SHA" != "$(git -C "$root" rev-parse HEAD)" ]]; then
  echo 'Run from a clean checkout of SHA (probe files can live in a separate checkout)' >&2
  exit 2
fi
if [[ "$TMPDIR" != /* || ! -d "$TMPDIR" ]]; then
  echo 'TMPDIR must be an existing absolute path' >&2
  exit 2
fi
# Refuse accidental substitutes: this probe is intentionally tied to P4's synthetic fixtures.
docx_sha=$(shasum -a 256 < "$DEMO_DOCX_PATH")
scan_sha=$(shasum -a 256 < "$DEMO_SCAN_PATH")
[[ "${docx_sha%% *}" == c061d9072a6aa79917cbdf284f83a4eeffa9012d399e05b06be598e5c35a17b2 ]]
[[ "${scan_sha%% *}" == 1d2674ca3871980daf24eb872bef3d869f26bf6574a9dfbec54a6c73c4b8bfc5 ]]

wrapper=$(mktemp -d "${TMPDIR%/}/rc-browser-wrapper.XXXXXXXX")
evidence=docs/final-delivery/evidence
for file in run-product-ui-worker.sh product-gateway-import.mjs product-p4-browser.mjs; do
  git -C "$root" show "$SHA:$evidence/$file" > "$wrapper/$file"
done
cp "$probe_dir/tourist-reference.mjs" "$wrapper/tourist-reference.mjs"
(
  cd "$wrapper"
  shasum -a 256 run-product-ui-worker.sh product-gateway-import.mjs product-p4-browser.mjs tourist-reference.mjs
) > "$wrapper/input-sha256.txt"

# Insert after DOCX/OCR, before the original itinerary browser. Fail closed if that anchor changes.
awk '
  /^\(cd "\$D\/frontend"; LLM_PROVIDER=demo_synthetic / {
    print "cp \"$EVIDENCE/tourist-reference.mjs\" \"$D/frontend/rc-tourist-reference.mjs\""
    print "rc_probe_exit=0"
    print "(cd \"$D/frontend\"; RC_EVIDENCE_DIR=\"$D/logs\" \"${SB[@]}\" node rc-tourist-reference.mjs) >\"$D/logs/rc-tourist-reference.log\" 2>&1 || rc_probe_exit=$?"
    print "echo \"RC_PROBE_EXIT=$rc_probe_exit\""
    n++
  }
  { print }
  END {
    if (n != 1) exit 2
    print "exit \"$rc_probe_exit\""
  }
' "$wrapper/run-product-ui-worker.sh" > "$wrapper/run-instrumented.sh"
/bin/bash -n "$wrapper/run-instrumented.sh"
(cd "$wrapper"; shasum -a 256 run-instrumented.sh) > "$wrapper/instrumented-sha256.txt"
echo "RC_WRAPPER=$wrapper"

# The P4 runner itself clears the environment and uses a freshly archived source tree.
cd "$root"
set +e
P4_PACKAGED_STATIC=1 /bin/bash "$wrapper/run-instrumented.sh" 2>&1 | tee "$wrapper/run.log"
statuses=("${PIPESTATUS[@]}")
set -e
result=${statuses[0]}
if [[ "$result" == 0 ]]; then result=${statuses[1]}; fi
printf '%s\n' "$result" > "$wrapper/exit-code.txt"
exit "$result"
