// Focused Node tests for the manual-preview VRMA motions and the VRMA preset
// expression-track support.
//
// Part 1: open_clapping (the only checked manual open motion) is registered,
// listed for admin manual preview, backed by a real local asset, and unreachable
// from every automatic scheduling surface. open_jump stays unexposed: the
// runtime replays rotations only, so the clip's ~19 cm hips translation would be
// silently dropped. The standard greeting asset is kept as an expression-track
// fixture even though its unchecked action was removed from the catalog.
//
// Part 2: the runtime replays mood-only VRMA preset expression tracks by
// sampling them over action time (standard greeting carries a happy track);
// mouth, blink and gaze channels are filtered so live lip-sync, blinking and
// lookAt are never overridden. The lookAt track of the standard greeting is
// deliberately ignored, and hips translation (open_jump jumps ~19 cm) is
// dropped by the rotation-only replay — both are pinned as known limitations.
//
// Run (from frontend/):
//   node --test tests/vrma-expression-tracks.test.mjs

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
import test from "node:test";
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";

const [{ GLTFLoader }, { MeshoptDecoder }, { VRMAnimationLoaderPlugin }] = await Promise.all([
  import("three/addons/loaders/GLTFLoader.js"),
  import("three/examples/jsm/libs/meshopt_decoder.module.js"),
  import("@pixiv/three-vrm-animation"),
]);
const {
  createVrmaExpressionSamples,
  sampleExpressionWeights,
  VRMA_EXPRESSION_CHANNELS,
} = await import("../src/components/vrma-samples.js");
const {
  AVATAR_ACTIONS,
  ACTIVE_AVATAR_ACTION_NAMES,
  AVATAR_STATE_ACTIONS,
  GREETING_ACTIONS,
  getAvatarIntentAction,
  selectGreetingAction,
  selectSpeakingAction,
} = await import("../src/components/avatar-actions.js");

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const motionsDir = path.join(root, "public", "motions");

async function loadVrma(filePath) {
  const loader = new GLTFLoader();
  loader.setMeshoptDecoder(MeshoptDecoder);
  loader.register((parser) => new VRMAnimationLoaderPlugin(parser));
  const gltf = await loader.parseAsync(fs.readFileSync(filePath).buffer.slice(0));
  const vrma = gltf.userData.vrmAnimations?.[0];
  if (!vrma) throw new Error(`no VRM animation in ${filePath}`);
  return vrma;
}

// ---------------------------------------------------------------------------
// 1. Manual-preview registry: definitions, assets, active listing.
// ---------------------------------------------------------------------------
const MANUAL_PREVIEW_ACTIONS = [
  { name: "open_clapping", label: "开源鼓掌（MIT）" },
];

for (const { name, label } of MANUAL_PREVIEW_ACTIONS) {
  test(`${name}: registered as a previewable VRMA action backed by a local asset`, () => {
    const definition = AVATAR_ACTIONS[name];
    assert.ok(definition, `${name} must be registered in AVATAR_ACTIONS`);
    assert.equal(definition.kind, "vrma", `${name} must use the VRMA loader`);
    assert.equal(definition.label, label, `${name} label unchanged`);
    assert.ok(fs.existsSync(path.join(motionsDir, definition.file)),
      `${name}: asset ${definition.file} must exist locally`);
    assert.ok(ACTIVE_AVATAR_ACTION_NAMES.includes(name),
      `${name} must be listed for admin manual preview`);
    if (definition.durationMs) {
      assert.ok(definition.durationMs <= 6500, `${name} duration capped by maxDurationMs`);
    }
  });
}

test("unchecked manual actions are removed from the catalog", () => {
  assert.equal(AVATAR_ACTIONS.open_goodbye, undefined,
    "open_goodbye was not checked and must leave the action catalog");
  assert.equal(AVATAR_ACTIONS.vrma_standard_greet, undefined,
    "标准问候 was not checked and must leave the action catalog");
  assert.ok(!ACTIVE_AVATAR_ACTION_NAMES.includes("open_goodbye"));
  assert.ok(!ACTIVE_AVATAR_ACTION_NAMES.includes("vrma_standard_greet"));
});

