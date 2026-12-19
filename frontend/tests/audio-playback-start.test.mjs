import test from "node:test";
import assert from "node:assert/strict";

let decodeDeferred = null;
let sources = [];
let utterances = [];
let context = null;

class FakeAudioContext {
  constructor() {
    this.state = "running";
    this.currentTime = 0;
    this.destination = {};
    context = this;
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
      onended: null,
      connect() {},
      disconnect() {},
      start() { source.started = true; },
      stop() { source.stopped = true; source.onended?.(); },
      finish() {
        if (source.stopped) return;
        source.stopped = true;
        source.onended?.();
      },
    };
    sources.push(source);
    return source;
  }
  decodeAudioData() {
    if (decodeDeferred) return decodeDeferred.promise;
    return Promise.resolve({ duration: 0.2 });
  }
  resume() {
    this.state = "running";
    return Promise.resolve();
  }
}

const speechSynthesis = {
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
    this.onend = null;
    this.onerror = null;
    this.onboundary = null;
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

test.beforeEach(() => {
  player.stop();
  sources = [];
  utterances = [];
  decodeDeferred = null;
  if (context) context.state = "running";
});

test("decoded audio is not active before source start, including map narration waiting on decode", async () => {
  const session = player.claimPlayback("map-narration");
  let resolveDecode;
  decodeDeferred = { promise: new Promise((resolve) => { resolveDecode = resolve; }) };
  const pending = player.enqueue("AA==", 1000, null, "", null, { sessionId: session.id });

  assert.equal(player.isPlaying.value, true, "queue is active while decoding");
  assert.equal(player.playbackActive.value, false, "claim, enqueue and pending decode are not playback");
  assert.equal(sources.length, 0);

  resolveDecode({ duration: 1 });
  await flush();
  assert.equal(sources.length, 1);
  assert.equal(sources[0].started, true);
  assert.equal(player.playbackActive.value, true, "playback starts with the scheduled source");

  sources[0].finish();
  await pending;
  assert.equal(player.playbackActive.value, false);
});

test("browser speech becomes active only on utterance onstart and clears on end or stop", async () => {
  const pending = player.enqueue("", 1000, null, "浏览器朗读", null, { allowBrowserSpeech: true });
  await flush();

  assert.equal(utterances.length, 1);
  assert.equal(player.isPlaying.value, true);
  assert.equal(player.playbackActive.value, false, "speech queued before onstart is still preparing");
  const utterance = utterances.at(-1);

  utterance.onstart();
  assert.equal(player.playbackActive.value, true, "utterance onstart is the actual playback start");
  utterance.onend();
  await pending;
  assert.equal(player.playbackActive.value, false);

  const second = player.enqueue("", 1000, null, "再次朗读", null, { allowBrowserSpeech: true });
  await flush();
  const secondUtterance = utterances.at(-1);
  assert.equal(player.playbackActive.value, false);
  secondUtterance.onstart();
  assert.equal(player.playbackActive.value, true);
  player.stop();
  await second;
  assert.equal(player.playbackActive.value, false, "stop clears active playback even before onend");
});

test("PCM becomes active only after a decoded chunk is scheduled on a running context", () => {
  assert.equal(player.startPCMStream(null, null), true);
  assert.equal(player.playbackActive.value, false);
  const chunk = Buffer.alloc(2400).toString("base64");
  assert.equal(player.feedPCMChunk(chunk, 24000, 1, 16), true);
  assert.equal(player.playbackActive.value, true);
  player.stop();
  assert.equal(player.playbackActive.value, false);
});
