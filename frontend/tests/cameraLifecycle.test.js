import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import { test } from "node:test";

registerHooks({
  resolve(specifier, context, nextResolve) {
    if (specifier === "vue") {
      const source = "export const ref = value => ({value}); export const shallowRef = ref; export const onBeforeUnmount = () => {};";
      return { url: `data:text/javascript,${encodeURIComponent(source)}`, shortCircuit: true };
    }
    return nextResolve(specifier, context);
  },
});

const { useCamera } = await import("../src/composables/useCamera.js");

test("关闭时待授权的摄像头不能在授权完成后重新开启", async () => {
  const original = Object.getOwnPropertyDescriptor(globalThis, "navigator");
  let resolveStream;
  let stopped = 0;
  Object.defineProperty(globalThis, "navigator", { configurable: true, value: {
    mediaDevices: { getUserMedia: () => new Promise(resolve => { resolveStream = resolve; }) },
  } });
  try {
    const camera = useCamera();
    const pending = camera.start();
    camera.stop();
    resolveStream({ getTracks: () => [{ stop: () => { stopped += 1; } }] });
    assert.equal(await pending, false);
    assert.equal(stopped, 1);
    assert.equal(camera.isActive.value, false);
    assert.equal(camera.isStarting.value, false);
  } finally {
    if (original) Object.defineProperty(globalThis, "navigator", original);
    else delete globalThis.navigator;
  }
});
