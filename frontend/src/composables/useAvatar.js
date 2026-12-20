import { computed, ref } from "vue";
import {
  AVATAR_SPEAKING_RULES,
  matchRouteAction,
  resolveSpeakingActionDetailed,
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
const SPEAKING_GESTURE_INTERVAL_MS = 9000;
const DETERMINISTIC_SPEECH_TEXT_LIMIT = 160;
const DETERMINISTIC_ALLOWED_ACTIONS = Object.freeze([
  AVATAR_SPEAKING_RULES.route.action,
  AVATAR_SPEAKING_RULES.negation.action,
]);
const ACTION_LIFECYCLE_TYPES = Object.freeze({
  start: "start",
  "action-start": "start",
  end: "end",
  "action-end": "end",
  error: "error",
  "action-error": "error",
});

function normalizeMatchedTerms(value) {
  if (!Array.isArray(value)) return [];
  return value
    .filter((term) => typeof term === "string" && term.trim())
    .map((term) => term.trim());
}

function resolveEventRoundId(eventMeta) {
  if (typeof eventMeta === "number" && Number.isInteger(eventMeta)) return eventMeta;
  if (eventMeta && typeof eventMeta === "object"
    && typeof eventMeta.roundId === "number" && Number.isInteger(eventMeta.roundId)) {
    return eventMeta.roundId;
  }
  return null;
}

export function useAvatar(options = {}) {
  const config = options && typeof options === "object" ? options : {};
  const now = typeof config.now === "function" ? config.now : () => Date.now();
  const random = typeof config.random === "function" ? config.random : Math.random;
  const scheduleTimeout = typeof config.setTimeout === "function" ? config.setTimeout : setTimeout;
  const cancelTimeout = typeof config.clearTimeout === "function" ? config.clearTimeout : clearTimeout;

  const currentState = ref("idle");
  const currentEmotion = ref("neutral");
  const currentViseme = ref("");
  const currentAction = ref("");
  const actionKey = ref(0);
  const actionRequest = ref(null);
  const lastActionEvent = ref(null);
  const roundId = ref(0);
  const deterministicMode = ref(config.deterministic === true);
  const isDeterministic = computed(() => deterministicMode.value);
  const disposed = { value: false };

  let idleTimer = null;
  let lastSpeakingGestureAt = -Infinity;
  let roundSpeakingGestureRequested = false;
  // 只保留本轮流式 viseme_text 的末尾窗口，既覆盖跨片段词，又保证内存有界。
  let roundSpeakingText = "";
  let actionRequestSequence = 0;

  function clearIdleTimer() {
    if (idleTimer !== null) {
      cancelTimeout(idleTimer);
      idleTimer = null;
    }
  }

  function setState(state) {
    if (!STATES.includes(state)) {
      return;
    }
    currentState.value = state;
    if (["idle", "listening", "thinking"].includes(state)) {
      currentEmotion.value = "neutral";
    }
    // 任何显式状态切换都让旧的延迟回 idle 计时器失效。
    clearIdleTimer();
  }

  function triggerAction(action, metadata = {}) {
    if (disposed.value || typeof action !== "string" || !action.trim()) return null;
    const meta = metadata && typeof metadata === "object" ? metadata : {};
    const request = {
      requestId: ++actionRequestSequence,
      action: action.trim(),
      source: typeof meta.source === "string" && meta.source.trim() ? meta.source.trim() : "manual",
      reason: typeof meta.reason === "string" && meta.reason.trim() ? meta.reason.trim() : "explicit_request",
      matchedTerms: normalizeMatchedTerms(meta.matchedTerms),
      roundId: Number.isInteger(meta.roundId) ? meta.roundId : roundId.value,
      // 这里只记录“已向 ThreeAvatar 发出请求”，不把请求等同于已播放。
      status: "requested",
    };
    actionRequest.value = request;
    currentAction.value = request.action;
    // 即使连续触发同名动作，递增 key 也能让 ThreeAvatar 收到新的播放请求。
    actionKey.value += 1;
    return request;
  }

  function requestSpeakingAction(decision, round) {
    if (!decision?.action) return null;
    return triggerAction(decision.action, {
      source: decision.source,
      reason: decision.reason,
      matchedTerms: decision.matchedTerms,
      roundId: round,
    });
  }

  function evaluateDeterministicSpeech(fragment) {
    if (typeof fragment !== "string" || !fragment) return null;
    // 先对“旧窗口 + 当前完整片段”判规则，避免长片段的开头命中词被截掉。
    const combined = `${roundSpeakingText}${fragment}`;
    const matched = matchRouteAction(combined);
    roundSpeakingText = combined.length > DETERMINISTIC_SPEECH_TEXT_LIMIT
      ? combined.slice(-DETERMINISTIC_SPEECH_TEXT_LIMIT)
      : combined;
    if (!matched.action || !DETERMINISTIC_ALLOWED_ACTIONS.includes(matched.action)) return null;
    return matched;
  }

  function handleAvatarEvent(payload, eventMeta = null) {
    if (disposed.value || !payload || typeof payload !== "object") return false;
    const eventRoundId = resolveEventRoundId(eventMeta);
    if (eventRoundId !== null && eventRoundId !== roundId.value) {
      // 上一轮遗留的回调/SSE 事件不再影响当前轮。
      return false;
    }

    if (deterministicMode.value) {
      // 确定性模式只接受路由/否定规则从文本匹配出的动作；payload.action
      // 不能绕过规则直接抢占动作请求。每轮最多发出一次讲解手势请求。
      if (payload.viseme_text !== undefined && !roundSpeakingGestureRequested) {
        const matched = evaluateDeterministicSpeech(payload.viseme_text);
        if (matched) {
          const requested = requestSpeakingAction(matched, roundId.value);
          if (requested) {
            lastSpeakingGestureAt = now();
            roundSpeakingGestureRequested = true;
          }
        }
      }
    } else if (payload.action) {
      const requested = triggerAction(payload.action, {
        source: "avatar_event",
        reason: "payload_action",
        matchedTerms: [],
        roundId: roundId.value,
      });
      if (requested) {
        lastSpeakingGestureAt = now();
        roundSpeakingGestureRequested = true;
      }
    } else if (payload.viseme_text !== undefined) {
      const timestamp = now();
      if (timestamp - lastSpeakingGestureAt >= SPEAKING_GESTURE_INTERVAL_MS) {
        const decision = resolveSpeakingActionDetailed(payload.viseme_text, random());
        if (decision.action && requestSpeakingAction(decision, roundId.value)) {
          lastSpeakingGestureAt = timestamp;
        }
      }
    }

    if (payload.emotion) {
      currentEmotion.value = payload.emotion;
      if (payload.emotion === "happy") {
        setState("happy");
        return true;
      }
      if (payload.emotion === "apology") {
        setState("apology");
        return true;
      }
      if (payload.emotion === "speaking") {
        setState("speaking");
        return true;
      }
      if (payload.emotion === "guide") {
        setState("guide");
        return true;
      }
    }
    if (payload.viseme_text !== undefined) {
      currentViseme.value = payload.viseme_text || "";
      if (currentState.value !== "happy" && currentState.value !== "apology" && currentState.value !== "guide") {
        setState("speaking");
      }
    }
    return true;
  }

  function handleActionLifecycle(type, payload = {}) {
    if (disposed.value) return null;
    const normalizedType = ACTION_LIFECYCLE_TYPES[type];
    if (!normalizedType) return null;
    const detail = payload && typeof payload === "object" ? payload : {};
    // 界限说明：ThreeAvatar 现有 action-start/action-end/action-error 负载只有
    // action/label/reason/error，不含 requestId，无法把事件可靠归属到某一次请求，
    // 也不能据此拦截旧请求事件。只有调用方额外提供 roundId/requestId 时才做
    // 对应过滤；缺失时仅记录“实际观察到的最近生命周期事件”，不推断已播放。
    if (Number.isInteger(detail.roundId) && detail.roundId !== roundId.value) return null;
    if (Number.isInteger(detail.requestId)
      && detail.requestId !== actionRequest.value?.requestId) return null;
    const event = {
      type: normalizedType,
      action: typeof detail.action === "string" ? detail.action : "",
      reason: typeof detail.reason === "string" ? detail.reason : "",
      roundId: roundId.value,
    };
    if (Number.isInteger(detail.requestId)) event.requestId = detail.requestId;
    if (detail.error !== undefined) {
      event.error = detail.error instanceof Error ? detail.error.message : String(detail.error);
    }
    lastActionEvent.value = event;
    return event;
  }

  function beginRound() {
    clearIdleTimer();
    roundId.value += 1;
    roundSpeakingGestureRequested = false;
    roundSpeakingText = "";
    // 每轮都重置普通模式的讲解手势冷却，避免上一轮末尾手势抑制下一轮首次手势。
    lastSpeakingGestureAt = -Infinity;
    currentViseme.value = "";
    currentAction.value = "";
    actionRequest.value = null;
    lastActionEvent.value = null;
    // actionKey 保持单调递增，不随轮次回退，避免旧组件监听误判重播。
    return roundId.value;
  }

  function setDeterministicMode(enabled) {
    // 仅显式传入布尔 true 才开启，普通调用路径保持原随机/时间节流行为。
    const nextMode = enabled === true;
    if (nextMode !== deterministicMode.value) {
      roundSpeakingText = "";
    }
    deterministicMode.value = nextMode;
  }

  function setIdleWithDelay(delayMs = 500) {
    clearIdleTimer();
    const targetRound = roundId.value;
    idleTimer = scheduleTimeout(() => {
      idleTimer = null;
      if (disposed.value || roundId.value !== targetRound) return;
      if (currentState.value === "speaking") {
        setState("idle");
      }
    }, delayMs);
  }

  function onAudioEnded(eventMeta = null) {
    if (disposed.value) return;
    const eventRoundId = resolveEventRoundId(eventMeta);
    if (eventRoundId !== null && eventRoundId !== roundId.value) return;
    if (currentState.value === "speaking") {
      setIdleWithDelay(500);
    }
  }

  function dispose() {
    disposed.value = true;
    clearIdleTimer();
    roundSpeakingText = "";
    roundId.value += 1;
  }

  return {
    currentState,
    currentEmotion,
    currentViseme,
    currentAction,
    actionKey,
    actionRequest,
    lastActionEvent,
    isDeterministic,
    roundId,
    setState,
    triggerAction,
    handleAvatarEvent,
    handleActionLifecycle,
    beginRound,
    resetRound: beginRound,
    setDeterministicMode,
    onAudioEnded,
    dispose,
    clearIdleTimer,
  };
}
