// Sync the pinned Apache-2.0 Overte-derived VRMA preview motions.
//
// Source: Overte project animations (Apache-2.0), converted to VRMA 1.0 by the
// Hanami project and redistributed under the Apache-2.0 notice in its
// vrma/NOTICE.md. We only vendor the six Overte-derived clips (no AGPL code,
// no Rocketbox/CMU/other files). See public/motions/overte-index.json and
// public/motions/LICENSE-Overte.txt for the full provenance.
//
// Usage (from frontend/):
//   node scripts/sync-overte-vrma.mjs           # download missing/mismatched files
//   node scripts/sync-overte-vrma.mjs --check   # verify local files only, no network
import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";
import { fileURLToPath } from "node:url";

const SOURCE_COMMIT = "5cf4afaac1ad8499d0890101a7c93762bf1dc8b0";
const SOURCE_BASE = `https://raw.githubusercontent.com/Undi95/Hanami/${SOURCE_COMMIT}/vrma`;

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const destDir = path.join(root, "public", "motions");

// Pinned upstream path -> local name -> upstream SHA-256. Any change here is a
// licensing decision: update overte-index.json and the license notice together.
const PINNED = [
  { upstream: "idle.vrma", local: "overte_idle.vrma", sha256: "9563c582418bd5b51da473ea85b41722cb5304f84128935c3b570c72316c444a" },
  { upstream: "idle-talking.vrma", local: "overte_talk.vrma", sha256: "74f50c1b63bb8c2b19276dd7db26c9e8096da72acb521d4e635b059730e78bd8" },
  { upstream: "nod.vrma", local: "overte_nod.vrma", sha256: "c5f715092eacacc827b52c984ebd5c8b8d991b2e34102fbc03235b01c6bcbbe8" },
  { upstream: "think.vrma", local: "overte_think.vrma", sha256: "e28485c2606b4b27869dee84d0a4be7cff9d6eb1a573cf1ea33b3d5a4b5aa3f9" },
  { upstream: "extra/point.vrma", local: "overte_point.vrma", sha256: "ea5c30adaa5d3bec3b796ca46ee22677061908965e8fd20c5f414fe4c8068965" },
  { upstream: "neutral.vrma", local: "overte_neutral.vrma", sha256: "91642c3593383d6b8e3d7ae2e5e408abac89a2baa31d2c1a3b625a46b0ab92b6" },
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
  const url = `${SOURCE_BASE}/${entry.upstream}`;
  console.log(`download  ${url}`);
  const response = await fetch(url, { redirect: "follow" });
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
console.log(`\n${PINNED.length} files synced from Hanami commit ${SOURCE_COMMIT} (Overte Apache-2.0 conversions).`);
