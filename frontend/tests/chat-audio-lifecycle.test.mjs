import test, { before, after, beforeEach } from "node:test";
import assert from "node:assert/strict";
import { createServer } from "vite";
import { createPinia, setActivePinia } from "pinia";

let vite;
let useChatStore;
let useAudioPlayer;
let originalFetch;
let audioHarness;

function createAudioHarness() {
  const state = {
    context: null,
    sources: [],
    decodeImpl: null,
    resumeImpl: null,
  };

  class FakeAudioContext {
    constructor() {
      this.state = "running";
      this.currentTime = 0;
      this.destination = {};
      state.context = this;
    }
    createAnalyser() {
      return { connect() {}, disconnect() {}, getByteTimeDomainData(data) { data.fill(128); } };
    }
    createGain() {
      return { gain: { value: 1 }, connect() {}, disconnect() {} };
    }
    createBuffer(channels, length, sampleRate) {
      return {
        numberOfChannels: channels,
        length,
        sampleRate,
        duration: length / sampleRate,
        getChannelData() { return new Float32Array(length); },
      };
    }
    createBufferSource() {
      const source = {
        playbackRate: { value: 1 },
        buffer: null,
        started: false,
        stopped: false,
        ended: false,
        onended: null,
        connect() {},
        disconnect() {},
        start() { source.started = true; },
        stop() { source.stopped = true; },
        finish() {
          if (source.ended) return;
          source.ended = true;
          source.onended?.();
        },
      };
      state.sources.push(source);
      return source;
    }
    resume() {
      if (state.resumeImpl) return state.resumeImpl(this);
      this.state = "running";
      return Promise.resolve();
    }
    decodeAudioData() {
      if (state.decodeImpl) return state.decodeImpl();
      return Promise.resolve({ duration: 0.1 });
    }
  }
  state.FakeAudioContext = FakeAudioContext;
  return state;
}

function encodePcm(frames, value = 1000) {
  const bytes = new Uint8Array(frames * 2);
  const view = new DataView(bytes.buffer);
  for (let i = 0; i < frames; i++) view.setInt16(i * 2, value, true);
  return Buffer.from(bytes).toString("base64");
}

function sseResponse(events) {
  return new Response(events, { headers: { "content-type": "text/event-stream" } });
}

function flush() {
  return new Promise((resolve) => setTimeout(resolve, 0));
}

before(async () => {
  audioHarness = createAudioHarness();
  globalThis.window = { AudioContext: audioHarness.FakeAudioContext };
  globalThis.AudioContext = audioHarness.FakeAudioContext;
  globalThis.requestAnimationFrame = () => 1;
  globalThis.cancelAnimationFrame = () => {};
  originalFetch = globalThis.fetch;
  vite = await createServer({
    configFile: false,
    cacheDir: "/private/tmp/guide-vite-chat-audio-lifecycle-tests",
    server: { middlewareMode: true },
    appType: "custom",
    logLevel: "silent",
  });
  ({ useChatStore } = await vite.ssrLoadModule("/src/stores/chat.js"));
  ({ useAudioPlayer } = await vite.ssrLoadModule("/src/composables/useAudioPlayer.js"));
});

beforeEach(() => {
  useAudioPlayer().stop();
  if (audioHarness.context) {
    audioHarness.context.state = "running";
    audioHarness.context.currentTime = 0;
  }
  audioHarness.sources.length = 0;
  audioHarness.decodeImpl = null;
  audioHarness.resumeImpl = null;
  setActivePinia(createPinia());
});

after(async () => {
  useAudioPlayer().stop();
  globalThis.fetch = originalFetch;
  await vite?.close();
});

test("PCM finished after SSE done still reports start/end to the originating request", async () => {
  globalThis.fetch = async () => sseResponse(
    'event: text\ndata: {"text":"讲解中","is_complete":true}\n\n'
    + `event: audio_chunk\ndata: {"base64":"${encodePcm(4800)}","sample_rate":24000,"channels":1,"bits":16}\n\n`
    + 'event: done\ndata: {"chat_log_id":1}\n\n',
  );
  const store = useChatStore();
  let starts = 0;
  let ends = 0;
  await store.sendMessage("问题", null, {
    onAudioStart: () => { starts += 1; },
    onAudioEnded: () => { ends += 1; },
  });

  assert.equal(store.streaming, false);
  assert.equal(starts, 1);
  assert.equal(ends, 0, "PCM is still scheduled after the SSE response completes");
  assert.equal(useAudioPlayer().isPCMStreaming.value, true);

  audioHarness.sources.at(-1).finish();
  assert.equal(ends, 1, "PCM onEnded must not be filtered out after controller cleanup");
  assert.equal(useAudioPlayer().isPCMStreaming.value, false);
  assert.equal(useAudioPlayer().isPlaying.value, false);
});

