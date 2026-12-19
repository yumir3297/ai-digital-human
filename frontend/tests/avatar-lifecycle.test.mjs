import test from "node:test";
import assert from "node:assert/strict";
import { useAvatar } from "../src/composables/useAvatar.js";

test("streamed demo gestures use the preset, prioritize negation and reset per round", () => {
  const a = useAvatar({ deterministic: true, random: () => assert.fail("random gesture") });
  const first = a.beginRound();
  a.handleAvatarEvent({ action: "think", viseme_text: "不" }, "monk", first);
  assert.equal(a.actionKey.value, 0);
  a.handleAvatarEvent({ viseme_text: "要前往入口" }, "monk", first);
  assert.equal(a.currentAction.value, "ningling_remind_draft");
  assert.equal(a.actionRequest.value.reason, "negation_overrides_route");
  a.handleAvatarEvent({ viseme_text: "前方" });
  assert.equal(a.actionKey.value, 1);
  a.beginRound();
  assert.equal(a.handleAvatarEvent({ emotion: "happy" }, { roundId: first }), false);
  for (const viseme_text of ["路", "线"]) a.handleAvatarEvent({ viseme_text }, "hanfu");
  assert.equal(a.currentAction.value, "qinglan_exhibit_draft");
  assert.equal(a.actionKey.value, 2);
});

test("same-name requests remain distinct from observed playback", () => {
  const a = useAvatar();
  const old = a.triggerAction("think");
  const current = a.triggerAction("think");
  assert.equal(a.handleActionLifecycle("action-end", old), null);
  assert.equal(a.lastActionEvent.value, null);
  assert.equal(a.handleActionLifecycle("action-start", current).type, "start");
  assert.equal(a.actionRequest.value.status, "requested");
  assert.equal(a.triggerAction("speaking_point"), null);
});

test("resumed speech supersedes delayed idle; disposal blocks stale callbacks", () => {
  let fire;
  const a = useAvatar({ setTimeout: fn => (fire = fn), clearTimeout() {}, random: () => 0 });
  a.setState("speaking");
  a.onAudioEnded();
  a.handleAvatarEvent({ emotion: "speaking", viseme_text: "继续讲解" }, "modern");
  fire();
  assert.equal(a.currentState.value, "speaking");
  assert.equal(a.currentViseme.value, "继续讲解");
  assert.equal(a.currentAction.value, "jingxing_exhibit_draft");
  a.dispose();
  assert.equal(a.handleAvatarEvent({ emotion: "happy" }), false);
});
