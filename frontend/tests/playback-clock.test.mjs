import test from "node:test";
import assert from "node:assert/strict";

let context = null;
let sources = [];
let utterances = [];

class FakeAudioContext {
  constructor() {
    this.state = "running";
    this.currentTime = 0;
    this.destination = {};
    this.listeners = new Map();
    context = this;
  }
  addEventListener(type, listener) {
    if (!this.listeners.has(type)) this.listeners.set(type, new Set());
    this.listeners.get(type).add(listener);
  }
  removeEventListener(type, listener) {
    this.listeners.get(type)?.delete(listener);
  }
  setState(state) {
    this.state = state;
    for (const listener of [...(this.listeners.get("statechange") || [])]) listener();
  }
  createAnalyser() {
    return { connect() {}, disconnect() {}, getByteTimeDomainData(data) { data?.fill(128); } };
  }
  createGain() {
    return { gain: { value: 1 }, connect() {}, disconnect() {} };
  }
  createBuffer(channels, length, sampleRate) {
    const data = Array.from({ length: channels }, () => new Float32Array(length));
    return {
      numberOfChannels: channels,
      length,
      sampleRate,
      duration: length / sampleRate,
      getChannelData(channel) { return data[channel]; },
    };
  }
  createBufferSource() {
    const source = {
      playbackRate: { value: 1 },
      buffer: null,
      started: false,
      stopped: false,
      startTime: null,
      onended: null,
      connect() {},
      disconnect() {},
      start(time = 0) {
        source.startTime = time;
        source.started = true;
        sources.push(source);
      },
      stop() {
        source.stopped = true;
        source.onended?.();
      },
      finish() {
        if (source.stopped) return;
        source.stopped = true;
        source.onended?.();
      },
    };
    return source;
  }
  decodeAudioData() {
    return Promise.resolve({ duration: 0.2 });
  }
  resume() {
    this.state = "running";
    return Promise.resolve();
  }
}

const speechSynthesis = {
  paused: false,
  getVoices: () => [{ lang: "zh-CN" }],
  speak(utterance) { utterances.push(utterance); },
  cancel() {},
  addEventListener() {},
  removeEventListener() {},
};

class FakeUtterance {
  constructor(text) {
    this.text = text;
    this.onstart = null;
    this.onpause = null;
    this.onresume = null;
    this.onboundary = null;
    this.onend = null;
    this.onerror = null;
  }
}

globalThis.window = { AudioContext: FakeAudioContext, speechSynthesis };
globalThis.AudioContext = FakeAudioContext;
globalThis.SpeechSynthesisUtterance = FakeUtterance;
globalThis.requestAnimationFrame = () => 1;
globalThis.cancelAnimationFrame = () => {};

const { useAudioPlayer } = await import("../src/composables/useAudioPlayer.js");
const player = useAudioPlayer();

function flush() {
  return new Promise((resolve) => setTimeout(resolve, 0));
}

function encodePcm(frames, value = 1000) {
  const bytes = new Uint8Array(frames * 2);
  const view = new DataView(bytes.buffer);
  for (let i = 0; i < frames; i++) view.setInt16(i * 2, value, true);
  return Buffer.from(bytes).toString("base64");
}

function installFakeIntervals() {
  const originalSetInterval = globalThis.setInterval;
  const originalClearInterval = globalThis.clearInterval;
  const timers = [];
  let nextId = 1;
  globalThis.setInterval = (fn) => {
    const timer = { id: nextId++, fn, cleared: false };
    timers.push(timer);
    return timer.id;
  };
  globalThis.clearInterval = (id) => {
    const timer = timers.find((item) => item.id === id);
    if (timer) timer.cleared = true;
  };
  return {
    active() {
      const timer = [...timers].reverse().find((item) => !item.cleared);
      assert.ok(timer, "expected an active interval");
      return timer;
    },
    restore() {
      globalThis.setInterval = originalSetInterval;
      globalThis.clearInterval = originalClearInterval;
    },
  };
}

test.beforeEach(() => {
  player.stop();
  sources = [];
  utterances = [];
  speechSynthesis.paused = false;
  if (context) {
    context.state = "running";
    context.currentTime = 0;
  }
});

test("AudioBuffer playbackActive follows context suspend/resume and progress never regresses", async () => {
  const intervals = installFakeIntervals();
  try {
    const reports = [];
    const pending = player.enqueue("AA==", 1000, null, "", (...args) => reports.push(args), { rate: 1 });
    await flush();
    const source = sources.at(-1);
    const timer = intervals.active();
    assert.equal(player.playbackActive.value, true);

    context.currentTime = 0.05;
    timer.fn();
    const firstElapsed = reports.at(-1)[1];
    assert.ok(Math.abs(firstElapsed - 50) < 1);

    context.setState("suspended");
    assert.equal(player.playbackActive.value, false, "suspended context is not playing");
    context.currentTime = 0.1;
    timer.fn();
    assert.equal(reports.at(-1)[1], firstElapsed, "progress must pause while context is suspended");

    context.setState("running");
    assert.equal(player.playbackActive.value, true, "resume restores active playback");
    timer.fn();
    assert.ok(reports.at(-1)[1] >= firstElapsed);
    assert.ok(Math.abs(reports.at(-1)[1] - 100) < 1);

    source.finish();
    await pending;
    assert.equal(player.playbackActive.value, false);
    assert.equal(reports.at(-1)[0], 1);
  } finally {
    player.stop();
    intervals.restore();
  }
});

