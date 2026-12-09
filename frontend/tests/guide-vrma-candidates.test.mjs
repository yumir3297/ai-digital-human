// Automated tests for the vendored guide-use VRMA candidates (batches 2+3,
// experimental, manual preview only: Rocketbox MIT x6 and Overte Apache-2.0
// x3, all redistributed by Hanami at the pinned commit).
//
// Verifies, in Node (no browser, no WebGL rendering):
//   1. every vendored guide_*.vrma matches the pinned index (sha256, size,
//      upstream path, license), and the license texts are present;
//   2. every clip parses with the pinned duration/frame/bone shape, carries
//      no expression or lookAt tracks, and only the hips translation slot;
//   3. the measured hips translation envelope matches the per-file pin
//      (the runtime drops translation, so the envelope is a pinned diagnostic);
//   4. every clip is a full-body motion (hips, both legs, both feet keyed,
//      lower-body motion matches the pin) and samples onto the shared
//      male-guide.vrm preview model;
//   5. the nine clips are registered for manual preview only, labelled
//      experimental, and unreachable from every automatic scheduling surface;
//   6. the measured-but-rejected candidates (Hanami rb-wave, rb-wave-2,
//      rb-nod-3 and Open-VRMA KayKit Cheering) stay excluded: the batch
//      surface is pinned to the nine vendored candidates (registry, preview
//      list, index pins and licenses), the rejections stay documented in the
//      index, and the clips longer than the 6500 ms playback window are
//      time-compressed by the shared source-time remap
//      (ThreeAvatar.getAvatarActionClipTime), never truncated.
//
// Run (from frontend/):
//   npm test                # node --test tests/
//   node --test tests/guide-vrma-candidates.test.mjs
//
// The tracked VRM models are read locally for testing only; they are never
// copied or redistributed (see public/motions/CREDITS.md).

// three.js loaders reference browser globals; polyfill before the imports.
globalThis.self = globalThis;
globalThis.window = globalThis;
globalThis.createImageBitmap = globalThis.createImageBitmap || (async () => ({
  width: 1,
  height: 1,
  close() {},
}));

import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";
import test from "node:test";
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";

const [THREE, { GLTFLoader }, { MeshoptDecoder }, { VRMLoaderPlugin }, { VRMAnimationLoaderPlugin }] = await Promise.all([
  import("three"),
  import("three/addons/loaders/GLTFLoader.js"),
  import("three/examples/jsm/libs/meshopt_decoder.module.js"),
  import("@pixiv/three-vrm"),
  import("@pixiv/three-vrm-animation"),
]);
const { createVrmaSamples } = await import("../src/components/vrma-samples.js");
const {
  AVATAR_ACTIONS,
  ACTIVE_AVATAR_ACTION_NAMES,
  AVATAR_STATE_ACTIONS,
  GREETING_ACTIONS,
  getAvatarIntentAction,
  selectSpeakingAction,
  selectGreetingAction,
} = await import("../src/components/avatar-actions.js");

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const modelsDir = path.join(root, "public", "models");
const motionsDir = path.join(root, "public", "motions");
const indexPath = path.join(motionsDir, "guide-vrma-index.json");

const index = JSON.parse(fs.readFileSync(indexPath, "utf8"));
const entries = index.entries;
const GUIDE_NAMES = entries.map((entry) => entry.local.replace(/\.vrma$/, ""));

function sha256(bytes) {
  return crypto.createHash("sha256").update(bytes).digest("hex");
}

async function loadVrma(filePath) {
  const loader = new GLTFLoader();
  loader.setMeshoptDecoder(MeshoptDecoder);
  loader.register((parser) => new VRMAnimationLoaderPlugin(parser));
  const gltf = await loader.parseAsync(fs.readFileSync(filePath).buffer.slice(0));
  const vrma = gltf.userData.vrmAnimations?.[0];
  if (!vrma) throw new Error(`no VRM animation in ${filePath}`);
  return vrma;
}

let vrmaFixtures;
try {
  vrmaFixtures = new Map();
  for (const entry of entries) {
    vrmaFixtures.set(entry.local, await loadVrma(path.join(motionsDir, entry.local)));
  }
} catch (setupError) {
  test("setup: guide candidate VRMA fixtures loaded", () => {
    assert.fail(`fixture setup failed: ${setupError?.message || setupError}`);
  });
  vrmaFixtures = new Map();
}