test("whole-answer audio starts only after decode schedules playback and finishes after SSE done", async () => {
  let resolveDecode;
  audioHarness.decodeImpl = () => new Promise((resolve) => {
    resolveDecode = () => resolve({ duration: 0.2 });
  });
  globalThis.fetch = async () => sseResponse(
    'event: text\ndata: {"text":"完整回答","is_complete":true}\n\n'
    + 'event: audio\ndata: {"base64":"QUJD","duration_ms":800,"text":"完整回答","provider":"bailian"}\n\n'
    + 'event: done\ndata: {"chat_log_id":9}\n\n',
  );
  const store = useChatStore();
  let starts = 0;
  let ends = 0;
  await store.sendMessage("问题", null, {
    onAudioStart: () => { starts += 1; },
    onAudioEnded: () => { ends += 1; },
  });

  assert.equal(starts, 0, "onAudioStart must wait for decode and scheduling");
  assert.equal(audioHarness.sources.length, 0);
  resolveDecode();
  await flush();
  await flush();

  const source = audioHarness.sources.at(-1);
  assert.equal(source.started, true);
  assert.equal(starts, 1);

  source.finish();
  await flush();
  assert.equal(ends, 1);
});

test("suspended PCM resume reports start after resume and end after SSE done", async () => {
  const player = useAudioPlayer();
  const ctx = audioHarness.context;
  let resumeState = "pending";
  let resolveResume;
  ctx.state = "suspended";
  audioHarness.resumeImpl = () => new Promise((resolve, reject) => {
    resolveResume = (ok) => {
      if (ok) {
        resumeState = "resolved";
        ctx.state = "running";
        resolve();
      } else {
        resumeState = "rejected";
        ctx.state = "suspended";
        reject(new Error("blocked"));
      }
    };
  });
  globalThis.fetch = async () => sseResponse(
    'event: text\ndata: {"text":"挂起讲解","is_complete":true}\n\n'
    + `event: audio_chunk\ndata: {"base64":"${encodePcm(2400)}","sample_rate":24000,"channels":1,"bits":16}\n\n`
    + 'event: done\ndata: {"chat_log_id":2}\n\n',
  );
  const store = useChatStore();
  let starts = 0;
  let ends = 0;
  await store.sendMessage("问题", null, {
    onAudioStart: () => { starts += 1; },
    onAudioEnded: () => { ends += 1; },
  });

  assert.equal(resumeState, "pending");
  assert.equal(starts, 0);
  assert.equal(ends, 0);
  assert.equal(player.isPlaying.value, false);
  assert.equal(store.streaming, false);

  resolveResume(true);
  await flush();
  await flush();
  assert.equal(starts, 1);
  assert.equal(player.isPlaying.value, true);
  assert.equal(player.mouthAnalysisActive.value, true);

  audioHarness.sources.at(-1).finish();
  assert.equal(ends, 1);
  assert.equal(player.isPlaying.value, false);
});

test("old PCM callbacks after a newer request cannot update or end the new round", async () => {
  let call = 0;
  globalThis.fetch = async () => {
    call += 1;
    if (call === 1) {
      return sseResponse(
        'event: text\ndata: {"text":"旧回答","is_complete":true}\n\n'
        + `event: audio_chunk\ndata: {"base64":"${encodePcm(2400)}","sample_rate":24000,"channels":1,"bits":16}\n\n`
        + 'event: done\ndata: {"chat_log_id":1}\n\n',
      );
    }
    return sseResponse(
      'event: text\ndata: {"text":"新回答","is_complete":true}\n\nevent: done\ndata: {"chat_log_id":2}\n\n',
    );
  };
  const store = useChatStore();
  let oldStarts = 0;
  let oldEnds = 0;
  await store.sendMessage("旧问题", null, {
    onAudioStart: () => { oldStarts += 1; },
    onAudioEnded: () => { oldEnds += 1; },
  });
  const oldSource = audioHarness.sources.at(-1);
  assert.equal(oldStarts, 1);

  await store.sendMessage("新问题");
  oldSource.finish();
  await flush();

  assert.equal(oldEnds, 0);
  assert.equal(store.messages.at(-1).content, "新回答");
  assert.equal(store.errorMessage, "");
  assert.equal(useAudioPlayer().isPCMStreaming.value, false);
});