test("open_jump stays unexposed: the runtime drops its hips translation", () => {
  assert.ok(!("open_jump" in AVATAR_ACTIONS),
    "open_jump must not be registered in AVATAR_ACTIONS");
  assert.ok(!ACTIVE_AVATAR_ACTION_NAMES.includes("open_jump"),
    "open_jump must not be listed for admin manual preview");
  assert.ok(fs.existsSync(path.join(motionsDir, "open_jump.vrma")),
    "the archived asset may remain on disk for reference");
});

test("character exhibit gestures exist only where definitions and assets already exist", () => {
  const exhibits = {
    hanfu: "qinglan_exhibit_draft",
    modern: "jingxing_exhibit_draft",
    monk: "ningling_exhibit_draft",
  };
  for (const [preset, name] of Object.entries(exhibits)) {
    const definition = AVATAR_ACTIONS[name];
    assert.ok(definition, `${preset}: ${name} definition exists`);
    assert.equal(definition.kind, "vrma");
    assert.ok(fs.existsSync(path.join(motionsDir, definition.file)),
      `${preset}: ${definition.file} asset exists`);
    assert.ok(ACTIVE_AVATAR_ACTION_NAMES.includes(name),
      `${preset}: ${name} listed for admin manual preview`);
  }
});

test("new manual-preview motions stay out of automatic state/intent scheduling", () => {
  const manualOnly = new Set(MANUAL_PREVIEW_ACTIONS.map((item) => item.name));

  // State scheduling (automatic body reactions while listening/thinking).
  const stateActions = Object.values(AVATAR_STATE_ACTIONS).flatMap((s) => s.actions.map((a) => a.action));
  for (const action of stateActions) {
    assert.ok(!manualOnly.has(action), `${action} must not be a manual-preview-only clip`);
  }

  // Greeting rotation.
  for (let i = 0; i < GREETING_ACTIONS.length * 2; i += 1) {
    assert.ok(!manualOnly.has(selectGreetingAction()), "greeting rotation must stay manual-preview-free");
  }

  // Intent mapping (dialogue layer -> character layer).
  for (const preset of ["modern", "monk", "hanfu"]) {
    for (const intent of ["greet", "explain", "farewell", "remind", "think"]) {
      assert.ok(!manualOnly.has(getAvatarIntentAction(intent, preset)),
        `intent ${intent}/${preset} must not resolve to a manual-preview-only clip`);
    }
  }

  // Speaking gesture selection.
  for (const text of ["你好，欢迎来到展厅", "这件文物出土于商代", "再见，欢迎下次再来", "抱歉，暂时没有检索到"]) {
    assert.ok(!manualOnly.has(selectSpeakingAction(text)), "speaking gestures must stay manual-preview-free");
  }
});

// ---------------------------------------------------------------------------
// 2. VRMA preset expression tracks: the standard greeting happy envelope.
// ---------------------------------------------------------------------------
test("标准问候.vrma carries exactly one preset expression track (happy, 0..1) plus a lookAt track", async () => {
  const vrma = await loadVrma(path.join(motionsDir, "标准问候.vrma"));
  assert.equal(vrma.expressionTracks.preset.size, 1, "exactly one preset expression track");
  assert.equal(vrma.expressionTracks.custom.size, 0, "no custom expression tracks");
  const happy = vrma.expressionTracks.preset.get("happy");
  assert.ok(happy, "the preset track is happy");
  assert.equal(happy.times.length, 7, "7 keyframes");
  assert.ok(happy.values.length === happy.times.length, "one weight per keyframe");
  assert.equal(Math.max(...happy.values), 1, "peak weight reaches 1.0");
  assert.equal(Math.min(...happy.values), 0, "envelope closes back to 0.0");
  assert.ok(vrma.lookAtTrack, "the clip carries a lookAt track (diagnostic)");
  assert.ok(vrma.humanoidTracks.rotation.get("rightUpperArm"),
    "the clip animates the right upper arm");
});