test("PCM playbackActive tracks suspend/resume and pauses its progress clock", () => {
  const intervals = installFakeIntervals();
  try {
    const reports = [];
    player.startPCMStream((...args) => reports.push(args), () => {}, null, { rate: 1 });
    player.feedPCMChunk(encodePcm(12000), 24000, 1, 16); // 0.5s
    const timer = intervals.active();
    assert.equal(player.playbackActive.value, true);

    context.currentTime = 0.1;
    timer.fn();
    const beforeSuspend = reports.at(-1);
    assert.ok(Math.abs(beforeSuspend[1] - 100) < 1);

    context.setState("suspended");
    assert.equal(player.playbackActive.value, false);
    context.currentTime = 0.2;
    timer.fn();
    assert.deepEqual(reports.at(-1), beforeSuspend, "suspended PCM clock must not advance");

    context.setState("running");
    assert.equal(player.playbackActive.value, true);
    context.currentTime = 0.25;
    timer.fn();
    assert.ok(reports.at(-1)[1] >= beforeSuspend[1]);
    assert.ok(Math.abs(reports.at(-1)[1] - 250) < 1);
  } finally {
    player.stop();
    intervals.restore();
  }
});

test("PCM gaps and future-scheduled chunks are inactive and elapsed never moves backward", () => {
  const intervals = installFakeIntervals();
  try {
    const reports = [];
    let ended = 0;
    player.startPCMStream((...args) => reports.push(args), () => { ended += 1; }, null, {
      rate: 1,
      adaptive: true,
    });
    player.feedPCMChunk(encodePcm(12000), 24000, 1, 16); // 0.5s at t=0
    const timer = intervals.active();
    const first = sources.at(-1);
    assert.equal(player.playbackActive.value, true);

    context.currentTime = 0.25;
    timer.fn();
    const played = reports.at(-1)[1];
    assert.ok(Math.abs(played - 250) < 1);

    context.currentTime = 0.5;
    first.finish();
    assert.equal(player.playbackActive.value, false, "after the chunk ends and before the next starts it is silent");
    timer.fn();
    const afterChunk = reports.at(-1)[1];
    assert.ok(afterChunk >= played);

    context.currentTime = 0.7;
    player.feedPCMChunk(encodePcm(12000), 24000, 1, 16);
    const second = sources.at(-1);
    assert.ok(Math.abs(second.startTime - 0.78) < 0.000001, "adaptive buffering schedules the next chunk in the future");
    assert.equal(player.playbackActive.value, false, "future-scheduled chunk is not active yet");

    timer.fn();
    assert.ok(reports.at(-1)[1] >= afterChunk, "elapsed must not go backward after scheduling the gap");
    assert.equal(reports.at(-1)[0] >= 0, true);

    context.currentTime = 0.78;
    timer.fn();
    assert.equal(player.playbackActive.value, true);
    context.currentTime = 0.9;
    timer.fn();
    assert.ok(reports.at(-1)[1] >= afterChunk);
    assert.ok(Math.abs(reports.at(-1)[1] - 620) < 2, `elapsed=${reports.at(-1)[1]}`);
    assert.equal(ended, 0);
  } finally {
    player.stop();
    intervals.restore();
  }
});

test("browser fallback playbackActive follows pause/resume and progress is monotonic", async () => {
  const originalNow = Date.now;
  let now = 1000;
  Date.now = () => now;
  const intervals = installFakeIntervals();
  try {
    const reports = [];
    const pending = player.enqueue("", 1000, null, "测试语音", (...args) => reports.push(args), {
      allowBrowserSpeech: true,
      rate: 1,
    });
    await flush();
    const utterance = utterances.at(-1);
    assert.ok(utterance);
    utterance.onstart();
    assert.equal(player.playbackActive.value, true);
    assert.deepEqual(reports.at(-1).slice(0, 3), [0, 0, 1000]);
    const timer = intervals.active();

    now += 200;
    timer.fn();
    assert.equal(reports.at(-1)[1], 200);
    const progressBeforeBoundary = reports.at(-1)[0];
    utterance.onboundary({ charIndex: 0 });
    assert.equal(reports.at(-1)[0], progressBeforeBoundary, "late boundary cannot rewind progress");
    assert.equal(reports.at(-1)[1], 200);

    speechSynthesis.paused = true;
    utterance.onpause();
    assert.equal(player.playbackActive.value, false);
    now += 500;
    timer.fn();
    assert.equal(reports.at(-1)[1], 200, "paused speech clock does not advance");
    assert.equal(player.playbackActive.value, false);

    speechSynthesis.paused = false;
    utterance.onresume();
    assert.equal(player.playbackActive.value, true);
    const resumedTimer = intervals.active();
    now += 100;
    resumedTimer.fn();
    assert.equal(reports.at(-1)[1], 300, "resumed speech continues from paused elapsed");
    assert.ok(reports.at(-1)[0] >= progressBeforeBoundary);

    utterance.onend();
    await pending;
    assert.equal(player.playbackActive.value, false);
    assert.equal(reports.at(-1)[0], 1);
    assert.equal(reports.at(-1)[1], 1000);
  } finally {
    player.stop();
    intervals.restore();
    Date.now = originalNow;
  }
});
