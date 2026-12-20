import test from "node:test";
import assert from "node:assert/strict";

import { useAudioPlayer } from "../src/composables/useAudioPlayer.js";

function createAudioHarness() {
  const state = {
    context: null,
    starts: [],
    gains: [],
    nextResume: null,
  };

  class FakeAudioContext {
    constructor() {
      this.state = "running";
      this.currentTime = 0;
      this.destination = {};
      state.context = this;
    }

    createBuffer(channels, length, sampleRate) {
      const data = Array.from({ length: channels }, () => new Float32Array(length));
      return {
        numberOfChannels: channels,
        length,
        sampleRate,
        duration: length / sampleRate,
        getChannelData(channel) {
          return data[channel];
        },
      };
    }

    createGain() {
      const node = {
        gain: { value: 1 },
        connect() {},
        disconnect() {},
      };
      state.gains.push(node);
      return node;
    }

    createAnalyser() {
      return {
        fftSize: 0,
        smoothingTimeConstant: 0,
        connect() {},
        disconnect() {},
        getByteTimeDomainData() {},
      };
    }

    createBufferSource() {
      const source = {
        buffer: null,
        playbackRate: { value: 1 },
        startTime: null,
        stopped: false,
        ended: false,
        onended: null,
        connect() {},
        disconnect() {},
        start(time = 0) {
          source.startTime = time;
          state.starts.push(source);
        },
        stop() {
          source.stopped = true;
        },
        finish() {
          if (source.ended) return;
          source.ended = true;
          source.onended?.();
        },
      };
      return source;
    }

    resume() {
      const pending = state.nextResume || { mode: "success" };
      if (pending.mode === "reject") return Promise.reject(new Error("blocked"));
      if (pending.mode === "hang") return new Promise(() => {});
      this.state = "running";
      return Promise.resolve();
    }
  }

  state.FakeAudioContext = FakeAudioContext;
  return state;
}

const harness = createAudioHarness();
globalThis.window = { AudioContext: harness.FakeAudioContext };
globalThis.AudioContext = harness.FakeAudioContext;
globalThis.requestAnimationFrame = () => 1;
globalThis.cancelAnimationFrame = () => {};

function encodePcm(frames, value = 1000) {
  const bytes = new Uint8Array(frames * 2);
  const view = new DataView(bytes.buffer);
  for (let i = 0; i < frames; i++) view.setInt16(i * 2, value, true);
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return Buffer.from(bytes).toString("base64");
}

function flushMicrotasks() {
  return new Promise((resolve) => setTimeout(resolve, 0));
}

test("startPCMStream without any chunk is not shown as playing", () => {
  const player = useAudioPlayer();
  player.stop();
  const started = [];
  let ended = 0;

  assert.equal(player.startPCMStream(() => {}, () => { ended += 1; }, { onStarted: () => started.push("start") }), true);

  assert.equal(player.isPCMStreaming.value, true);
  assert.equal(player.isPlaying.value, false);
  assert.equal(player.mouthAnalysisActive.value, false);
  assert.deepEqual(started, []);
  assert.equal(ended, 0);
  player.stop();
});

test("PCM playback marks playing only after a source is scheduled on a running context", async () => {
  const player = useAudioPlayer();
  player.stop();
  const ctx = harness.context;
  ctx.state = "suspended";
  let resolveResume;
  harness.nextResume = { mode: "custom" };
  ctx.resume = () => new Promise((resolve) => {
    resolveResume = () => { ctx.state = "running"; resolve(); };
  });
  let starts = 0;
  let ended = 0;

  assert.equal(player.startPCMStream(() => {}, () => { ended += 1; }, {
    rate: 1.2,
    volume: 0.5,
    onStarted: () => { starts += 1; },
  }), true);
  assert.equal(player.feedPCMChunk(encodePcm(4800), 24000, 1, 16), true);

  assert.equal(player.isPlaying.value, false, "suspended context is not audible playback yet");
  assert.equal(player.mouthAnalysisActive.value, false);
  assert.equal(starts, 0);

  await flushMicrotasks();
  assert.equal(typeof resolveResume, "function");
  resolveResume();
  await flushMicrotasks();

  assert.equal(player.isPlaying.value, true);
  assert.equal(player.mouthAnalysisActive.value, true);
  assert.equal(starts, 1);
  assert.equal(harness.starts.at(-1).playbackRate.value, 1.2);
  assert.equal(harness.gains.some((node) => node.gain.value === 0.5), true);

  player.endPCMStream();
  harness.starts.at(-1).finish();
  assert.equal(ended, 1);
  assert.equal(player.isPlaying.value, false);
  player.stop();
  ctx.resume = harness.FakeAudioContext.prototype.resume;
});

