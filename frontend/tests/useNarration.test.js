import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { registerHooks } from "node:module";
import { test } from "node:test";

// The repository has no installed frontend dependencies. The narration state
// machine only needs Vue's `ref` for its testable refs, so provide a tiny shim
// and teach Node the extensionless imports used by the Vite source tree.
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

const { useNarration } = await import("../src/composables/useNarration.js");
const {
  COOLDOWN_MS,
  EXIT_RADIUS_M,
  PENDING_MAX_WAIT_MS,
} = await import("../src/constants/narration.js");

const SPOT_A = { name: "A", lat: 30, lng: 120, desc: "A 讲解" };
const SPOT_B = { name: "B", lat: 30.01, lng: 120, desc: "B 讲解" };
const METERS_PER_DEGREE_LAT = 111_320;

function at(spot, meters = 0) {
  return { lat: spot.lat + meters / METERS_PER_DEGREE_LAT, lng: spot.lng };
}

async function settle() {
  await Promise.resolve();
  await Promise.resolve();
}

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

function createHarness({
  spots = [SPOT_A],
  start = at(spots[0]),
  busy = false,
  autoResolve = true,
} = {}) {
  const state = {
    position: { ...start },
    busy,
    played: [],
    completed: [],
    interrupts: 0,
  };
  const pendingPlays = [];
  const narration = useNarration({
    getPosition: () => state.position,
    getSpots: () => spots,
    isBusy: () => state.busy,
    onTrigger: (spot) => {
      state.played.push(spot.name);
      if (autoResolve) return undefined;
      return new Promise((resolve, reject) => {
        pendingPlays.push({ spot, resolve, reject });
      });
    },
    onInterrupt: () => {
      state.interrupts += 1;
      return true;
    },
    completionState: {
      completed: [],
      record: (name) => state.completed.push(name),
    },
  });

  return {
    narration,
    state,
    pendingPlays,
    tick() {
      narration.update();
      narration.drainPending();
    },
    move(spot, meters = 0) {
      state.position = at(spot, meters);
    },
  };
}

test("显式停止清空忙时排队，停留原地不补播，离开滞回区后再进入才重听", async () => {
  await withClock(async ({ advance }) => {
    const h = createHarness({ busy: true });
    h.tick();
    assert.equal(h.narration.status.value, "pending");
    assert.deepEqual(h.state.played, []);

    h.narration.stop();
    h.state.busy = false;
    h.tick();
    h.tick();
    assert.deepEqual(h.state.played, [], "停止后定时器 drainPending 不得自行补播");
    assert.equal(h.narration.status.value, "idle");
    assert.deepEqual(h.state.completed, [], "用户停止不能记为自然完成");

    // 100m is inside EXIT_RADIUS_M but outside TRIGGER_RADIUS_M: hysteresis keeps suppression.
    h.move(SPOT_A, 100);
    h.tick();
    assert.deepEqual(h.state.played, [], "滞回区内移动不应重新触发");

    // Leaving the EXIT ring clears the handled marker; re-entry can trigger again.
    h.move(SPOT_A, EXIT_RADIUS_M + 5);
    h.tick();
    advance(COOLDOWN_MS + 1);
    h.move(SPOT_A, 0);
    h.tick();
    assert.deepEqual(h.state.played, ["A"]);
  });
});

test("忙时排队在自然空闲后补播一次，正常播放结束不会原地重复", async () => {
  await withClock(async () => {
    const h = createHarness({ busy: true });
    h.tick();
    assert.equal(h.narration.status.value, "pending");

    // Natural completion of the busy owner (chat/another audio), not an explicit stop.
    h.state.busy = false;
    h.tick();
    assert.deepEqual(h.state.played, ["A"]);
    await settle();

    h.tick();
    assert.deepEqual(h.state.played, ["A"], "自然补播后仍停留原地不应重复");
  });
});

