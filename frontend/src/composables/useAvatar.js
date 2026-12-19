import { getCurrentScope, onScopeDispose, readonly, ref } from "vue";
import {
  getAvatarIntentAction,
  getAvatarAction,
  isFarewellText,
  isGreetingText,
  matchRouteAction,
  selectSpeakingAction,
} from "../components/avatar-actions.js";

export const GUIDE_PERSONA = {
  name: "小灵",
  greeting: "您好！我是景区智慧导游小灵，很高兴陪您一起游览。想了解景点故事、规划路线，或认一认眼前的风景，都可以问我。",
  contextIntro: {
    general: "让我为您介绍一下：",
    photo: "让我看看您拍到了什么……",
    route: "为您规划游览路线……",
  },
};

const STATES = ["idle", "listening", "thinking", "speaking", "happy", "apology", "guide"];

// 口型与说话动作只跟随真实播放开始后的音频，不因领取、入队、情绪或口型文本就假装开口。
export function isAvatarAudioActive({ playbackActive = false } = {}) {
  return playbackActive === true;
}

const EXPLICIT_AVATAR_STATES = ["happy", "apology", "guide"];

// 无音频时不能露出 speaking 状态；情绪和思考/聆听等状态保持。
export function resolveAvatarDisplayState({
  avatarState = "idle",
  emotion = "neutral",
  audioActive = false,
} = {}) {
  if (audioActive) {
    return EXPLICIT_AVATAR_STATES.includes(avatarState) ? avatarState : "speaking";
  }
  if (avatarState === "speaking") {
    return EXPLICIT_AVATAR_STATES.includes(emotion) ? emotion : "idle";
  }
  return avatarState;
}