test("createVrmaExpressionSamples keeps mood channels only, never mouth/blink/gaze/custom", () => {
  const track = (times, values) => ({ times: new Float32Array(times), values: new Float32Array(values) });
  const fakeVrma = {
    expressionTracks: {
      preset: new Map([
        ["happy", track([0, 1], [0, 1])],
        ["angry", track([0, 1], [0, 0.5])],
        ["aa", track([0, 1], [0, 1])],
        ["blink", track([0, 1], [0, 1])],
        ["blinkLeft", track([0, 1], [0, 1])],
        ["lookUp", track([0, 1], [0, 1])],
      ]),
      custom: new Map([["cheekPuff", track([0, 1], [0, 1])]]),
    },
    lookAtTrack: track([0, 1], [0, 0, 0, 0, 0, 0, 0, 0]),
  };

  const samples = createVrmaExpressionSamples(fakeVrma);
  assert.deepEqual(samples.map((s) => s.name).sort(), ["angry", "happy"],
    "only preset mood channels survive; mouth, blink, gaze and custom are dropped");
  for (const sample of samples) {
    assert.ok(VRMA_EXPRESSION_CHANNELS.includes(sample.name),
      `${sample.name} is an allowed mood channel`);
  }

  assert.deepEqual(createVrmaExpressionSamples(null), [], "no vrma: no samples");
  assert.deepEqual(
    createVrmaExpressionSamples({ expressionTracks: { preset: new Map() } }),
    [],
    "no preset tracks: no samples",
  );
  assert.deepEqual(
    createVrmaExpressionSamples({
      expressionTracks: { preset: new Map([["happy", { times: [], values: [] }]]) },
    }),
    [],
    "empty preset track: skipped instead of producing NaN weights",
  );
});

test("sampleExpressionWeights interpolates linearly and clamps outside the range", () => {
  const samples = createVrmaExpressionSamples({
    expressionTracks: {
      preset: new Map([
        ["happy", {
          times: new Float32Array([0, 1, 1.5, 2, 3]),
          values: new Float32Array([0, 0, 1, 0, 0]),
        }],
      ]),
    },
  });
  assert.equal(samples.length, 1);

  assert.equal(sampleExpressionWeights(samples, -1).happy, 0, "clamped before first frame");
  assert.equal(sampleExpressionWeights(samples, 0).happy, 0, "exact first frame");
  assert.equal(sampleExpressionWeights(samples, 1).happy, 0, "exact frame");
  assert.equal(sampleExpressionWeights(samples, 1.5).happy, 1, "peak frame");
  assert.equal(sampleExpressionWeights(samples, 1.25).happy, 0.5, "midpoint linear interpolation");
  assert.equal(sampleExpressionWeights(samples, 1.75).happy, 0.5, "release midpoint");
  assert.equal(sampleExpressionWeights(samples, 3).happy, 0, "last frame returns to rest");
  assert.equal(sampleExpressionWeights(samples, 99).happy, 0, "clamped after last frame");

  assert.deepEqual(sampleExpressionWeights([], 0), {}, "no samples: empty weights");
});

// ---------------------------------------------------------------------------
// 3. Known limitations pinned as diagnostics (not faked support).
// ---------------------------------------------------------------------------
test("standard greeting lookAt is ignored: expression samples never include gaze", async () => {
  const vrma = await loadVrma(path.join(motionsDir, "标准问候.vrma"));
  assert.ok(vrma.lookAtTrack, "clip has a lookAt track");
  const samples = createVrmaExpressionSamples(vrma);
  assert.equal(samples.length, 1, "only the happy preset track is replayed");
  assert.equal(samples[0].name, "happy");
  // The gaze channel lives on vrma.lookAtTrack, which the runtime never
  // samples: the avatar keeps its own live lookAt target during playback.
});

test("open_jump hips translation is dropped by the rotation-only replay (diagnostic)", async () => {
  const vrma = await loadVrma(path.join(motionsDir, "open_jump.vrma"));
  const hips = vrma.humanoidTracks.translation.get("hips");
  assert.ok(hips, "clip carries a hips translation track");
  let maxShift = 0;
  for (let i = 0; i < hips.times.length; i += 1) {
    maxShift = Math.max(
      maxShift,
      Math.abs(hips.values[i * 3 + 1] - (vrma.restHipsPosition?.y || 0)),
    );
  }
  // The jump's vertical lift is substantial, so this is a real limitation of
  // the rotation-only sample replay, not an invisible residual.
  assert.ok(maxShift > 0.05, `expected a visible vertical shift (got ${maxShift.toFixed(3)} m)`);
  assert.equal(vrma.humanoidTracks.rotation.size > 0, true, "arm/leg motion still replays");
});