test("用户提问打断当前讲解后，同一位置不自动续播；新地点待播在问答结束后恢复", async () => {
  await withClock(async ({ advance }) => {
    const h = createHarness({ spots: [SPOT_A, SPOT_B], busy: false });
    h.tick();
    await settle();
    assert.deepEqual(h.state.played, ["A"]);

    // ChatView sets busy and MapView stops its own audio, but does not call stopNarration.
    h.state.busy = true;
    h.tick();
    h.state.busy = false;
    h.tick();
    assert.deepEqual(h.state.played, ["A"], "问答结束不应自动续播刚被提问打断的同一景点");

    h.state.busy = true;
    advance(COOLDOWN_MS + 1); // walking time to the next spot
    h.move(SPOT_B);
    h.tick();
    assert.deepEqual(h.state.played, ["A"], "忙时只排队，不抢占问答");
    assert.equal(h.narration.status.value, "pending");

    h.state.busy = false;
    h.tick();
    assert.deepEqual(h.state.played, ["A", "B"], "问答自然结束后补播有效待播");
  });
});

test("待播景点走出范围会被丢弃，重新进入后按冷却与滞回正常触发", async () => {
  await withClock(async ({ advance }) => {
    const h = createHarness({ busy: true });
    h.tick();
    assert.equal(h.narration.status.value, "pending");

    h.move(SPOT_A, EXIT_RADIUS_M + 10);
    h.tick();
    assert.equal(h.narration.status.value, "idle");
    h.state.busy = false;
    h.tick();
    assert.deepEqual(h.state.played, [], "离开范围后旧待播必须丢弃");

    advance(COOLDOWN_MS + 1);
    h.move(SPOT_A, 0);
    h.tick();
    assert.deepEqual(h.state.played, ["A"], "重新进入景点范围可正常触发");
  });
});

test("忙时到达新地点会替换旧待播，不会补播已经离开的景点", async () => {
  await withClock(async ({ advance }) => {
    const h = createHarness({ spots: [SPOT_A, SPOT_B], busy: true });
    h.tick();
    assert.equal(h.narration.status.value, "pending");

    advance(COOLDOWN_MS + 1);
    h.move(SPOT_B);
    h.tick();
    assert.equal(h.narration.status.value, "pending");

    h.state.busy = false;
    h.tick();
    assert.deepEqual(h.state.played, ["B"]);
  });
});

test("显式停止优先于排队超时，不会在停止后中断或补播", async () => {
  await withClock(async ({ advance }) => {
    const h = createHarness({ busy: true });
    h.tick();

    advance(PENDING_MAX_WAIT_MS + 1);
    h.narration.stop();
    h.tick();
    assert.equal(h.state.interrupts, 0);
    assert.deepEqual(h.state.played, []);
    assert.equal(h.narration.status.value, "idle");
  });
});

test("停止后迟到的 onTrigger 失败不会清除抑制标记或重新入队", async () => {
  await withClock(async () => {
    const h = createHarness({ busy: true, autoResolve: false });
    h.tick();
    h.state.busy = false;
    h.tick();
    assert.deepEqual(h.state.played, ["A"]);
    assert.equal(h.pendingPlays.length, 1);

    h.narration.stop();
    h.pendingPlays[0].reject(new Error("late abort"));
    await settle();

    assert.equal(h.narration.status.value, "idle");
    assert.equal(h.narration.activeSpot.value?.name, "A", "停止后保留卡片锚点");
    h.tick();
    assert.deepEqual(h.state.played, ["A"], "迟到失败不得使定时器再次补播");
  });
});

test("停止后迟到的 onTrigger 成功只被忽略，不改变状态或重复触发", async () => {
  await withClock(async () => {
    const h = createHarness({ busy: true, autoResolve: false });
    h.tick();
    h.state.busy = false;
    h.tick();
    assert.equal(h.pendingPlays.length, 1);

    h.narration.stop();
    h.pendingPlays[0].resolve();
    await settle();

    assert.equal(h.narration.status.value, "idle");
    h.tick();
    assert.deepEqual(h.state.played, ["A"]);
  });
});

test("MapView 的明确停止路径把停止事件交给讲解状态机", async () => {
  const source = await readFile(new URL("../src/views/tourist/MapView.vue", import.meta.url), "utf8");
  const start = source.indexOf("function stopNarration(");
  assert.ok(start >= 0, "MapView.vue 应存在 stopNarration");
  const body = source.slice(start, source.indexOf("\n}", start));
  assert.match(body, /narration\.stop\(\)/);
});
