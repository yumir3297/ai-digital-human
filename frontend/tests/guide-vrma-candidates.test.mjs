// Automated tests for the two approved guide-use VRMA candidates.
//
// The batch-2+3 experiment originally vendored nine clips. After the user's
// admin review only `guide_listen` (Rocketbox MIT) and `guide_raisehand2`
// (Overte Apache-2.0) were checked and kept. This test pins exactly those two:
//
//   1. files on disk and the index agree (sha256, size, upstream path, license);
//   2. each clip parses with the pinned duration/frame/bone shape, carries no
//      expression/lookAt tracks, and only the hips translation slot;
//   3. the measured hips translation envelope matches the pin (the rotation-only
//      runtime drops translation; the envelope is a pinned diagnostic);
//   4. the full-body skeleton is keyed and the lower-body motion matches the pin;
//   5. both clips map onto the shared male-guide.vrm preview model;
//   6. both actions are registered for manual preview only and the seven
//      unapproved candidates left no file, index or catalog residue.
//
// Run (from frontend/): node --test tests/guide-vrma-candidates.test.mjs
//
// The tracked VRM models are read locally for testing only; they are never
// copied or redistributed (see public/motions/CREDITS.md).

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

const APPROVED = ["guide_listen.vrma", "guide_raisehand2.vrma"];
const REMOVED = [
  "guide_shrug.vrma", "guide_applaud.vrma", "guide_raisehand.vrma",
  "guide_talk.vrma", "guide_talk2.vrma", "guide_deny.vrma", "guide_clap2.vrma",
];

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

async function loadVrm(filePath) {
  const loader = new GLTFLoader();
  loader.setMeshoptDecoder(MeshoptDecoder);
  loader.register((parser) => new VRMLoaderPlugin(parser));
  const gltf = await loader.parseAsync(fs.readFileSync(filePath).buffer.slice(0));
  const vrm = gltf.userData.vrm;
  if (!vrm?.humanoid) throw new Error(`no VRM humanoid in ${filePath}`);
  return { vrm, parts: { __vrm: vrm } };
}

let vrmaFixtures;
try {
  vrmaFixtures = new Map();
  for (const entry of entries) {
    vrmaFixtures.set(entry.local, await loadVrma(path.join(motionsDir, entry.local)));
  }
} catch (setupError) {
  test("setup: approved guide candidate VRMA fixtures loaded", () => {
    assert.fail(`fixture setup failed: ${setupError?.message || setupError}`);
  });
  vrmaFixtures = new Map();
}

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

test("index pins exactly the two approved candidates", () => {
  assert.deepEqual(entries.map((entry) => entry.local).sort(), [...APPROVED].sort(),
    "guide-vrma-index.json must contain only the checked files");
  assert.match(index.status, /approved/i);
  assert.equal(index.pins.hanami.commit, "5cf4afaac1ad8499d0890101a7c93762bf1dc8b0");
  assert.equal(index.pins.rocketbox.commit, "0943055db6ec570bcef9f2c8b41c9e5467c808f9");
  assert.equal(index.pins.overte.commit, "c06508dfa2adb1db9e52350247e1a1177df3d0fe");
});

test("vendored guide files match the index; removed candidates leave no file", () => {
  const onDisk = fs.readdirSync(motionsDir)
    .filter((name) => name.startsWith("guide_") && name.endsWith(".vrma"))
    .sort();
  assert.deepEqual(onDisk, [...APPROVED].sort(),
    "only the two approved guide_*.vrma files may remain on disk");
  for (const name of REMOVED) {
    assert.ok(!fs.existsSync(path.join(motionsDir, name)), `${name} must be deleted`);
  }
  for (const entry of entries) {
    const bytes = fs.readFileSync(path.join(motionsDir, entry.local));
    assert.equal(bytes.length, entry.bytes, `${entry.local}: byte size must match the pin`);
    assert.equal(sha256(bytes), entry.sha256, `${entry.local}: sha256 must match the pin`);
    assert.ok(entry.upstreamPath, `${entry.local}: upstream path pinned`);
    assert.ok(entry.sourceFile, `${entry.local}: source file pinned`);
    assert.ok(entry.durationSeconds > 0, `${entry.local}: duration pinned`);
    assert.ok(["MIT", "Apache-2.0"].includes(entry.license),
      `${entry.local}: license pinned to a verified source license`);
    assert.match(entry.status, /approved/i, `${entry.local}: approved status`);
  }

  const rocketboxLicense = fs.readFileSync(path.join(motionsDir, index.licenses.Rocketbox.textFile), "utf8");
  assert.ok(rocketboxLicense.includes("Copyright (c) 2020 Microsoft"));
  assert.ok(rocketboxLicense.includes("Permission is hereby granted, free of charge"));
  assert.ok(rocketboxLicense.includes('THE SOFTWARE IS PROVIDED "AS IS"'));
});

