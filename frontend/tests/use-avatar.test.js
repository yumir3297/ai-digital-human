import test from "node:test";
import assert from "node:assert/strict";

import { useAvatar } from "../src/composables/useAvatar.js";

function createTimerHarness() {
  let nextId = 1;
  const created = [];
  return {
    created,
    setTimeout(fn, ms) {
      const handle = {
        id: nextId++,
        ms,
        cleared: false,
        fired: false,
        fn: (...args) => {
          handle.fired = true;
          return fn(...args);
        },
      };
      created.push(handle);
      return handle;
    },
    clearTimeout(handle) {
      if (handle) handle.cleared = true;
    },
    active() {
      return created.filter((handle) => !handle.cleared && !handle.fired);
    },
  };
}

test("ordinary mode keeps legacy currentAction/actionKey and speaking interval behavior", () => {
  let time = 10000;
  let randomValue = 0.1;
  let randomCalls = 0;
  const avatar = useAvatar({
    now: () => time,
    random: () => {
      randomCalls += 1;
      return randomValue;
    },
  });

  assert.equal(avatar.isDeterministic.value, false);
  assert.equal(avatar.currentState.value, "idle");
  assert.equal(avatar.currentAction.value, "");
  assert.equal(avatar.actionKey.value, 0);

  // Invalid or blank actions remain ignored.
  assert.equal(avatar.triggerAction(""), null);
  assert.equal(avatar.triggerAction("   "), null);
  assert.equal(avatar.triggerAction(null), null);
  assert.equal(avatar.actionKey.value, 0);

  avatar.triggerAction("agree");
  assert.equal(avatar.currentAction.value, "agree");
  assert.equal(avatar.actionKey.value, 1);
  avatar.triggerAction("agree");
  assert.equal(avatar.currentAction.value, "agree");
  assert.equal(avatar.actionKey.value, 2);

  // 普通讲解仍走随机阈值与 9 秒节流。
  avatar.handleAvatarEvent({ viseme_text: "您好，欢迎参观" });
  assert.equal(randomCalls, 1);
  assert.equal(avatar.currentAction.value, "speaking_nod");
  assert.equal(avatar.actionKey.value, 3);
  assert.equal(avatar.currentState.value, "speaking");

  time += 1000;
  randomValue = 0.01;
  avatar.handleAvatarEvent({ viseme_text: "请不要前往出口" });
  assert.equal(randomCalls, 1, "within the interval no new random action is evaluated");
  assert.equal(avatar.currentAction.value, "speaking_nod");
  assert.equal(avatar.actionKey.value, 3);

  time += 9000;
  avatar.handleAvatarEvent({ viseme_text: "请不要前往出口" });
  assert.equal(randomCalls, 2);
  assert.equal(avatar.currentAction.value, "speaking_disagree");
  assert.equal(avatar.actionKey.value, 4);

  time += 9000;
  randomValue = 0.8;
  avatar.handleAvatarEvent({ viseme_text: "继续普通讲解" });
  assert.equal(avatar.currentAction.value, "speaking_disagree");
  assert.equal(avatar.actionKey.value, 4);
});

test("ordinary behavior is unchanged unless deterministic mode is explicitly enabled", () => {
  let randomCalls = 0;
  const avatar = useAvatar({
    deterministic: "true",
    now: () => 50000,
    random: () => {
      randomCalls += 1;
      return 0.1;
    },
  });
  assert.equal(avatar.isDeterministic.value, false);

  avatar.handleAvatarEvent({ viseme_text: "今天天气不错" });
  assert.equal(randomCalls, 1);
  assert.equal(avatar.currentAction.value, "speaking_nod");

  avatar.setDeterministicMode(true);
  assert.equal(avatar.isDeterministic.value, true);
  avatar.beginRound();
  avatar.handleAvatarEvent({ viseme_text: "不要往左走" });
  assert.equal(avatar.currentAction.value, "speaking_disagree");
  assert.equal(avatar.actionRequest.value.source, "negation");
  assert.equal(randomCalls, 1);
});