// Maximum angular deviation of any frame from the first frame, in radians.
function maxDeviationFromFirst(track) {
  const n = track.times.length;
  if (n < 2) return 0;
  const q0 = new THREE.Quaternion().fromArray(track.values, 0);
  const qi = new THREE.Quaternion();
  let max = 0;
  for (let i = 1; i < n; i += 1) {
    qi.fromArray(track.values, i * 4);
    max = Math.max(max, q0.angleTo(qi));
  }
  return max;
}

const LOWER_BODY_BONES = [
  "hips", "leftUpperLeg", "leftLowerLeg", "rightUpperLeg", "rightLowerLeg",
  "leftFoot", "rightFoot", "leftToes", "rightToes",
];

function measuredLowerBodyMaxDeg(vrma) {
  let max = 0;
  for (const bone of LOWER_BODY_BONES) {
    const track = vrma.humanoidTracks.rotation.get(bone);
    if (track) max = Math.max(max, maxDeviationFromFirst(track));
  }
  return (max * 180) / Math.PI;
}

function measuredHipsMaxCm(vrma) {
  const hips = vrma.humanoidTracks.translation.get("hips");
  const max = { x: 0, y: 0, z: 0 };
  for (let i = 0; i < hips.times.length; i += 1) {
    max.x = Math.max(max.x, Math.abs(hips.values[i * 3] - vrma.restHipsPosition.x));
    max.y = Math.max(max.y, Math.abs(hips.values[i * 3 + 1] - vrma.restHipsPosition.y));
    max.z = Math.max(max.z, Math.abs(hips.values[i * 3 + 2] - vrma.restHipsPosition.z));
  }
  return { x: max.x * 100, y: max.y * 100, z: max.z * 100 };
}

// ---------------------------------------------------------------------------
// 1. Vendored files match the pinned index: names, sha256, size, licenses.
// ---------------------------------------------------------------------------
test("vendored guide files match the pinned index: sha256, size, no extras", () => {
  const onDisk = fs.readdirSync(motionsDir).filter((name) => name.startsWith("guide_") && name.endsWith(".vrma")).sort();
  assert.deepEqual(onDisk, entries.map((entry) => entry.local).sort(),
    "every vendored guide_*.vrma must be pinned in guide-vrma-index.json, and vice versa");
  for (const entry of entries) {
    const bytes = fs.readFileSync(path.join(motionsDir, entry.local));
    assert.equal(bytes.length, entry.bytes, `${entry.local}: byte size must match the pin`);
    assert.equal(sha256(bytes), entry.sha256, `${entry.local}: sha256 must match the pin`);
    assert.ok(entry.upstreamPath, `${entry.local}: upstream path pinned`);
    assert.ok(entry.sourceFile, `${entry.local}: source file pinned`);
    assert.ok(entry.durationSeconds > 0, `${entry.local}: duration pinned`);
    assert.ok(["MIT", "Apache-2.0"].includes(entry.license),
      `${entry.local}: license pinned to a verified source license`);
    assert.ok(/experimental/i.test(entry.status),
      `${entry.local}: status must be experimental, not approved`);
  }
  assert.equal(index.pins.hanami.commit, "5cf4afaac1ad8499d0890101a7c93762bf1dc8b0",
    "index must pin the Hanami redistributor commit");
  assert.equal(index.pins.rocketbox.commit, "0943055db6ec570bcef9f2c8b41c9e5467c808f9",
    "index must pin the Microsoft Rocketbox commit");
  assert.equal(index.pins.overte.commit, "c06508dfa2adb1db9e52350247e1a1177df3d0fe",
    "index must pin the Overte source commit");

  const rocketboxLicense = fs.readFileSync(path.join(motionsDir, index.licenses.Rocketbox.textFile), "utf8");
  assert.ok(rocketboxLicense.includes("Copyright (c) 2020 Microsoft"),
    "LICENSE-Rocketbox.txt must carry the upstream copyright line");
  assert.ok(rocketboxLicense.includes("Permission is hereby granted, free of charge"),
    "LICENSE-Rocketbox.txt must contain the MIT permission grant");
  assert.ok(rocketboxLicense.includes("THE SOFTWARE IS PROVIDED \"AS IS\""),
    "LICENSE-Rocketbox.txt must contain the full MIT disclaimer");
});

