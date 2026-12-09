// Guards the two visually corrected guide actions:
//
// - `greet_wave_soft` is no longer the old Euler keyframe wave whose arm stayed
//   horizontal at the side. It now replays `ningling_wave_draft.vrma` at 0.82
//   amplitude, keeping the authored elbow bend, palm orientation and fingers.
// - `explain_present` is the manual "讲解手势" preview. It reuses Ningling's
//   low hand-position `ningling_exhibit_draft.vrma`, slowed to 3.6 s so the
//   hand stays inside the preview frame instead of pointing off-canvas.
//
// These are catalog invariants only. Per-model sleeve remapping lives in
// ThreeAvatar.vue and is verified by browser visual review, not by this test.
import test from "node:test";
import assert from "node:assert/strict";

const {
  AVATAR_ACTIONS,
  ACTIVE_AVATAR_ACTION_NAMES,
  AVATAR_STATE_ACTIONS,
  GREETING_ACTIONS,
  getAvatarIntentAction,
} = await import("../src/components/avatar-actions.js");

test("greet_wave_soft uses the natural VRMA wave, not the old keyframes", () => {
  const action = AVATAR_ACTIONS.greet_wave_soft;
  assert.ok(action, "greet_wave_soft registered");
  assert.equal(action.kind, "vrma");
  assert.equal(action.file, "ningling_wave_draft.vrma");
  assert.equal(action.poseScale, 0.82);
  assert.equal(action.keyframes, undefined,
    "old side-reaching Euler keyframes must not come back");
  assert.ok(GREETING_ACTIONS.includes("greet_wave_soft"));
});

test("explain_present is a slow low-hand exhibit preview, manual only", () => {
  const action = AVATAR_ACTIONS.explain_present;
  assert.ok(action, "explain_present registered");
  assert.equal(action.kind, "vrma");
  assert.equal(action.file, "ningling_exhibit_draft.vrma");
  assert.equal(action.durationMs, 3600);
  assert.ok(ACTIVE_AVATAR_ACTION_NAMES.includes("explain_present"),
    "admin preview must expose the corrected action");

  const stateActions = Object.values(AVATAR_STATE_ACTIONS)
    .flatMap((state) => state.actions.map((item) => item.action));
  assert.ok(!stateActions.includes("explain_present"),
    "explain_present must not enter automatic state scheduling");
  for (const preset of ["modern", "monk", "hanfu"]) {
    assert.notEqual(getAvatarIntentAction("explain", preset), "explain_present",
      `intent explain/${preset} must keep its model-specific gesture`);
  }
});

test("the nine pinned guide candidates remain registered for comparison", () => {
  for (const name of [
    "guide_listen", "guide_shrug", "guide_applaud", "guide_raisehand",
    "guide_talk", "guide_talk2", "guide_deny", "guide_clap2",
    "guide_raisehand2",
  ]) {
    assert.ok(AVATAR_ACTIONS[name], `${name} must remain registered`);
    assert.equal(AVATAR_ACTIONS[name].kind, "vrma", `${name} uses the VRMA loader`);
  }
});
