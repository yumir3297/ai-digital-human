import test from "node:test";
import assert from "node:assert/strict";

import { CHECKIN_CARD_SIZE } from "../src/utils/checkinCard.js";
import { shareImageFile } from "../src/utils/shareFile.js";
import { readFile } from "node:fs/promises";
import vm from "node:vm";

test("check-in card uses a stable portrait share size", () => {
  assert.deepEqual(CHECKIN_CARD_SIZE, { width: 1080, height: 1350 });
});

test("编辑标签或留言时立即使旧海报失效", async () => {
  const source = await readFile(new URL("../src/components/CheckinCapture.vue", import.meta.url), "utf8");
  const match = source.match(/watch\(\[spotName, note\],[\s\S]*?\}, \{ flush: "sync" \}\);/);
  assert.ok(match, "card invalidation must use a synchronous watcher");
  const revoked = [];
  let invalidate;
  const sandbox = {
    watch: (_sources, callback, options) => { assert.equal(options.flush, "sync"); invalidate = callback; },
    generation: 0,
    spotName: { value: "原标签" }, note: { value: "" },
    cardUrl: { value: "blob:old" }, cardFile: { value: { id: "old" } }, status: { value: "旧状态" },
    URL: { revokeObjectURL: url => revoked.push(url) },
  };
  vm.runInNewContext(match[0], sandbox);
  sandbox.spotName.value = "新标签";
  invalidate();
  assert.equal(sandbox.cardFile.value, null);
  assert.equal(sandbox.cardUrl.value, "");
  assert.equal(sandbox.status.value, "");
  assert.deepEqual(revoked, ["blob:old"]);
  assert.equal(sandbox.generation, 1);
  sandbox.cardFile.value = { id: "new" };
  sandbox.note.value = "新留言";
  invalidate();
  assert.equal(sandbox.cardFile.value, null);
  assert.equal(sandbox.generation, 2);
});

test("迟到的分享结果不能写入关闭或替换后的海报会话", async () => {
  const source = await readFile(new URL("../src/components/CheckinCapture.vue", import.meta.url), "utf8");
  const match = source.match(/async function share\(\) \{([\s\S]*?)\n\}/);
  assert.ok(match, "share handler must exist");
  let finish;
  const sandbox = {
    generation: 0,
    cardFile: { value: { id: "old" } },
    dialogRef: { value: { open: true } },
    spotName: { value: "景点" },
    status: { value: "" },
    shareImageFile: () => new Promise(resolve => { finish = resolve; }),
  };
  const share = vm.runInNewContext(`(async function share() {${match[1]}\n})`, sandbox);
  const pending = share();
  sandbox.generation += 1;
  sandbox.cardFile.value = { id: "new" };
  sandbox.status.value = "新会话状态";
  finish({ ok: true, method: "file-share" });
  await pending;
  assert.equal(sandbox.status.value, "新会话状态");
  const next = share();
  finish({ ok: false, method: "cancelled" });
  await next;
  assert.match(sandbox.status.value, /海报仍保留/);
});

test("file sharing falls back without pretending that sharing succeeded", async () => {
  const originalNavigator = globalThis.navigator;
  Object.defineProperty(globalThis, "navigator", { configurable: true, value: {} });
  const result = await shareImageFile(new Blob(["photo"], { type: "image/jpeg" }));
  assert.equal(result.ok, false);
  assert.equal(result.method, "unavailable");
  Object.defineProperty(globalThis, "navigator", { configurable: true, value: originalNavigator });
});

test("文件分享不受支持时不退化为仅分享文字", async () => {
  const original = Object.getOwnPropertyDescriptor(globalThis, "navigator");
  let calls = 0;
  Object.defineProperty(globalThis, "navigator", { configurable: true, value: {
    canShare: () => false, share: async () => { calls += 1; },
  } });
  try {
    const result = await shareImageFile(new Blob(["photo"], { type: "image/jpeg" }));
    assert.equal(result.method, "unavailable");
    assert.equal(calls, 0);
  } finally {
    if (original) Object.defineProperty(globalThis, "navigator", original);
    else delete globalThis.navigator;
  }
});
