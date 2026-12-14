import test from "node:test";
import assert from "node:assert/strict";

import { CHECKIN_CARD_SIZE } from "../src/utils/checkinCard.js";
import { shareImageFile } from "../src/utils/shareFile.js";

test("check-in card uses a stable portrait share size", () => {
  assert.deepEqual(CHECKIN_CARD_SIZE, { width: 1080, height: 1350 });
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
