import assert from "node:assert/strict";
import { test } from "node:test";

import {
  CHAT_PERSONA_FALLBACK,
  buildChatRetryTtsConfig,
  buildChatTtsConfig,
  resolveChatPersona,
} from "../src/utils/chatPersona.js";

const BACKEND_PERSONAS = ["hanfu", "monk", "modern"];

test("三种前台角色都映射为合法的后端 persona", () => {
  for (const persona of BACKEND_PERSONAS) {
    assert.equal(resolveChatPersona(persona), persona);
    assert.equal(buildChatTtsConfig({ modelKey: persona }).persona, persona);
  }
});

test("未知或缺失角色安全回退，且不会把非法值发到后端", () => {
  const invalidRoles = ["robot", "MONK", "", " monk ", null, undefined, 42, {}];
  for (const modelKey of invalidRoles) {
    const persona = resolveChatPersona(modelKey);
    assert.equal(persona, CHAT_PERSONA_FALLBACK);
    assert.ok(BACKEND_PERSONAS.includes(persona));
  }
});

test("首次请求保留现有语音映射与播放参数", () => {
  const ttsConfig = buildChatTtsConfig({
    modelKey: "hanfu",
    voiceType: "deep-male",
    playbackRate: 1.25,
    volume: 60,
  });

  assert.deepEqual(ttsConfig, {
    persona: "hanfu",
    voiceType: "deep-male",
    playbackRate: 1.25,
    volume: 60,
  });
});

test("重试覆盖当前角色 persona，并保留上次请求的语音配置", () => {
  const failedTtsConfig = {
    persona: "hanfu",
    voiceType: "deep-male",
    playbackRate: 1,
    volume: 80,
  };
  const retryTtsConfig = buildChatRetryTtsConfig({
    modelKey: "modern",
    playbackRate: 1.5,
  });

  // 对齐 stores/chat.js 的重试浅合并顺序：{...上次, ...重试覆盖}
  const merged = { ...failedTtsConfig, ...retryTtsConfig };

  assert.deepEqual(retryTtsConfig, { persona: "modern", playbackRate: 1.5 });
  assert.equal(merged.persona, "modern");
  assert.equal(merged.playbackRate, 1.5);
  assert.equal(merged.voiceType, "deep-male");
  assert.equal(merged.volume, 80);
});

test("重试时角色变成未知值也只会发送合法 fallback", () => {
  const retryTtsConfig = buildChatRetryTtsConfig({
    modelKey: "ghost-guide",
    playbackRate: 1,
  });

  assert.equal(retryTtsConfig.persona, CHAT_PERSONA_FALLBACK);
  assert.ok(BACKEND_PERSONAS.includes(retryTtsConfig.persona));
});