// ---------------------------------------------------------------------------
// 2. Every clip parses with the pinned shape and isolates face/gaze/hips.
// ---------------------------------------------------------------------------
for (const entry of entries) {
  test(`${entry.local}: parses with pinned duration/frames/bones, no facial or gaze tracks, one hips translation slot`, () => {
    const vrma = vrmaFixtures.get(entry.local);
    assert.ok(vrma, "fixture loaded");
    assert.ok(Math.abs(vrma.duration - entry.durationSeconds) < 0.051,
      `duration ${vrma.duration} vs pin ${entry.durationSeconds}`);
    const rotation = vrma.humanoidTracks.rotation;
    assert.equal(rotation.size, entry.animatedBones, "animated bone count must match the pin");
    const frameCounts = [...rotation.values()].map((track) => track.times.length);
    assert.equal(Math.max(...frameCounts), entry.frameCount, "max keyframe count must match the pin");
    assert.ok(Math.min(...frameCounts) >= 2, "every track must carry real keyframes");

    // Facial/gaze isolation: the runtime only replays humanoid rotations.
    assert.equal(vrma.expressionTracks.preset.size, 0, "no preset expression tracks");
    assert.equal(vrma.expressionTracks.custom.size, 0, "no custom expression tracks");
    assert.equal(vrma.lookAtTrack, null, "no lookAt track");

    assert.equal(vrma.humanoidTracks.translation.size, 1, "only the hips translation slot");
    assert.ok(vrma.humanoidTracks.translation.get("hips"), "hips translation slot present");
    assert.ok(vrma.restHipsPosition, "restHipsPosition present");
  });
}

// ---------------------------------------------------------------------------
// 3. The hips translation envelope matches the per-file pin. The runtime
//    drops translation, so this pins what is lost at playback.
// ---------------------------------------------------------------------------
for (const entry of entries) {
  test(`${entry.local}: hips translation envelope matches the pin (dropped at playback)`, () => {
    const vrma = vrmaFixtures.get(entry.local);
    const measured = measuredHipsMaxCm(vrma);
    const pinned = entry.hipsMaxCm;
    for (const axis of ["x", "y", "z"]) {
      assert.ok(Math.abs(measured[axis] - pinned[axis]) < 0.11,
        `hips ${axis}: measured ${measured[axis].toFixed(2)} cm vs pin ${pinned[axis]} cm`);
    }
  });
}

test("all nine candidates keep hips within their pinned small envelopes", () => {
  for (const entry of entries) {
    const envelope = entry.hipsMaxCm;
    assert.ok(envelope.y < 3 && envelope.z < 5,
      `${entry.local}: vertical/lateral hips envelope must be small (pin: y ${envelope.y}, z ${envelope.z})`);
  }
});

test("batch 3 candidates keep every hips envelope component within 3 cm", () => {
  // Batch 3 acceptance: the rotation-only runtime drops the hips translation
  // track, so candidates whose envelope would have moved the body visibly
  // (rb-wave 11 cm, rb-wave-2 9.0 / 4.2 / 9.8 cm, KayKit Cheering 16.2 cm)
  // were rejected. The five added clips each keep all three components at or
  // under the 3 cm bound (the largest component is guide_raisehand2's
  // 2.97 cm lateral).
  const batch3 = entries.filter((entry) => [
    "guide_talk.vrma", "guide_talk2.vrma", "guide_deny.vrma",
    "guide_clap2.vrma", "guide_raisehand2.vrma",
  ].includes(entry.local));
  assert.equal(batch3.length, 5, "exactly the five batch-3 candidates");
  for (const entry of batch3) {
    const envelope = entry.hipsMaxCm;
    assert.ok(envelope.x <= 3.01 && envelope.y <= 3.01 && envelope.z <= 3.01,
      `${entry.local}: every hips component must stay <= 3 cm (pin: x ${envelope.x}, y ${envelope.y}, z ${envelope.z})`);
  }
});

