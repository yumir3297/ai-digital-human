import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import { test } from "node:test";

// No frontend dependencies are installed in this checkout. `ref` is all the
// logic under test needs from Vue; the resolve hook also supports the
// extensionless imports used by the Vite source tree.
registerHooks({
  resolve(specifier, context, nextResolve) {
    if (specifier === "vue") {
      const source = "export function ref(value) { return { value }; }";
      return { url: `data:text/javascript,${encodeURIComponent(source)}`, shortCircuit: true };
    }
    if (specifier.startsWith(".") && !specifier.endsWith(".js")) {
      try {
        return nextResolve(`${specifier}.js`, context);
      } catch {
        // Fall through to the default resolver for extensionless non-files.
      }
    }
    return nextResolve(specifier, context);
  },
});

const {
  useNarration,
  registerNarrationStop,
  stopNarrationOutput,
} = await import("../src/composables/useNarration.js");
const { useAudioPlayer } = await import("../src/composables/useAudioPlayer.js");

const SPOT_A = { name: "A", lat: 30, lng: 120, desc: "A 讲解" };
const audio = useAudioPlayer();

async function withClock(fn) {
  const realNow = Date.now;
  let now = 1_700_000_000_000;
  Date.now = () => now;
  try {
    return await fn({ advance(ms) { now += ms; } });
  } finally {
    Date.now = realNow;
  }
}

function createNarration({ busy = true } = {}) {
  const state = {
    position: { ...SPOT_A },
    busy,
    played: [],
  };
  const narration = useNarration({
    getPosition: () => state.position,
    getSpots: () => [SPOT_A],
    isBusy: () => state.busy,
    onTrigger: (spot) => { state.played.push(spot.name); },
  });
  return {
    narration,
    state,
    tick() {
      narration.update();
      narration.drainPending();
    },
  };
}

function stopEverywhere({ stopPlayback, stopChat }) {
  return stopNarrationOutput({
    getActivePlayback: () => audio.activePlayback.value,
    stopPlayback,
    stopChat,
  });
}

test("全局停止命中已注册的 MapView：清理 pending、停止自身会话、recorder 到 user-stop", async () => {
  await withClock(async () => {
    audio.stop();
    const h = createNarration({ busy: true });
    h.tick();
    assert.equal(h.narration.status.value, "pending");

    const events = [];
    const session = audio.claimPlayback("map-narration", (reason) => {
      events.push(["owner-stopped", reason]);
    });
    assert.equal(audio.isPlaying.value, false, "会话已 claim 但尚未开始播放，覆盖加载阶段");
    const unregister = registerNarrationStop((reason) => {
      events.push(["narration-stop", reason]);
      h.narration.stop();
      if (audio.activePlayback.value?.id === session.id) audio.stop(session.id, reason);
    });
    let chatStops = 0;
    let playbackStops = 0;

    const route = stopEverywhere({
      stopPlayback: (id, reason) => { playbackStops += 1; audio.stop(id, reason); },
      stopChat: () => { chatStops += 1; },
    });
    unregister();

    assert.equal(route, "map");
    assert.deepEqual(events, [
      ["narration-stop", "user-stop"],
      ["owner-stopped", "user-stop"],
    ]);
    assert.equal(playbackStops, 0, "已由所有者停止的会话不应再被兜底停止");
    assert.equal(chatStops, 0, "停止地图讲解不得顺带停止聊天 owner");
    assert.equal(audio.activePlayback.value, null);

    h.state.busy = false;
    h.tick();
    assert.deepEqual(h.state.played, [], "全局停止后 timer 不得补播 pending");
  });
});

test("聊天 owner 活跃时仍清空地图 pending，但不直接停止聊天会话", async () => {
  await withClock(async () => {
    audio.stop();
    const h = createNarration({ busy: true });
    h.tick();

    let chatStops = 0;
    let playbackStops = 0;
    let chatWasActiveWhenDelegated = false;
    const chatSession = audio.claimPlayback("chat", () => {});
    const unregister = registerNarrationStop(() => h.narration.stop());

    const route = stopEverywhere({
      stopPlayback: () => { playbackStops += 1; },
      stopChat: () => {
        chatStops += 1;
        chatWasActiveWhenDelegated = audio.activePlayback.value?.id === chatSession.id;
        audio.stop(chatSession.id, "user-stop");
      },
    });
    unregister();

    assert.equal(route, "chat");
    assert.equal(playbackStops, 0, "非 map owner 不得被本入口直接停止");
    assert.equal(chatStops, 1);
    assert.equal(chatWasActiveWhenDelegated, true, "聊天仍由其自身 stopOutput 负责停止");

    h.state.busy = false;
    h.tick();
    assert.deepEqual(h.state.played, [], "即使聊天正在播放，地图 pending 也已被全局停止清空");
  });
});

test("MapView 未注册时兜底只停止 map-narration 会话，并携带 user-stop 原因", async () => {
  await withClock(async () => {
    audio.stop();
    const h = createNarration({ busy: true });
    h.tick();

    const reasons = [];
    const session = audio.claimPlayback("map-narration", (reason) => {
      reasons.push(reason);
      if (reason === "user-stop") h.narration.stop();
      else h.narration.status.value = "idle";
    });
    let chatStops = 0;

    const route = stopEverywhere({
      stopPlayback: (id, reason) => audio.stop(id, reason),
      stopChat: () => { chatStops += 1; },
    });

    assert.equal(route, "map");
    assert.deepEqual(reasons, ["user-stop"]);
    assert.equal(audio.activePlayback.value, null);
    assert.equal(chatStops, 0);
    assert.equal(h.narration.status.value, "idle");

    h.state.busy = false;
    h.tick();
    assert.deepEqual(h.state.played, []);
  });
});

test("自然完成与其他抢占原因不进入全局停止，仍保留有效 pending", async () => {
  await withClock(async () => {
    audio.stop();
    const h = createNarration({ busy: true });
    h.tick();

    const session = audio.claimPlayback("map-narration", (reason) => {
      // Mirrors MapView: only the global user-stop reason clears the queue.
      if (reason === "user-stop") h.narration.stop();
      else h.narration.status.value = "idle";
    });
    let chatStops = 0;
    const unregister = registerNarrationStop(() => h.narration.stop());

    // Natural completion of playback.
    audio.stop(session.id, "completed");
    h.state.busy = false;
    h.tick();
    assert.deepEqual(h.state.played, ["A"], "自然完成仍应补播有效 pending");

    // A fresh pending interrupted by visitor input keeps its queue too.
    h.state.busy = true;
    audio.claimPlayback("map-narration", (reason) => {
      if (reason === "user-stop") h.narration.stop();
      else h.narration.status.value = "idle";
    });
    h.narration.trigger(SPOT_A);
    const visitorSession = audio.activePlayback.value;
    audio.stop(visitorSession.id, "visitor-input");
    assert.equal(chatStops, 0);
    h.state.busy = false;
    h.tick();
    assert.deepEqual(h.state.played, ["A", "A"], "visitor-input 只暂停当前讲解，不清排队");
    unregister();
  });
});

test("注销后的讲解实例不会响应后续全局停止", async () => {
  audio.stop();
  let calls = 0;
  const unregister = registerNarrationStop(() => { calls += 1; });
  unregister();
  unregister(); // idempotent

  let chatStops = 0;
  const route = stopEverywhere({
    stopPlayback: () => {},
    stopChat: () => { chatStops += 1; },
  });
  assert.equal(route, "chat");
  assert.equal(calls, 0);
  assert.equal(chatStops, 1);
});