test("triggerAction stores request metadata without claiming playback", () => {
  const avatar = useAvatar();

  const request = avatar.triggerAction("welcome_invite", {
    source: "tourist_greeting",
    reason: "welcome_scene",
    matchedTerms: ["欢迎"],
  });
  assert.equal(request.requestId, 1);
  assert.equal(request.action, "welcome_invite");
  assert.equal(request.source, "tourist_greeting");
  assert.equal(request.reason, "welcome_scene");
  assert.deepEqual(request.matchedTerms, ["欢迎"]);
  assert.equal(request.roundId, 0);
  assert.equal(request.status, "requested");
  assert.equal(avatar.actionKey.value, 1);
  assert.equal(avatar.currentAction.value, "welcome_invite");
  assert.equal(avatar.lastActionEvent.value, null, "request is not a playback event");

  const started = avatar.handleActionLifecycle("action-start", { action: "welcome_invite" });
  assert.deepEqual(started, {
    type: "start",
    action: "welcome_invite",
    reason: "",
    roundId: 0,
  });
  assert.deepEqual(avatar.lastActionEvent.value, started);

  const ended = avatar.handleActionLifecycle("end", {
    action: "welcome_invite",
    reason: "completed",
  });
  assert.equal(ended.type, "end");
  assert.equal(ended.reason, "completed");

  const failed = avatar.handleActionLifecycle("action-error", {
    action: "welcome_invite",
    error: new Error("clip missing"),
  });
  assert.equal(failed.type, "error");
  assert.equal(failed.error, "clip missing");

  // Lifecycle events do not rewrite the request channel and requests stay tagged requested.
  assert.equal(avatar.currentAction.value, "welcome_invite");
  assert.equal(avatar.actionRequest.value.status, "requested");
  assert.equal(avatar.actionKey.value, 1);
});

test("deterministic mode requests at most one route action per round and resets per round", () => {
  let randomCalls = 0;
  const avatar = useAvatar({
    deterministic: true,
    now: () => 100000,
    random: () => {
      randomCalls += 1;
      return 0.1;
    },
  });
  assert.equal(avatar.isDeterministic.value, true);

  const firstRound = avatar.beginRound();
  assert.equal(firstRound, 1);
  assert.equal(avatar.roundId.value, 1);

  avatar.handleAvatarEvent({ viseme_text: "请沿着路线前往入口", emotion: "speaking" });
  assert.equal(avatar.currentAction.value, "speaking_point");
  assert.equal(avatar.actionKey.value, 1);
  assert.equal(avatar.currentState.value, "speaking");
  assert.equal(avatar.actionRequest.value.action, "speaking_point");
  assert.equal(avatar.actionRequest.value.source, "route");
  assert.equal(avatar.actionRequest.value.reason, "route_direction");
  assert.deepEqual(avatar.actionRequest.value.matchedTerms, ["沿着", "路线", "前往", "入口"]);
  assert.equal(avatar.actionRequest.value.roundId, firstRound);
  assert.equal(avatar.actionRequest.value.status, "requested");
  assert.equal(randomCalls, 0);

  // 同一轮后续句子不再请求新的讲解手势。
  avatar.handleAvatarEvent({ viseme_text: "不要前往出口" }, { roundId: firstRound });
  assert.equal(avatar.currentAction.value, "speaking_point");
  assert.equal(avatar.actionKey.value, 1);

  const secondRound = avatar.beginRound();
  assert.equal(secondRound, 2);
  assert.equal(avatar.currentAction.value, "");
  assert.equal(avatar.currentViseme.value, "");
  assert.equal(avatar.actionRequest.value, null);
  assert.equal(avatar.actionKey.value, 1, "actionKey stays monotonic across rounds");

  // 未命中路线的句子不消耗本轮的一次机会。
  avatar.handleAvatarEvent({ viseme_text: "了解一下景区风景" }, { roundId: secondRound });
  assert.equal(avatar.currentAction.value, "");
  assert.equal(avatar.actionKey.value, 1);

  avatar.handleAvatarEvent({ viseme_text: "不要前往出口" }, { roundId: secondRound });
  assert.equal(avatar.currentAction.value, "speaking_disagree");
  assert.equal(avatar.actionKey.value, 2);
  assert.equal(avatar.actionRequest.value.source, "negation");
  assert.equal(avatar.actionRequest.value.reason, "negation_overrides_route");
  assert.deepEqual(avatar.actionRequest.value.matchedTerms, ["不要"]);
  assert.equal(avatar.actionRequest.value.roundId, secondRound);

  avatar.handleAvatarEvent({ viseme_text: "请前往入口" }, { roundId: secondRound });
  assert.equal(avatar.currentAction.value, "speaking_disagree");
  assert.equal(avatar.actionKey.value, 2);
});

