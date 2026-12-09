// Sync the pinned guide-use VRMA candidates (batches 2+3, experimental).
//
// Sources (all pinned by revision and sha256, all redistributed by the Hanami
// project under the notices in its vrma/NOTICE.md at the pinned commit):
//   - Undi95/Hanami @ 5cf4afa...  vrma/rb-listen.vrma, rb-shrug.vrma,
//       rb-idle-talking.vrma, rb-idle-talking-2.vrma, rb-shake-2.vrma
//       (Microsoft Rocketbox animations, MIT; see LICENSE-Rocketbox.txt)
//   - Undi95/Hanami @ 5cf4afa...  vrma/happy.vrma, raise-hand.vrma,
//       happy-2.vrma, raise-hand-2.vrma
//       (Overte animations, Apache-2.0; see LICENSE-Overte.txt)
//
// Deliberately not vendored:
//   - vrma/rb-wave.vrma: 11 cm lateral hip drift lives in the hips
//     translation track, which the rotation-only runtime replay drops.
//   - vrma/rb-wave-2.vrma: measured 9.0 / 4.2 / 9.8 cm hips translation
//     envelope (x/y/z) plus 37.6 deg of lower-body motion — likewise dropped
//     at playback.
//   - vrma/rb-nod-3.vrma: 3.24 / 3.02 cm hips envelope components exceed the
//     3 cm batch-3 acceptance bound.
//   - Open-VRMA kaykit/medium/Cheering.vrma: 16.2 cm vertical hop likewise
//     dropped at playback (and the file never leaves the ground).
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
  { url: `${HANAMI_BASE}/rb-shrug.vrma`, local: "guide_shrug.vrma", sha256: "40db0f7c6d61200136c3a48f77d8cede1557cc62e468f5aca46cbd80e1da5f47" },
  { url: `${HANAMI_BASE}/happy.vrma`, local: "guide_applaud.vrma", sha256: "55b69cf6ed4213adeba1279cb85015c136cbaa5ecefc5211f4f595fc454d6b39" },
  { url: `${HANAMI_BASE}/raise-hand.vrma`, local: "guide_raisehand.vrma", sha256: "5ff6ce4aaf5bbf0afa93efbb5bbf31cff39e9a844378ac723feaefcc05235a97" },
  { url: `${HANAMI_BASE}/rb-idle-talking.vrma`, local: "guide_talk.vrma", sha256: "3b1c1155dfac93d4d4d3a44deecc17420cd191cbec9b68e795f19bc6d05e0e6e" },
  { url: `${HANAMI_BASE}/rb-idle-talking-2.vrma`, local: "guide_talk2.vrma", sha256: "ae3e14b916060653c00a7938a69a7578c9dcaafb88bbb725d5d697a16542f0a6" },
  { url: `${HANAMI_BASE}/rb-shake-2.vrma`, local: "guide_deny.vrma", sha256: "381ad245f7d86b209f1d66a40c1466c7b360d213b4e371a509002c1493357b09" },
  { url: `${HANAMI_BASE}/happy-2.vrma`, local: "guide_clap2.vrma", sha256: "7bc4b0a91cd1feb0afee4600d5f8d800ba3bc64c07b96ca0faf637ed6da6f9e1" },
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