// ---------------------------------------------------------------------------
// 4. Full-body shape: hips, both legs and both feet are keyed and the
//    lower-body motion matches the pinned envelope; samples map onto the
//    shared male-guide.vrm preview model.
// ---------------------------------------------------------------------------
for (const entry of entries) {
  test(`${entry.local}: full-body skeleton keyed, lower-body motion matches the pin`, () => {
    const vrma = vrmaFixtures.get(entry.local);
    const rotation = vrma.humanoidTracks.rotation;
    for (const bone of ["hips", "leftUpperLeg", "leftLowerLeg", "rightUpperLeg", "rightLowerLeg", "leftFoot", "rightFoot"]) {
      assert.ok(rotation.has(bone), `${bone} must be keyed for a full-body clip`);
    }
    const measured = measuredLowerBodyMaxDeg(vrma);
    assert.ok(Math.abs(measured - entry.lowerBodyMaxDeg) < 1.1,
      `lower-body motion: measured ${measured.toFixed(1)} deg vs pin ${entry.lowerBodyMaxDeg} deg`);
    assert.ok(rotation.has("head"), "head must be keyed");
    assert.ok(rotation.has("rightUpperArm") || rotation.has("leftUpperArm"),
      "at least one upper arm must be keyed");
  });
}

test("createVrmaSamples maps every guide candidate onto male-guide.vrm", async () => {
  const loader = new GLTFLoader();
  loader.setMeshoptDecoder(MeshoptDecoder);
  loader.register((parser) => new VRMLoaderPlugin(parser));
  const gltf = await loader.parseAsync(
    fs.readFileSync(path.join(modelsDir, "male-guide.vrm")).buffer.slice(0),
  );
  const vrm = gltf.userData.vrm;
  assert.ok(vrm?.humanoid, "male-guide.vrm loads with a humanoid");
  const parts = { __vrm: vrm };

  for (const entry of entries) {
    const vrma = vrmaFixtures.get(entry.local);
    const samples = createVrmaSamples(parts, vrma);
    assert.ok(samples.length > 0, `${entry.local}: samples produced`);
    let mappedTracks = 0;
    for (const [boneName, track] of vrma.humanoidTracks.rotation) {
      const bone = vrm.humanoid.getNormalizedBoneNode(boneName);
      if (!bone) continue; // bone missing on this rig: runtime skips it too
      mappedTracks += 1;
      const sample = samples.find((item) => item.bone === bone);
      assert.ok(sample, `${entry.local}: sample exists for ${boneName}`);
      assert.deepEqual(sample.times, track.times, `${entry.local}: shared times for ${boneName}`);
      assert.deepEqual(sample.values, track.values, `${entry.local}: VRM 1.x values unchanged for ${boneName}`);
    }
    assert.equal(samples.length, mappedTracks, `${entry.local}: no extra samples beyond mapped bones`);
  }
});

// ---------------------------------------------------------------------------
// 5. The nine clips are registered for manual preview only, labelled
//    experimental, and never selected by the automatic
//    state/greeting/speaking/intent scheduling surfaces.
// ---------------------------------------------------------------------------
test("guide candidates are experimental manual previews in the action registry", () => {
  const guideSet = new Set(GUIDE_NAMES);
  for (const entry of entries) {
    const name = entry.local.replace(/\.vrma$/, "");
    const definition = AVATAR_ACTIONS[name];
    assert.ok(definition, `${name} registered in AVATAR_ACTIONS`);
    assert.equal(definition.kind, "vrma", `${name} uses the VRMA loader`);
    assert.equal(definition.file, entry.local, `${name} points at the pinned file`);
    assert.ok(definition.label.includes("实验"),
      `${name} label must mark the candidate as experimental: ${definition.label}`);
    assert.ok(definition.durationMs > 0 && definition.durationMs <= 6500,
      `${name} duration capped by the shared 6500 ms playback window`);
    assert.ok(ACTIVE_AVATAR_ACTION_NAMES.includes(name), `${name} listed for admin preview`);
  }
  const activeGuideNames = ACTIVE_AVATAR_ACTION_NAMES.filter((n) => n.startsWith("guide_")).sort();
  assert.deepEqual(activeGuideNames, [...GUIDE_NAMES].sort(),
    "exactly the nine pinned candidates are previewable under a guide_* name");
  const registeredGuideVrma = Object.keys(AVATAR_ACTIONS)
    .filter((n) => n.startsWith("guide_") && AVATAR_ACTIONS[n].kind === "vrma").sort();
  assert.deepEqual(registeredGuideVrma, [...GUIDE_NAMES].sort(),
    "exactly the nine pinned candidates are registered as guide_* VRMA actions");

  // No automatic scheduling surface may produce a guide candidate.
  const stateActions = Object.values(AVATAR_STATE_ACTIONS).flatMap((s) => s.actions.map((a) => a.action));
  for (const action of [...stateActions, ...GREETING_ACTIONS]) {
    assert.ok(!guideSet.has(action), `${action} must not be a guide candidate`);
  }
  for (const preset of ["modern", "monk", "hanfu"]) {
    for (const intent of ["greet", "explain", "farewell", "remind", "think"]) {
      assert.ok(!guideSet.has(getAvatarIntentAction(intent, preset)),
        `intent ${intent}/${preset} must not resolve to a guide candidate`);
    }
  }
  for (const text of ["你好，欢迎来到展厅", "这件文物出土于商代", "再见，欢迎下次再来"]) {
    assert.ok(!guideSet.has(selectSpeakingAction(text)), "speaking gestures must stay non-guide");
  }
  for (let i = 0; i < GREETING_ACTIONS.length * 2; i += 1) {
    assert.ok(!guideSet.has(selectGreetingAction()), "greetings must stay non-guide");
  }
});