test("stale round events are ignored while state actions stay owned by ThreeAvatar", () => {
  const avatar = useAvatar({
    deterministic: true,
    now: () => 100000,
    setTimeout: () => 1,
    clearTimeout: () => {},
  });

  // 自动状态动作不写入动作请求通道，留给 ThreeAvatar 自行调度。
  avatar.setState("listening");
  assert.equal(avatar.currentState.value, "listening");
  assert.equal(avatar.currentAction.value, "");
  assert.equal(avatar.actionKey.value, 0);
  assert.equal(avatar.actionRequest.value, null);

  const round = avatar.beginRound();
  avatar.handleAvatarEvent({ viseme_text: "请前往入口" }, { roundId: round });
  assert.equal(avatar.actionKey.value, 1);

  const staleResult = avatar.handleAvatarEvent(
    { action: "agree", viseme_text: "不要前往入口", emotion: "happy" },
    { roundId: round - 1 },
  );
  assert.equal(staleResult, false);
  assert.equal(avatar.currentAction.value, "speaking_point");
  assert.equal(avatar.actionKey.value, 1);
  assert.equal(avatar.currentState.value, "speaking");

  avatar.beginRound();
  assert.equal(avatar.handleActionLifecycle("start", { action: "agree", roundId: 1 }), null);
  assert.equal(avatar.lastActionEvent.value, null);
});

test("deterministic mode ignores payload.action and only allows rule-matched route or negation actions", () => {
  const avatar = useAvatar({ deterministic: true, now: () => 100000 });
  avatar.beginRound();

  assert.equal(avatar.handleAvatarEvent({ action: "two_hand_wave" }), true);
  assert.equal(avatar.currentAction.value, "");
  assert.equal(avatar.actionKey.value, 0);
  assert.equal(avatar.actionRequest.value, null);

  // Even a rule action name in payload.action cannot be trusted without text rules.
  avatar.handleAvatarEvent({ action: "speaking_point" });
  assert.equal(avatar.actionKey.value, 0);
  avatar.handleAvatarEvent({ action: "speaking_disagree" });
  assert.equal(avatar.actionKey.value, 0);

  // Arbitrary payload.action cannot override the text-matched route action.
  avatar.handleAvatarEvent({ action: "two_hand_wave", viseme_text: "请沿着路线前往入口" });
  assert.equal(avatar.currentAction.value, "speaking_point");
  assert.equal(avatar.actionKey.value, 1);
  assert.equal(avatar.actionRequest.value.source, "route");
  assert.equal(avatar.actionRequest.value.reason, "route_direction");

  avatar.beginRound();
  avatar.handleAvatarEvent({ action: "speaking_point", viseme_text: "不要前往出口" });
  assert.equal(avatar.currentAction.value, "speaking_disagree");
  assert.equal(avatar.actionKey.value, 2);
  assert.equal(avatar.actionRequest.value.source, "negation");
  assert.equal(avatar.actionRequest.value.reason, "negation_overrides_route");
});

test("deterministic mode accumulates bounded streaming text across fragments once per round", () => {
  const avatar = useAvatar({ deterministic: true, now: () => 100000 });
  avatar.beginRound();

  avatar.handleAvatarEvent({ viseme_text: "请走" });
  assert.equal(avatar.actionKey.value, 0);
  avatar.handleAvatarEvent({ viseme_text: "路" });
  assert.equal(avatar.actionKey.value, 0);
  avatar.handleAvatarEvent({ viseme_text: "线" });
  assert.equal(avatar.currentAction.value, "speaking_point");
  assert.equal(avatar.actionKey.value, 1);
  assert.deepEqual(avatar.actionRequest.value.matchedTerms, ["路线"]);
  assert.equal(avatar.actionRequest.value.source, "route");

  // Once per round stays enforced after a cross-fragment match.
  avatar.handleAvatarEvent({ viseme_text: "前往入口" });
  assert.equal(avatar.currentAction.value, "speaking_point");
  assert.equal(avatar.actionKey.value, 1);
  assert.deepEqual(avatar.actionRequest.value.matchedTerms, ["路线"]);
  avatar.handleAvatarEvent({ viseme_text: "不要前往" });
  assert.equal(avatar.currentAction.value, "speaking_point");
  assert.equal(avatar.actionKey.value, 1);

  // Negation split across fragments also works after a round reset.
  avatar.beginRound();
  avatar.handleAvatarEvent({ viseme_text: "不" });
  assert.equal(avatar.actionKey.value, 1);
  avatar.handleAvatarEvent({ viseme_text: "要往左走，前方有入口" });
  assert.equal(avatar.currentAction.value, "speaking_disagree");
  assert.equal(avatar.actionKey.value, 2);
  assert.equal(avatar.actionRequest.value.source, "negation");
  assert.equal(avatar.actionRequest.value.reason, "negation_overrides_route");
  assert.deepEqual(avatar.actionRequest.value.matchedTerms, ["不要"]);

  // Round reset clears the bounded text window so old fragments do not combine.
  avatar.beginRound();
  avatar.handleAvatarEvent({ viseme_text: "请走" });
  avatar.handleAvatarEvent({ viseme_text: "路" });
  assert.equal(avatar.actionKey.value, 2);
  avatar.beginRound();
  avatar.handleAvatarEvent({ viseme_text: "线" });
  assert.equal(avatar.actionKey.value, 2);
  assert.equal(avatar.currentAction.value, "");

  // Long single fragments are evaluated before trimming; retained window stays bounded.
  const longPrefix = "啊".repeat(300);
  avatar.beginRound();
  avatar.handleAvatarEvent({ viseme_text: `${longPrefix}不要前往入口` });
  assert.equal(avatar.currentAction.value, "speaking_disagree");
  assert.equal(avatar.actionKey.value, 3);
  assert.equal(avatar.actionRequest.value.source, "negation");

  avatar.beginRound();
  const longChunks = Array.from({ length: 60 }, () => "景".repeat(20));
  for (const chunk of longChunks) avatar.handleAvatarEvent({ viseme_text: chunk });
  assert.equal(avatar.actionKey.value, 3);
  avatar.handleAvatarEvent({ viseme_text: "请往" });
  assert.equal(avatar.actionKey.value, 3);
  avatar.handleAvatarEvent({ viseme_text: "前方入口" });
  assert.equal(avatar.actionKey.value, 4);
  assert.equal(avatar.currentAction.value, "speaking_point");
});

