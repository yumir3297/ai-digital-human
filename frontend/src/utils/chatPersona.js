import { DEFAULT_AVATAR_PRESET, normalizeAvatarPreset } from "./avatarConfig.js";

// 后端 ChatRequest.persona 只接受这三个值；角色配置异常时回退到默认数字人，
// 避免把未知 model_key 原样发进 /chat/stream 触发 422。
export const CHAT_PERSONA_FALLBACK = DEFAULT_AVATAR_PRESET;

export function resolveChatPersona(modelKey) {
  return normalizeAvatarPreset(modelKey, CHAT_PERSONA_FALLBACK);
}

export function buildChatTtsConfig({ modelKey, voiceType, playbackRate, volume = 80 } = {}) {
  const ttsConfig = { persona: resolveChatPersona(modelKey) };
  if (voiceType !== undefined) ttsConfig.voiceType = voiceType;
  if (playbackRate !== undefined) ttsConfig.playbackRate = playbackRate;
  if (volume !== undefined) ttsConfig.volume = volume;
  return ttsConfig;
}

/**
 * 重试只覆盖会变化的播放参数；persona 仍按当前角色重新解析，
 * 由 chat store 与上次请求的 ttsConfig 浅合并后发出。
 */
export function buildChatRetryTtsConfig({ modelKey, playbackRate } = {}) {
  const ttsConfig = { persona: resolveChatPersona(modelKey) };
  if (playbackRate !== undefined) ttsConfig.playbackRate = playbackRate;
  return ttsConfig;
}