// ---------------------------------------------------------------------------
// 6. The rejected candidates stay excluded with no residue beyond the nine
//    pinned candidates, and long clips are time-compressed by the shared
//    source-time remap, never truncated.
// ---------------------------------------------------------------------------
test("rejected wave/nod/cheer candidates leave no residue beyond the nine pinned candidates", () => {
  // The measured-but-rejected candidates (Hanami rb-wave, rb-wave-2,
  // rb-nod-3, Open-VRMA KayKit Cheering) were never vendored. Instead of
  // asserting their absence name by name, the batch surface is pinned to the
  // nine vendored candidates: the index pins and licenses must cover exactly
  // the nine candidates' sources, their license texts must be present, and
  // the rejection rationale must stay documented in the index.
  assert.deepEqual(Object.keys(index.licenses).sort(), ["Overte", "Rocketbox"],
    "index licenses must cover exactly the nine vendored candidates' sources");
  assert.deepEqual(Object.keys(index.pins).sort(), ["hanami", "overte", "rocketbox"],
    "index pins must cover exactly the nine vendored candidates' sources");
  for (const license of Object.values(index.licenses)) {
    assert.ok(fs.existsSync(path.join(motionsDir, license.textFile)),
      `${license.textFile} must be present next to the vendored clips`);
  }
  assert.ok(!fs.existsSync(path.join(motionsDir, "LICENSE-KayKit.txt")),
    "no KayKit asset is vendored, so LICENSE-KayKit.txt must not be present");
  assert.match(index.description, /rb-wave/,
    "the rejected Hanami wave must stay documented in the index description");
  assert.match(index.description, /rb-wave-2/,
    "the rejected Hanami two-arm wave must stay documented in the index description");
  assert.match(index.description, /rb-nod-3/,
    "the rejected Hanami nod variant must stay documented in the index description");
  assert.match(index.description, /KayKit/,
    "the rejected KayKit cheer must stay documented in the index description");
});

test("long clips are time-compressed into the 6500 ms window, never truncated", () => {
  // The runtime remaps source time as
  //   seconds = (elapsedMs / action.durationMs) * clipDurationSeconds
  // (ThreeAvatar.getAvatarActionClipTime), so a clip whose file is longer
  // than its playback window is compressed and plays to its end; it is never
  // cut short. This test pins the registry side of that contract: the
  // playback duration equals min(source duration, 6500 ms) and every clip
  // longer than the window is recorded with its full source duration.
  for (const entry of entries) {
    const name = entry.local.replace(/\.vrma$/, "");
    const definition = AVATAR_ACTIONS[name];
    const clipMs = Math.round(entry.durationSeconds * 1000);
    const expectedDurationMs = Math.min(clipMs, 6500);
    assert.equal(definition.durationMs, expectedDurationMs,
      `${name}: playback duration must be min(source, 6500 ms) so the remap covers the whole clip`);
    if (entry.durationSeconds > 6.5) {
      assert.ok(expectedDurationMs === 6500 && clipMs > 6500,
        `${name}: source ${entry.durationSeconds.toFixed(2)} s > 6.5 s window: compressed (${(clipMs / 6500).toFixed(2)}x), not truncated`);
    }
  }
});
