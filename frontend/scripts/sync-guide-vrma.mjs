// Sync the two approved guide-use VRMA candidates.
//
// Sources (all pinned by revision and sha256, all redistributed by the Hanami
// project under the notices in its vrma/NOTICE.md at the pinned commit):
//   - Undi95/Hanami @ 5cf4afa...  vrma/rb-listen.vrma
//       (Microsoft Rocketbox animation, MIT; see LICENSE-Rocketbox.txt)
//   - Undi95/Hanami @ 5cf4afa...  vrma/raise-hand-2.vrma
//       (Overte animation, Apache-2.0; see LICENSE-Overte.txt)
//
// The other seven experimental candidates from batch 2+3 were removed after
// user selection: they were not checked in the admin review.
// No Hanami AGPL code is vendored: only the animation data redistributed
// under the notices in Hanami's vrma/NOTICE.md.
//
// Usage (from frontend/):
//   node scripts/sync-guide-vrma.mjs           # download missing/mismatched files
//   node scripts/sync-guide-vrma.mjs --check   # verify local files only, no network
import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";
import { fileURLToPath } from "node:url";

const HANAMI_COMMIT = "5cf4afaac1ad8499d0890101a7c93762bf1dc8b0";
const HANAMI_BASE = `https://raw.githubusercontent.com/Undi95/Hanami/${HANAMI_COMMIT}/vrma`;

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const destDir = path.join(root, "public", "motions");

// Pinned upstream URL -> local name -> upstream SHA-256. Any change here is a
// licensing decision: update guide-vrma-index.json and the license notices
// together.
const PINNED = [
  { url: `${HANAMI_BASE}/rb-listen.vrma`, local: "guide_listen.vrma", sha256: "e3d9fa72f0bd27cc7fb18e9bdf809de607d6d4731f18c246efd976fb12e7f153" },
  { url: `${HANAMI_BASE}/raise-hand-2.vrma`, local: "guide_raisehand2.vrma", sha256: "418c51c387cce8691b79350264f5cdddb9fb9e287e878d910ca8aa2a9a621d1d" },
];

function sha256(bytes) {
  return crypto.createHash("sha256").update(bytes).digest("hex");
}

function statusOf(entry) {
  const target = path.join(destDir, entry.local);
  if (!fs.existsSync(target)) return { entry, state: "missing", bytes: 0 };
  const bytes = fs.readFileSync(target);
  const hash = sha256(bytes);
  return hash === entry.sha256
    ? { entry, state: "ok", bytes: bytes.length }
    : { entry, state: "mismatch", bytes: bytes.length, hash };
}

const checkOnly = process.argv.includes("--check");
let failed = false;

for (const entry of PINNED) {
  const status = statusOf(entry);
  if (status.state === "ok") {
    console.log(`ok        ${entry.local} (${status.bytes} bytes)`);
    continue;
  }
  if (checkOnly) {
    console.error(`BAD       ${entry.local}: ${status.state}${status.hash ? ` (${status.hash})` : ""}`);
    failed = true;
    continue;
  }
  console.log(`download  ${entry.url}`);
  const response = await fetch(entry.url, { redirect: "follow" });
  if (!response.ok) {
    console.error(`FAILED    ${entry.local}: HTTP ${response.status}`);
    failed = true;
    continue;
  }
  const bytes = Buffer.from(await response.arrayBuffer());
  const hash = sha256(bytes);
  if (hash !== entry.sha256) {
    console.error(`REJECT    ${entry.local}: sha256 ${hash} != pinned ${entry.sha256}`);
    failed = true;
    continue;
  }
  fs.writeFileSync(path.join(destDir, entry.local), bytes);
  console.log(`ok        ${entry.local} (${bytes.length} bytes, sha256 verified)`);
}

if (failed) process.exit(1);
console.log(`\n${PINNED.length} guide candidates synced from Hanami commit ${HANAMI_COMMIT}.`);
