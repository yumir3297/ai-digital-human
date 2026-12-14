import { ref } from "vue";
import { haversineMeters, findNearestSpot, TRIGGER_RADIUS_M, EXIT_RADIUS_M, COOLDOWN_MS, PENDING_MAX_WAIT_MS } from "../constants/narration";

const narrationStopHandlers = new Set();

/**
 * 注册可被全局“停止讲解”通知的讲解实例（通常由 MapView 在激活期间注册）。
 * 返回注销函数；注销必须幂等。
 */
export function registerNarrationStop(handler) {
  if (typeof handler !== "function") return () => {};
  narrationStopHandlers.add(handler);
  let registered = true;
  return () => {
    if (!registered) return;
    registered = false;
    narrationStopHandlers.delete(handler);
  };
}

/**
 * 全局明确停止讲解：先通知所有活动讲解状态机，覆盖正在加载与排队待播；
 * 然后只停止仍属于 map-narration 的音频会话。聊天、安全提醒等其他 owner
 * 仍由各自入口停止，避免在这里误停。
 */
export function stopNarrationOutput({ getActivePlayback, stopPlayback, stopChat, reason = "user-stop" } = {}) {
  const active = getActivePlayback?.();
  for (const handler of [...narrationStopHandlers]) {
    try {
      handler(reason);
    } catch {
      // 单个视图清理失败不能阻断全局停止入口。
    }
  }
  if (active?.owner === "map-narration") {
    const remaining = getActivePlayback?.();
    if (remaining?.owner === "map-narration") stopPlayback?.(remaining.id, reason);
    return "map";
  }
  stopChat?.();
  return "chat";
}


/**
 * 触发状态机：进入 TRIGGER_RADIUS_M 触发，离开 EXIT_RADIUS_M 后才可重听。
 * 忙时不打断，记入 pendingSpot；空闲后补播前会重测距离，走远则丢弃。
 * 若排队等待超过 PENDING_MAX_WAIT_MS（当前播放卡住或过长），中断后补播，避免功能被永久阻塞。
 */
export function useNarration({ getPosition, getSpots, isBusy, onTrigger, onInterrupt, completionState, maxPendingWaitMs = PENDING_MAX_WAIT_MS }) {
  const activeSpot = ref(null);
  const completed = completionState?.completed || ref([]);
  const status = ref("idle");
  const lastTriggeredAt = ref(0);

  let pendingSpot = null;
  let pendingSince = 0;
  let insideNames = new Set();
  let generation = 0;

  function update() {
    const position = getPosition();
    const spots = getSpots() || [];
    if (!position) return;

    const nearest = findNearestSpot(position, spots);
    const nearestDistance = nearest ? nearest.distance : Infinity;

    // 更新 inside 集合（滞回：进入用 TRIGGER，退出用 EXIT）
    // 走出 EXIT 半径时同时清除「已触发」标记，使再次进入可重听
    for (const spot of spots) {
      const d = haversineMeters(position, spot);
      if (d <= TRIGGER_RADIUS_M) {
        insideNames.add(spot.name);
      } else if (d > EXIT_RADIUS_M) {
        insideNames.delete(spot.name);
        insideNames.delete(`${spot.name}__done`);
      }
    }

    if (activeSpot.value && insideNames.has(activeSpot.value.name)) {
      return; // 仍在当前景点范围内，保持
    }
    if (activeSpot.value && !insideNames.has(activeSpot.value.name)) {
      activeSpot.value = null;
      if (status.value === "playing") status.value = "idle";
    }

    if (!nearest || nearestDistance > TRIGGER_RADIUS_M) return;
    const spot = nearest.spot;
    if (insideNames.has(`${spot.name}__done`)) return; // 已在本轮区间内触发过

    const now = Date.now();
    if (now - lastTriggeredAt.value < COOLDOWN_MS) return;

    trigger(spot);
  }

  function trigger(spot) {
    insideNames.add(`${spot.name}__done`);
    lastTriggeredAt.value = Date.now();
    if (isBusy && isBusy()) {
      if (pendingSpot && pendingSpot.name !== spot.name) insideNames.delete(`${pendingSpot.name}__done`);
      pendingSpot = spot;
      pendingSince = Date.now();
      status.value = "pending";
      return;
    }
    fire(spot);
  }

  function fire(spot) {
    const currentGeneration = ++generation;
    activeSpot.value = spot;
    status.value = "playing";
    const failed = () => {
      if (currentGeneration !== generation) return;
      insideNames.delete(`${spot.name}__done`);
      lastTriggeredAt.value = 0;
      activeSpot.value = null;
      status.value = "idle";
    };
    try {
      Promise.resolve(onTrigger && onTrigger(spot)).then(() => {
        if (currentGeneration === generation && status.value === "playing") status.value = "idle";
      }, failed);
    } catch {
      failed();
    }
  }

  function markCompleted(spotName) {
    if (!spotName || activeSpot.value?.name !== spotName) return false;
    if (completionState) completionState.record(spotName);
    else if (!completed.value.includes(spotName)) completed.value = [...completed.value, spotName];
    return true;
  }

  /** 由外部在「忙 -> 空闲」时驱动。 */
  function drainPending() {
    if (!pendingSpot) return;
    const position = getPosition();
    if (!position || haversineMeters(position, pendingSpot) > EXIT_RADIUS_M) {
      insideNames.delete(`${pendingSpot.name}__done`);
      lastTriggeredAt.value = 0;
      pendingSpot = null;
      pendingSince = 0;
      status.value = "idle";
      return;
    }
    if (isBusy && isBusy()) {
      // 排队过久说明当前播放卡住或过长，中断后补播，避免功能被永久阻塞
      if (Date.now() - pendingSince < maxPendingWaitMs) return;
      if (!onInterrupt || onInterrupt() !== true) return;
    }
    const spot = pendingSpot;
    pendingSpot = null;
    pendingSince = 0;
    status.value = "idle";
    fire(spot);
  }

  /**
   * 明确停止（用户点击停止、关闭卡片，或自动请求因位置失效被取消）。
   * - 丢弃忙时排队，避免定时器 drainPending 在停止后自行补播；
   * - 把当前/待播景点标记为本轮已处理，停留原地时不再自动触发；
   *   离开 EXIT 半径后标记清除，重新进入才会再次触发；
   * - 保留 activeSpot 供卡片展示与手动重听，音频由调用方停止。
   * 自然播放完成不要调用这里；finishNarration 仍应调用 drainPending。
   */
  function stop() {
    // 让在途 onTrigger 的成功/失败回调失效，避免迟到结果重新入队或清除抑制标记。
    generation += 1;
    if (activeSpot.value) insideNames.add(`${activeSpot.value.name}__done`);
    if (pendingSpot) insideNames.add(`${pendingSpot.name}__done`);
    pendingSpot = null;
    pendingSince = 0;
    status.value = "idle";
  }

  function reset() {
    generation += 1;
    activeSpot.value = null;
    if (!completionState) completed.value = [];
    status.value = "idle";
    pendingSpot = null;
    pendingSince = 0;
    insideNames = new Set();
    lastTriggeredAt.value = 0;
  }

  return { activeSpot, completed, status, update, drainPending, stop, reset, fire, trigger, markCompleted };
}