test("suspended resume rejection falls back once and clears playing state", async () => {
  const player = useAudioPlayer();
  player.stop();
  const ctx = harness.context;
  ctx.resume = harness.FakeAudioContext.prototype.resume;
  ctx.state = "suspended";
  harness.nextResume = { mode: "reject" };
  let unavailable = 0;
  let starts = 0;

  player.startPCMStream(() => {}, () => {}, {
    onStarted: () => { starts += 1; },
    onUnavailable: () => { unavailable += 1; },
  });
  player.feedPCMChunk(encodePcm(2400), 24000, 1, 16);
  await flushMicrotasks();
  await flushMicrotasks();

  assert.equal(unavailable, 1);
  assert.equal(starts, 0);
  assert.equal(player.isPlaying.value, false);
  assert.equal(player.isPCMStreaming.value, false);
  assert.equal(player.mouthAnalysisActive.value, false);
  ctx.state = "running";
  harness.nextResume = null;
});

test("PCM completion waits for the last scheduled source onended instead of a timer estimate", () => {
  const player = useAudioPlayer();
  player.stop();
  const ctx = harness.context;
  ctx.state = "running";
  ctx.currentTime = 0;
  harness.starts.length = 0;
  let ended = 0;

  player.startPCMStream(() => {}, () => { ended += 1; });
  player.feedPCMChunk(encodePcm(12000), 24000, 1, 16);
  player.feedPCMChunk(encodePcm(12000), 24000, 1, 16);
  assert.equal(harness.starts.length, 2);

  player.endPCMStream();
  assert.equal(ended, 0);
  assert.equal(player.isPlaying.value, true, "endPCMStream must not finish before sources end");

  harness.starts[0].finish();
  assert.equal(ended, 0);
  assert.equal(player.isPlaying.value, true);
  assert.equal(player.isPCMStreaming.value, true);

  harness.starts[1].finish();
  assert.equal(ended, 1);
  assert.equal(player.isPlaying.value, false);
  assert.equal(player.isPCMStreaming.value, false);
  assert.equal(player.mouthAnalysisActive.value, false);
});

test("PCM chunks reschedule from currentTime after a network gap to avoid overlap", () => {
  const player = useAudioPlayer();
  player.stop();
  const ctx = harness.context;
  ctx.state = "running";
  ctx.currentTime = 0;
  harness.starts.length = 0;

  player.startPCMStream(() => {}, () => {});
  player.feedPCMChunk(encodePcm(12000), 24000, 1, 16); // 0.5s
  ctx.currentTime = 1.2;
  player.feedPCMChunk(encodePcm(12000), 24000, 1, 16); // arrives 0.7s late

  assert.equal(harness.starts[0].startTime, 0);
  assert.equal(harness.starts[1].startTime, 1.2);
  player.stop();
});

test("PCM callbacks from a stopped round are ignored", () => {
  const player = useAudioPlayer();
  player.stop();
  const ctx = harness.context;
  ctx.state = "running";
  ctx.currentTime = 0;
  harness.starts.length = 0;
  let oldEnded = 0;
  let oldProgress = 0;

  player.startPCMStream(() => { oldProgress += 1; }, () => { oldEnded += 1; });
  player.feedPCMChunk(encodePcm(4800), 24000, 1, 16);
  const oldSource = harness.starts.at(-1);
  player.stop();

  let newEnded = 0;
  player.startPCMStream(() => {}, () => { newEnded += 1; });
  player.feedPCMChunk(encodePcm(4800), 24000, 1, 16);
  oldSource.finish();
  oldSource.onended?.();

  assert.equal(oldEnded, 0);
  assert.equal(oldProgress, 0);
  assert.equal(newEnded, 0);
  assert.equal(player.isPlaying.value, true);
  assert.equal(player.isPCMStreaming.value, true);
  player.stop();
});
