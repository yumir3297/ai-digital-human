import test from "node:test";
import assert from "node:assert/strict";

import {
  AVATAR_SPEAKING_RULES,
  matchRouteAction,
  resolveSpeakingActionDetailed,
  selectSpeakingAction,
} from "../src/components/avatar-actions.js";

test("selectSpeakingAction keeps legacy string return semantics and thresholds", () => {
  assert.equal(selectSpeakingAction(""), "");
  assert.equal(selectSpeakingAction("   "), "");
  assert.equal(selectSpeakingAction(null), "");
  assert.equal(selectSpeakingAction(123), "");

  // 否定与方向规则不依赖随机数，且否定优先。
  assert.equal(selectSpeakingAction("抱歉，这里不能前往", 0), "speaking_disagree");
  assert.equal(selectSpeakingAction("抱歉，这里不能前往", 0.99), "speaking_disagree");
  assert.equal(selectSpeakingAction("不要向左走", 0.99), "speaking_disagree");
  assert.equal(selectSpeakingAction("请沿路线前往入口", 0.99), "speaking_point");

  // 景点动作阈值保持 0.28。
  assert.equal(selectSpeakingAction("这里有大佛景点", 0.279), "speaking_observe");
  assert.equal(selectSpeakingAction("这里有大佛景点", 0.28), "");
  assert.equal(selectSpeakingAction("这里有大佛景点", 0.19), "speaking_observe");

  // 普通讲解动作阈值保持 0.2，未命中返回空字符串。
  assert.equal(selectSpeakingAction("您好，欢迎参观", 0.199), "speaking_nod");
  assert.equal(selectSpeakingAction("您好，欢迎参观", 0.2), "");
  assert.equal(selectSpeakingAction("您好，欢迎参观", 0.99), "");
});

test("resolveSpeakingActionDetailed explains rule source, reason and matched terms", () => {
  const negative = resolveSpeakingActionDetailed("请不要前往出口", 0);
  assert.deepEqual(negative, {
    action: "speaking_disagree",
    reason: "negative_semantics",
    matchedTerms: ["不要"],
    source: "negation",
  });

  const route = resolveSpeakingActionDetailed("从入口前往灵山大佛", 0.99);
  assert.deepEqual(route, {
    action: "speaking_point",
    reason: "route_direction",
    matchedTerms: ["入口", "前往"],
    source: "route",
  });

  const scenic = resolveSpeakingActionDetailed("这里有大佛景点", 0.2);
  assert.deepEqual(scenic, {
    action: "speaking_observe",
    reason: "scenic_observation",
    matchedTerms: ["大佛", "景点"],
    source: "scenic",
  });

  const nod = resolveSpeakingActionDetailed("您好，欢迎参观", 0.1);
  assert.deepEqual(nod, {
    action: "speaking_nod",
    reason: "speaking_nod_roll",
    matchedTerms: [],
    source: "default",
  });

  const none = resolveSpeakingActionDetailed("您好，欢迎参观", 0.8);
  assert.deepEqual(none, {
    action: "",
    reason: "no_action_roll",
    matchedTerms: [],
    source: "default",
  });

  assert.equal(AVATAR_SPEAKING_RULES.negation.priority > AVATAR_SPEAKING_RULES.route.priority, true);
});

test("matchRouteAction is deterministic and returns action/reason/matchedTerms/source", () => {
  const first = matchRouteAction("请从出口沿着路线前往接驳点");
  const second = matchRouteAction("请从出口沿着路线前往接驳点");
  assert.deepEqual(first, second);
  assert.deepEqual(first, {
    action: "speaking_point",
    reason: "route_direction",
    matchedTerms: ["出口", "沿着", "路线", "前往", "接驳"],
    source: "route",
  });

  const noMatch = matchRouteAction("介绍一下灵山大佛");
  assert.deepEqual(noMatch, {
    action: "",
    reason: "no_match",
    matchedTerms: [],
    source: "none",
  });

  const empty = matchRouteAction("   ");
  assert.equal(empty.action, "");
  assert.equal(empty.reason, "empty_text");
  assert.deepEqual(empty.matchedTerms, []);
  assert.equal(empty.source, "none");
});

test("matchRouteAction gives negation priority over route pointing", () => {
  const overridden = matchRouteAction("不要向左走，也不能前往前方入口");
  assert.equal(overridden.action, "speaking_disagree");
  assert.equal(overridden.source, "negation");
  assert.equal(overridden.reason, "negation_overrides_route");
  assert.deepEqual(overridden.matchedTerms, ["不要", "不能"]);
  assert.notEqual(overridden.action, "speaking_point");

  const negationOnly = matchRouteAction("抱歉，没有检索到相关信息");
  assert.deepEqual(negationOnly, {
    action: "speaking_disagree",
    reason: "negative_semantics",
    matchedTerms: ["抱歉", "没有检索到"],
    source: "negation",
  });
});
