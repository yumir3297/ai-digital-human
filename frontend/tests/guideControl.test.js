import assert from "node:assert/strict";
import { test } from "node:test";
import { readFile } from "node:fs/promises";

import {
  buildAdaptiveNarrationRequest,
  buildGuideNarrationControl,
} from "../src/guide/context.js";

const decision = { action: "short_narration" };
const spot = { title: "五明桥", spot_code: "wumingqiao" };

test("主动讲解 query 只表达主讲景点，不混入天气、剩余时间和下一站", () => {
  const request = buildAdaptiveNarrationRequest({
    decision,
    spot,
    interests: ["history"],
    remainingMinutes: 20,
    weatherAdaptation: { kind: "precipitation", condition: "小雨", simulated: false },
    tour: {
      progress: { status: "active", current_stop_id: "wumingqiao" },
      snapshot: { schema_version: 2, stops: [] },
    },
    catalog: [{ title: "灵山大佛", spot_code: "lingshan" }],
  });

  assert.equal(request.attraction, "五明桥");
  assert.equal(request.query, "请依据已发布的景点资料介绍五明桥。");
  assert.ok(!request.query.includes("小雨"));
  assert.ok(!request.query.includes("45 分钟"));
  assert.ok(!request.query.includes("灵山大佛"));
  assert.deepEqual(request.guide_control, {
    schema_version: "1",
    style: "short_narration",
    interests: ["history"],
    time_budget: "short",
    weather_adaptation: "precipitation",
    simulated: false,
  });
});

test("控制字段只接受有界白名单值", () => {
  const control = buildGuideNarrationControl({
    decision: { action: "full_narration" },
    interests: ["history", "unknown", "nature", "architecture", "food"],
    remainingMinutes: 120,
    simulated: true,
    weatherAdaptation: { kind: "wind" },
  });

  assert.deepEqual(control.interests, ["history", "nature", "architecture"]);
  assert.equal(control.time_budget, "extended");
  assert.equal(control.weather_adaptation, null);
  assert.equal(control.simulated, true);
});

test("缺少有效决策时不构造请求或控制字段", () => {
  assert.equal(buildGuideNarrationControl({ decision: { action: "defer_narration" } }), null);
  assert.equal(buildAdaptiveNarrationRequest({ decision: { action: "defer_narration" }, spot }), null);
  assert.equal(buildAdaptiveNarrationRequest({ decision, spot: {} }), null);
});

test("旧参数形状仍可用，多余行程/目录参数不会进入请求", () => {
  const request = buildAdaptiveNarrationRequest({
    decision,
    spot,
    interests: [],
    remainingMinutes: undefined,
    simulated: false,
    weatherAdaptation: null,
    tour: null,
    catalog: [],
  });

  assert.deepEqual(request.guide_control, {
    schema_version: "1",
    style: "short_narration",
    interests: [],
    time_budget: null,
    weather_adaptation: null,
    simulated: false,
  });
});

test("页面将情境讲解控制传递到聊天 store，store 序列化为 guide_control", async () => {
  const view = await readFile(new URL("../src/views/tourist/ChatView.vue", import.meta.url), "utf8");
  const store = await readFile(new URL("../src/stores/chat.js", import.meta.url), "utf8");
  assert.match(view, /guideControl:\s*payload\.guide_control\s*\|\|\s*null/);
  assert.match(view, /guideControl:\s*extraOptions\.guideControl\s*\|\|\s*null/);
  assert.match(store, /guide_control:\s*options\.guideControl\s*\|\|\s*null/);
});