for (const entry of entries) {
  test(`${entry.local}: pinned shape, no facial/gaze tracks, hips envelope`, () => {
    const vrma = vrmaFixtures.get(entry.local);
    assert.ok(vrma, "fixture loaded");
    assert.ok(Math.abs(vrma.duration - entry.durationSeconds) < 0.051,
      `duration ${vrma.duration} vs pin ${entry.durationSeconds}`);
    const rotation = vrma.humanoidTracks.rotation;
    assert.equal(rotation.size, entry.animatedBones, "animated bone count must match the pin");
    const frameCounts = [...rotation.values()].map((track) => track.times.length);
    assert.equal(Math.max(...frameCounts), entry.frameCount, "max keyframe count must match the pin");
    assert.ok(Math.min(...frameCounts) >= 2, "every track must carry real keyframes");

    assert.equal(vrma.expressionTracks.preset.size, 0, "no preset expression tracks");
    assert.equal(vrma.expressionTracks.custom.size, 0, "no custom expression tracks");
    assert.equal(vrma.lookAtTrack, null, "no lookAt track");

    assert.equal(vrma.humanoidTracks.translation.size, 1, "only the hips translation slot");
    assert.ok(vrma.humanoidTracks.translation.get("hips"), "hips translation slot present");
    assert.ok(vrma.restHipsPosition, "restHipsPosition present");

    const measured = measuredHipsMaxCm(vrma);
    for (const axis of ["x", "y", "z"]) {
      assert.ok(Math.abs(measured[axis] - entry.hipsMaxCm[axis]) < 0.11,
        `hips ${axis}: measured ${measured[axis].toFixed(2)} cm vs pin ${entry.hipsMaxCm[axis]} cm`);
      assert.ok(entry.hipsMaxCm[axis] < 3.01,
        `${entry.local}: hips ${axis} envelope must stay under 3 cm at playback`);
    }
  });
}

for (const entry of entries) {
  test(`${entry.local}: full-body skeleton keyed and lower-body motion matches the pin`, () => {
    const vrma = vrmaFixtures.get(entry.local);
    const rotation = vrma.humanoidTracks.rotation;
    for (const bone of ["hips", "leftUpperLeg", "leftLowerLeg", "rightUpperLeg", "rightLowerLeg", "leftFoot", "rightFoot"]) {
      assert.ok(rotation.has(bone), `${bone} must be keyed for a full-body clip`);
    }
    assert.ok(rotation.has("head"), "head must be keyed");
    assert.ok(rotation.has("rightUpperArm") || rotation.has("leftUpperArm"),
      "at least one upper arm must be keyed");
    const measured = measuredLowerBodyMaxDeg(vrma);
    assert.ok(Math.abs(measured - entry.lowerBodyMaxDeg) < 1.1,
      `lower-body motion: measured ${measured.toFixed(1)} deg vs pin ${entry.lowerBodyMaxDeg} deg`);
  });
}

test("createVrmaSamples maps both candidates onto male-guide.vrm", async () => {
  const { parts } = await loadVrm(path.join(modelsDir, "male-guide.vrm"));
  for (const entry of entries) {
    const vrma = vrmaFixtures.get(entry.local);
    const samples = createVrmaSamples(parts, vrma);
    assert.ok(samples.length > 0, `${entry.local}: samples produced`);
    const mappedTracks = [];
    for (const [boneName, track] of vrma.humanoidTracks.rotation) {
      const bone = parts.__vrm.humanoid.getNormalizedBoneNode(boneName);
      if (!bone) continue;
      mappedTracks.push(boneName);
      const sample = samples.find((item) => item.bone === bone);
      assert.ok(sample, `${entry.local}: sample exists for ${boneName}`);
      assert.deepEqual(sample.times, track.times, `${entry.local}: shared times for ${boneName}`);
      assert.deepEqual(sample.values, track.values, `${entry.local}: VRM 1.x values unchanged for ${boneName}`);
    }
    assert.equal(samples.length, mappedTracks.length, `${entry.local}: no extra samples beyond mapped bones`);
  }
});

test("approved candidates are manual previews; removed candidates are gone from the catalog", () => {
  const nameSet = new Set(GUIDE_NAMES);
  for (const name of nameSet) {
    const definition = AVATAR_ACTIONS[name];
    assert.ok(definition, `${name} registered`);
    assert.equal(definition.kind, "vrma");
    assert.ok(definition.durationMs > 0 && definition.durationMs <= 6500,
      `${name} duration capped by the shared maxDurationMs`);
    assert.ok(ACTIVE_AVATAR_ACTION_NAMES.includes(name), `${name} listed for admin preview`);
  }
  for (const local of REMOVED) {
    const name = local.replace(/\.vrma$/, "");
    assert.equal(AVATAR_ACTIONS[name], undefined, `${name} must leave the action catalog`);
  }

  const stateActions = Object.values(AVATAR_STATE_ACTIONS).flatMap((state) => state.actions.map((item) => item.action));
  for (const action of [...stateActions, ...GREETING_ACTIONS]) {
    assert.ok(!nameSet.has(action), `${action} must not be automatically scheduled`);
  }
  for (const preset of ["modern", "monk", "hanfu"]) {
    for (const intent of ["greet", "explain", "farewell", "remind", "think"]) {
      assert.ok(!nameSet.has(getAvatarIntentAction(intent, preset)),
        `intent ${intent}/${preset} must not resolve to a guide candidate`);
    }
  }
  for (const text of ["你好，欢迎来到展厅", "这件文物出土于商代", "再见，欢迎下次再来"]) {
    assert.ok(!nameSet.has(selectSpeakingAction(text)));
  }
  for (let i = 0; i < GREETING_ACTIONS.length * 2; i += 1) {
    assert.ok(!nameSet.has(selectGreetingAction()));
  }
});

test("long approved clips are time-compressed into the 6500 ms window, not truncated", () => {
  for (const local of APPROVED) {
    const name = local.replace(/\.vrma$/, "");
    const sourceMs = entries.find((entry) => entry.local === local).durationSeconds * 1000;
    const action = AVATAR_ACTIONS[name];
    assert.ok(sourceMs > action.durationMs,
      `${name} source ${sourceMs.toFixed(0)} ms exceeds the playback window`);
    assert.equal(action.durationMs, 6500, `${name} uses the full playback window`);
  }
});
