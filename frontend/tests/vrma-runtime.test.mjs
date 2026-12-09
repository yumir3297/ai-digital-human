// Automated runtime tests for the vendored Overte VRMA motions.
//
// Loads the real tracked project VRM models and the four approved Apache-2.0
// Overte-derived .vrma clips in Node (no browser, no WebGL rendering) and
// exercises the exact `createVrmaSamples` code path that ThreeAvatar.vue runs
// in the browser, plus the integrity/pinning and manual-only scheduling
// guarantees around the vendored files.
//
// Run (from frontend/):
//   npm test            # node --test tests/
//   node --test tests/vrma-runtime.test.mjs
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
const indexPath = path.join(motionsDir, "overte-index.json");

const index = JSON.parse(fs.readFileSync(indexPath, "utf8"));
const entries = index.entries;
const OVERTE_NAMES = entries.map((entry) => entry.local.replace(/\.vrma$/, ""));

function sha256(bytes) {
  return crypto.createHash("sha256").update(bytes).digest("hex");
}

// ---------------------------------------------------------------------------
// Load the real project VRMs and the four pinned VRMAs once for all tests.
// ---------------------------------------------------------------------------
async function loadVrm(filePath) {
  const loader = new GLTFLoader();
  loader.setMeshoptDecoder(MeshoptDecoder);
  loader.register((parser) => new VRMLoaderPlugin(parser));
  const gltf = await loader.parseAsync(fs.readFileSync(filePath).buffer.slice(0));
  const vrm = gltf.userData.vrm;
  if (!vrm?.humanoid) throw new Error(`no VRM humanoid in ${filePath}`);
  return { file: path.basename(filePath), vrm, gltf, parts: { __vrm: vrm } };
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

let vrms;
let vrmas;
try {
  const modelFiles = fs.readdirSync(modelsDir).filter((name) => name.endsWith(".vrm"));
  vrms = new Map();
  for (const name of modelFiles) {
    vrms.set(name, await loadVrm(path.join(modelsDir, name)));
  }
  vrmas = new Map();
  for (const entry of entries) {
    vrmas.set(entry.local, await loadVrma(path.join(motionsDir, entry.local)));
  }
} catch (setupError) {
  // Fail every test with one clear message instead of an opaque module error.
  test("setup: VRM/VRMA fixtures loaded", () => {
    assert.fail(`fixture setup failed: ${setupError?.message || setupError}`);
  });
  vrms = new Map();
  vrmas = new Map();
}

if (vrms.size === 0) {
  test("setup: at least one tracked VRM model is available", () => {
    assert.fail("no .vrm files found in frontend/public/models");
  });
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

function maxDeviationForBone(vrma, boneName) {
  const track = vrma.humanoidTracks.rotation.get(boneName);
  return track ? maxDeviationFromFirst(track) : 0;
}

// ---------------------------------------------------------------------------
// 1. Vendored files match the pinned index (source/sha256/size) and license.
// ---------------------------------------------------------------------------
test("vendored files match the pinned index: sha256, size, no extras", () => {
  const onDisk = fs.readdirSync(motionsDir).filter((name) => name.startsWith("overte_") && name.endsWith(".vrma")).sort();
  assert.deepEqual(onDisk, entries.map((entry) => entry.local).sort(),
    "every vendored overte_*.vrma must be pinned in overte-index.json, and vice versa");
  for (const entry of entries) {
    const bytes = fs.readFileSync(path.join(motionsDir, entry.local));
    assert.equal(bytes.length, entry.bytes, `${entry.local}: byte size must match the pin`);
    assert.equal(sha256(bytes), entry.sha256, `${entry.local}: sha256 must match the pin`);
    assert.ok(entry.upstreamPath, `${entry.local}: upstream path pinned`);
    assert.ok(entry.sourceFbx, `${entry.local}: source FBX pinned`);
    assert.ok(entry.durationSeconds > 0, `${entry.local}: duration pinned`);
  }
  assert.equal(index.pins.sourceCommit, "5cf4afaac1ad8499d0890101a7c93762bf1dc8b0",
    "index must pin the Hanami redistributor commit");
  assert.equal(index.license.spdx, "Apache-2.0");
  const licenseText = fs.readFileSync(path.join(motionsDir, index.license.textFile), "utf8");
  assert.ok(licenseText.includes("TERMS AND CONDITIONS FOR USE, REPRODUCTION, AND DISTRIBUTION"),
    "LICENSE-Overte.txt must contain the full Apache-2.0 terms");
  assert.ok(licenseText.includes("END OF TERMS AND CONDITIONS"),
    "LICENSE-Overte.txt must contain the full Apache-2.0 terms (end marker)");
});

// ---------------------------------------------------------------------------
// 2. Every VRMA parses with the pinned shape and isolates face/gaze/hips.
// ---------------------------------------------------------------------------
for (const entry of entries) {
  test(`${entry.local}: parses with pinned duration/frames/bones and no facial or gaze tracks`, () => {
    const vrma = vrmas.get(entry.local);
    assert.ok(vrma, "fixture loaded");
    assert.ok(Math.abs(vrma.duration - entry.durationSeconds) < 0.051,
      `duration ${vrma.duration} vs pin ${entry.durationSeconds}`);
    const rotation = vrma.humanoidTracks.rotation;
    assert.equal(rotation.size, entry.animatedBones, "animated bone count must match the pin");
    const frameCounts = [...rotation.values()].map((track) => track.times.length);
    assert.equal(Math.max(...frameCounts), entry.frameCount, "max keyframe count must match the pin");
    assert.ok(Math.min(...frameCounts) >= 2, "every track must carry real keyframes");

    // Facial/gaze isolation: the runtime only replays humanoid rotations, so
    // expression tracks or a lookAt track in the file would be silently lost.
    assert.equal(vrma.expressionTracks.preset.size, 0, "no preset expression tracks");
    assert.equal(vrma.expressionTracks.custom.size, 0, "no custom expression tracks");
    assert.equal(vrma.lookAtTrack, null, "no lookAt track");

    // The runtime ignores humanoid translation. The <2 cm check below is only
    // a diagnostic on the vendored clips' residual hip motion (observed max:
    // 2.0 cm on overte_point); it does not establish that dropping the shift
    // is invisible.
    assert.equal(vrma.humanoidTracks.translation.size, 1, "only the hips translation slot");
    const hipsTrack = vrma.humanoidTracks.translation.get("hips");
    assert.ok(hipsTrack, "hips translation slot present");
    assert.ok(vrma.restHipsPosition, "restHipsPosition present");
    const hipsValues = hipsTrack.values;
    let maxShift = 0;
    for (let i = 0; i < hipsTrack.times.length; i += 1) {
      maxShift = Math.max(
        maxShift,
        Math.abs(hipsValues[i * 3] - vrma.restHipsPosition.x),
        Math.abs(hipsValues[i * 3 + 1] - vrma.restHipsPosition.y),
        Math.abs(hipsValues[i * 3 + 2] - vrma.restHipsPosition.z),
      );
    }
    assert.ok(maxShift < 0.02,
      `hips translation stays within 2 cm of restHipsPosition (max shift ${maxShift.toFixed(4)} m)`);
  });
}

// ---------------------------------------------------------------------------
// 3. createVrmaSamples works on every real VRM (all tracked models are VRM 1.0)
//    and returns exactly the humanoid rotation tracks, unmodified.
// ---------------------------------------------------------------------------
for (const [modelFile, { vrm, parts }] of vrms) {
  test(`createVrmaSamples: ${modelFile} (VRM ${vrm.meta.metaVersion}.x) maps every pinned clip`, () => {
    for (const entry of entries) {
      const vrma = vrmas.get(entry.local);
      const samples = createVrmaSamples(parts, vrma);
      assert.ok(samples.length > 0, `${entry.local}: samples produced`);

      let mappedTracks = 0;
      for (const [boneName, track] of vrma.humanoidTracks.rotation) {
        const bone = vrm.humanoid.getNormalizedBoneNode(boneName);
        if (!bone) continue; // bone missing on this rig: runtime skips it too
        mappedTracks += 1;
        const sample = samples.find((item) => item.bone === bone);
        assert.ok(sample, `${entry.local}: sample exists for ${boneName}`);
        assert.equal(sample.bone, bone, `${entry.local}: bone object identity for ${boneName}`);
        assert.deepEqual(sample.times, track.times, `${entry.local}: shared times for ${boneName}`);
        assert.equal(sample.values.length, track.times.length * 4, `${entry.local}: quaternion layout for ${boneName}`);
        // VRM 1.0: the runtime uses the raw quaternion track unchanged.
        assert.deepEqual(sample.values, track.values, `${entry.local}: VRM 1.x values unchanged for ${boneName}`);
      }
      assert.equal(samples.length, mappedTracks, `${entry.local}: no extra samples beyond mapped bones`);
    }
  });
}

// ---------------------------------------------------------------------------
// 4. The samples really move bones (not a static or empty conversion).
// ---------------------------------------------------------------------------
const guideModel = vrms.get("male-guide.vrm");
if (guideModel) {
  test("sampled motion animates the avatar bones on male-guide.vrm", () => {
    const { parts } = guideModel;
    const motionMax = (entryName) => {
      const vrma = vrmas.get(entryName);
      let max = 0;
      for (const sample of createVrmaSamples(parts, vrma)) {
        const track = { times: sample.times, values: sample.values };
        max = Math.max(max, maxDeviationFromFirst(track));
      }
      return max;
    };
    // Every clip moves at least one bone measurably (observed minimum: 6.9 deg).
    for (const entry of entries) {
      assert.ok(motionMax(entry.local) >= 0.03,
        `${entry.local}: some bone must deviate >= 1.7 deg from the first frame`);
    }
    // Nod must nod: the head dips measurably (observed: 15.9 deg).
    assert.ok(maxDeviationForBone(vrmas.get("overte_nod.vrma"), "head") >= 0.15,
      "overte_nod: head must deviate >= 8.6 deg");
    // Point must point: the right arm raises (observed: 89 deg).
    assert.ok(maxDeviationForBone(vrmas.get("overte_point.vrma"), "rightUpperArm") >= 0.5,
      "overte_point: right upper arm must deviate >= 28.6 deg");
    // Every clip keeps the head alive (observed minimum: 1.6 deg).
    for (const entry of entries) {
      assert.ok(maxDeviationForBone(vrmas.get(entry.local), "head") >= 0.01,
        `${entry.local}: head must deviate >= 0.6 deg`);
    }
  });
}

// ---------------------------------------------------------------------------
// 5. The VRM 0.x quaternion negation contract (documented in vrma-samples.js).
// ---------------------------------------------------------------------------
test("createVrmaSamples: VRM 0.x negates x/z, VRM 1.x keeps values, missing bones skipped", () => {
  const headBone = new THREE.Object3D();
  const track = {
    times: [0, 0.1],
    values: new Float32Array([0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8]),
  };
  const fakeVrma = { humanoidTracks: { rotation: new Map([["head", track], ["hips", track]]) } };
  const fakeParts = (metaVersion) => ({
    __vrm: {
      meta: { metaVersion },
      humanoid: { getNormalizedBoneNode: (name) => (name === "head" ? headBone : null) },
    },
  });

  const vrm0 = createVrmaSamples(fakeParts("0"), fakeVrma);
  assert.equal(vrm0.length, 1, "hips (unavailable bone) skipped");
  assert.deepEqual(
    vrm0[0].values,
    new Float32Array([-0.1, 0.2, -0.3, 0.4, -0.5, 0.6, -0.7, 0.8]),
    "VRM 0.x: x/z (even indices) negated, w/y untouched",
  );

  const vrm1 = createVrmaSamples(fakeParts("1"), fakeVrma);
  assert.equal(vrm1.length, 1);
  assert.deepEqual(vrm1[0].values, track.values, "VRM 1.x: values used unchanged");

  assert.deepEqual(createVrmaSamples({}, fakeVrma), [], "no __vrm: empty samples");
});

// ---------------------------------------------------------------------------
// 6. The four clips are registered for manual preview only: never selected by
//    the automatic state/greeting/speaking/intent scheduling surfaces.
// ---------------------------------------------------------------------------
test("overte clips are manual-preview only in the action registry", () => {
  const overteSet = new Set(OVERTE_NAMES);
  for (const entry of entries) {
    const name = entry.local.replace(/\.vrma$/, "");
    const definition = AVATAR_ACTIONS[name];
    assert.ok(definition, `${name} registered in AVATAR_ACTIONS`);
    assert.equal(definition.kind, "vrma", `${name} uses the VRMA loader`);
    assert.equal(definition.file, entry.local, `${name} points at the pinned file`);
    assert.ok(definition.durationMs > 0 && definition.durationMs <= 6500,
      `${name} duration capped by the shared maxDurationMs`);
    assert.ok(ACTIVE_AVATAR_ACTION_NAMES.includes(name), `${name} listed for admin preview`);
  }
  assert.equal(ACTIVE_AVATAR_ACTION_NAMES.filter((n) => overteSet.has(n)).length, entries.length,
    "exactly the four pinned clips are previewable");

  // No automatic scheduling surface may produce an overte clip.
  const stateActions = Object.values(AVATAR_STATE_ACTIONS).flatMap((s) => s.actions.map((a) => a.action));
  for (const action of [...stateActions, ...GREETING_ACTIONS]) {
    assert.ok(!overteSet.has(action), `${action} must not be an overte clip`);
  }
  for (const preset of ["modern", "monk", "hanfu"]) {
    for (const intent of ["greet", "explain", "farewell", "remind", "think"]) {
      assert.ok(!overteSet.has(getAvatarIntentAction(intent, preset)),
        `intent ${intent}/${preset} must not resolve to an overte clip`);
    }
  }
  for (const text of ["你好，欢迎来到展厅", "这件文物出土于商代", "再见，欢迎下次再来"]) {
    assert.ok(!overteSet.has(selectSpeakingAction(text)), "speaking gestures must stay non-overte");
  }
  for (let i = 0; i < GREETING_ACTIONS.length * 2; i += 1) {
    assert.ok(!overteSet.has(selectGreetingAction()), "greetings must stay non-overte");
  }
});