test("ordinary mode beginRound resets per-round speaking cooldown", () => {
  let time = 10000;
  const avatar = useAvatar({
    now: () => time,
    random: () => 0.1,
    setTimeout: () => 1,
    clearTimeout: () => {},
  });

  avatar.handleAvatarEvent({ viseme_text: "您好，欢迎参观" });
  assert.equal(avatar.currentAction.value, "speaking_nod");
  assert.equal(avatar.actionKey.value, 1);

  time += 1000;
  avatar.beginRound();
  avatar.handleAvatarEvent({ viseme_text: "您好，欢迎参观" });
  assert.equal(avatar.currentAction.value, "speaking_nod");
  assert.equal(avatar.actionKey.value, 2);
  assert.equal(avatar.actionRequest.value.roundId, 1);
});

test("lifecycle request correlation is explicit and absent requestId is not claimed stale-safe", () => {
  const avatar = useAvatar();
  const request = avatar.triggerAction("welcome_invite");

  // ThreeAvatar's current payload has no requestId; the event is recorded as observed.
  const observed = avatar.handleActionLifecycle("action-start", { action: "welcome_invite" });
  assert.ok(observed);
  assert.equal(observed.type, "start");
  assert.equal(observed.requestId, undefined);

  // If a caller supplies requestId, mismatches are ignored explicitly.
  assert.equal(
    avatar.handleActionLifecycle("action-end", { action: "welcome_invite", requestId: request.requestId + 1 }),
    null,
  );
  const matched = avatar.handleActionLifecycle("action-end", {
    action: "welcome_invite",
    reason: "completed",
    requestId: request.requestId,
  });
  assert.equal(matched.type, "end");
  assert.equal(matched.requestId, request.requestId);
  assert.equal(avatar.lastActionEvent.value.requestId, request.requestId);
});

test("timers are cleared on round reset/state change/dispose and stale callbacks do nothing", () => {
  const timers = createTimerHarness();
  const avatar = useAvatar({
    now: () => 100000,
    setTimeout: timers.setTimeout,
    clearTimeout: timers.clearTimeout,
  });

  avatar.setState("speaking");
  avatar.onAudioEnded();
  assert.equal(timers.created.length, 1);
  const firstTimer = timers.created[0];
  assert.equal(firstTimer.ms, 500);

  const round = avatar.beginRound();
  assert.equal(firstTimer.cleared, true);
  // 即使旧回调被延迟执行，也不能把新一轮仍在说话的状态改成 idle。
  firstTimer.fn();
  assert.equal(avatar.currentState.value, "speaking");

  avatar.onAudioEnded(round);
  assert.equal(timers.active().length, 1);
  const secondTimer = timers.active()[0];
  secondTimer.fn();
  assert.equal(avatar.currentState.value, "idle");

  avatar.setState("speaking");
  avatar.onAudioEnded();
  const thirdTimer = timers.active()[0];
  assert.ok(thirdTimer);
  avatar.setState("happy");
  assert.equal(thirdTimer.cleared, true);

  avatar.setState("speaking");
  avatar.onAudioEnded();
  const activeBeforeStale = timers.active().length;
  avatar.onAudioEnded(round - 1);
  assert.equal(timers.active().length, activeBeforeStale);
  const fourthTimer = timers.active().at(-1);
  assert.ok(fourthTimer);

  avatar.dispose();
  assert.equal(fourthTimer.cleared, true);
  const keyBefore = avatar.actionKey.value;
  assert.equal(avatar.triggerAction("agree"), null);
  assert.equal(avatar.actionKey.value, keyBefore);
  assert.equal(avatar.handleAvatarEvent({ viseme_text: "请前往入口" }), false);
});