export function useAvatar(options = {}) {
  const now = options.now ?? Date.now;
  const random = options.random ?? Math.random;
  const schedule = options.setTimeout ?? setTimeout;
  const cancel = options.clearTimeout ?? clearTimeout;
  const currentState = ref("idle");
  const currentEmotion = ref("neutral");
  const currentViseme = ref("");
  const currentAction = ref("");
  const actionKey = ref(0);
  const roundId = ref(0);
  const actionRequest = ref(null);
  const lastActionEvent = ref(null);
  const deterministic = ref(options.deterministic === true);

  let idleTimer = null;
  let lastSpeakingGestureAt = -Infinity;
  let speechTail = "";
  let gestureRequested = false;
  let disposed = false;

  const SPEAKING_GESTURE_INTERVAL_MS = 9000;

  function isCurrent(meta) {
    const id = typeof meta === "number" ? meta : meta?.roundId;
    return !disposed && (id == null || id === roundId.value);
  }

  function clearIdleTimer() {
    if (idleTimer !== null) cancel(idleTimer);
    idleTimer = null;
  }

  function beginRound() {
    if (disposed) return null;
    clearIdleTimer();
    roundId.value += 1;
    speechTail = "";
    gestureRequested = false;
    lastSpeakingGestureAt = -Infinity;
    currentViseme.value = "";
    currentAction.value = "";
    actionRequest.value = null;
    lastActionEvent.value = null;
    return roundId.value;
  }

  function setDeterministicMode(enabled) {
    if (disposed || deterministic.value === (enabled === true)) return;
    deterministic.value = enabled === true;
    speechTail = "";
  }

  function setState(state, meta) {
    if (!isCurrent(meta) || !STATES.includes(state)) return;
    clearIdleTimer();
    currentState.value = state;
    if (["idle", "listening", "thinking"].includes(state)) {
      currentEmotion.value = "neutral";
    }
  }

  function selectGesture(payload, preset) {
    const text = payload.viseme_text;
    if (deterministic.value) {
      if (gestureRequested || typeof text !== "string" || !text) return null;
      // 先匹配完整片段，只保留有界尾部用于跨片段匹配。
      const combined = speechTail + text;
      speechTail = combined.slice(-160);
      return matchRouteAction(combined, preset);
    }
    if (getAvatarAction(payload.action)) {
      return { action: payload.action, source: "avatar_event", reason: "payload_action" };
    }
    if (text && now() - lastSpeakingGestureAt >= SPEAKING_GESTURE_INTERVAL_MS
      && selectSpeakingAction(text, random())) {
      return { action: getAvatarIntentAction("explain", preset), source: "default", reason: "speaking_roll" };
    }
    return null;
  }

  function handleAvatarEvent(payload, preset = "modern", meta) {
    if (typeof preset !== "string") {
      meta = preset;
      preset = meta?.preset ?? "modern";
    }
    if (!payload || typeof payload !== "object" || !isCurrent(meta) || !isCurrent(payload)) return false;
    const decision = selectGesture(payload, preset);
    if (decision?.action && triggerAction(decision.action, decision)) {
      gestureRequested = true;
      lastSpeakingGestureAt = now();
    }
    if (payload.viseme_text !== undefined) currentViseme.value = payload.viseme_text || "";
    if (payload.emotion) currentEmotion.value = payload.emotion;
    if (["happy", "apology", "speaking", "guide"].includes(payload.emotion)) {
      setState(payload.emotion);
    } else if (payload.viseme_text !== undefined && !["happy", "apology", "guide"].includes(currentState.value)) {
      setState("speaking");
    }
    return true;
  }

  function handleUserQuery(text, preset = "modern") {
    if (isGreetingText(text)) {
      triggerAction(getAvatarIntentAction("greet", preset));
      return "greet";
    }
    if (isFarewellText(text)) {
      triggerAction(getAvatarIntentAction("farewell", preset));
      return "farewell";
    }
    return "";
  }

  function triggerAction(action, meta = {}) {
    if (!isCurrent(meta) || typeof action !== "string") return null;
    const name = action.trim();
    if (!getAvatarAction(name) && name !== "applaud") return null;
    const request = {
      requestId: ++actionKey.value, roundId: roundId.value, action: name,
      source: meta.source || "manual", reason: meta.reason || "explicit_request",
      matchedTerms: meta.matchedTerms || [], status: "requested",
    };
    currentAction.value = name;
    actionRequest.value = request;
    return request;
  }

  // 请求可能因冷却或优先级被跳过；只有组件事件代表实际播放结果。
  function handleActionLifecycle(type, detail = {}) {
    if (!detail || !isCurrent(detail) || typeof type !== "string") return null;
    const kind = type.replace(/^action-/, "");
    if (!["start", "end", "error"].includes(kind)) return null;
    if (detail.requestId != null && detail.requestId !== actionRequest.value?.requestId) return null;
    const event = { type: kind, action: detail.action || "", reason: detail.reason || "", roundId: roundId.value };
    if (detail.requestId != null) event.requestId = detail.requestId;
    if (detail.error !== undefined) event.error = String(detail.error?.message ?? detail.error);
    lastActionEvent.value = event;
    return event;
  }

  function scheduleIdle(delayMs = 500, meta, options = {}) {
    if (!isCurrent(meta)) return null;
    clearIdleTimer();
    const round = roundId.value;
    const states = Array.isArray(options.states) ? options.states : ["speaking"];
    const canIdle = typeof options.canIdle === "function" ? options.canIdle : null;
    const timer = schedule(() => {
      if (!isCurrent(round) || idleTimer !== timer) return;
      idleTimer = null;
      if (canIdle && !canIdle()) return;
      if (states.includes(currentState.value)) setState("idle", round);
    }, delayMs);
    idleTimer = timer;
    return timer;
  }

  function onAudioEnded(meta) {
    if (!isCurrent(meta) || currentState.value !== "speaking") return;
    scheduleIdle(500, meta, { states: ["speaking"] });
  }

  function dispose() {
    if (disposed) return;
    beginRound();
    disposed = true;
  }
  if (getCurrentScope()) onScopeDispose(dispose);

  return {
    currentState,
    currentEmotion,
    currentViseme,
    currentAction,
    actionKey,
    roundId,
    actionRequest,
    lastActionEvent,
    isDeterministic: readonly(deterministic),
    setDeterministicMode,
    beginRound,
    resetRound: beginRound,
    handleActionLifecycle,
    clearIdleTimer,
    dispose,
    setState,
    triggerAction,
    handleAvatarEvent,
    handleUserQuery,
    scheduleIdle,
    onAudioEnded,
  };
}
