import test from "node:test";
import assert from "node:assert/strict";
import { createChatReplayController } from "../src/utils/chatReplay.js";

function createFakePlayer() {
  let active = null;
  let sequence = 0;
  const player = {
    enqueueCalls: [],
    stopCalls: [],
    active() { return active; },
    claimPlayback(owner, onStopped) {
      if (active) {
        const replaced = active;
        active = null;
        replaced.onStopped?.("replaced");
      }
      const session = { id: ++sequence, owner, onStopped };
      active = session;
      return { id: session.id, owner: session.owner };
    },
    isCurrentPlaybackSession(id) {
      return id == null || active?.id === id;
    },
    stop(id = null, reason = "stopped") {
      if (id != null && active?.id !== id) return false;
      const stopped = active;
      active = null;
      player.stopCalls.push({ id, reason });
      stopped?.onStopped?.(reason);
      return true;
    },
    async enqueue(...args) {
      player.enqueueCalls.push(args);
      args[5]?.onPlaybackActiveChange?.(true);
      return true;
    },
    unlock() {},
  };
  return player;
}

function createDeferred() {
  let resolve;
  const promise = new Promise((done) => { resolve = done; });
  return { promise, resolve };
}

test("cancel invalidates a pending replay request and releases its claimed playback ownership", async () => {
  const player = createFakePlayer();
  const request = createDeferred();
  const controller = createChatReplayController({
    requestReplay: () => request.promise,
    audioPlayer: player,
    getSessionId: () => "session",
    getVoice: () => null,
    getRate: () => 1,
  });
  const message = { chatLogId: 1, content: "旧回答", completion: "complete" };

  const pending = controller.replay(message);
  assert.equal(message.replayLoading, true);
  assert.equal(player.active()?.owner, "chat-replay");

  assert.equal(controller.cancel(), true);
  assert.equal(message.replayLoading, false);
  assert.equal(message.replayPlaying, false);
  assert.equal(player.active(), null);
  assert.deepEqual(player.stopCalls.at(-1), { id: 1, reason: "cancelled" });

  request.resolve({ base64_audio: "late-audio", duration_ms: 800, available: true });
  assert.equal(await pending, false);
  assert.equal(player.enqueueCalls.length, 0);
  assert.equal(player.active(), null);
});

test("cancel stops an active replay without letting late playback callbacks update state", async () => {
  const player = createFakePlayer();
  const enqueue = createDeferred();
  player.enqueue = async (...args) => {
    player.enqueueCalls.push(args);
    args[5]?.onPlaybackActiveChange?.(true);
    await enqueue.promise;
    return true;
  };
  let ended = 0;
  const controller = createChatReplayController({
    requestReplay: async () => ({ base64_audio: "audio", duration_ms: 800, available: true }),
    audioPlayer: player,
    getSessionId: () => "session",
    getVoice: () => null,
    getRate: () => 1,
    onEnded: () => { ended += 1; },
  });
  const message = { chatLogId: 2, content: "正在播放", completion: "complete" };

  const pending = controller.replay(message);
  await Promise.resolve();
  await Promise.resolve();
  assert.equal(message.replayPlaying, true);
  assert.equal(player.active()?.owner, "chat-replay");

  assert.equal(controller.cancel(), true);
  assert.equal(message.replayPlaying, false);
  assert.equal(player.active(), null);
  assert.equal(ended, 0);
  enqueue.resolve();
  assert.equal(await pending, false);
  assert.equal(ended, 0);
});

test("starting a new replay clears the previous message loading state even when requests finish out of order", async () => {
  const player = createFakePlayer();
  const requests = [createDeferred(), createDeferred()];
  let call = 0;
  const controller = createChatReplayController({
    requestReplay: () => requests[call++].promise,
    audioPlayer: player,
    getSessionId: () => "session",
    getVoice: () => null,
    getRate: () => 1,
  });
  const firstMessage = { chatLogId: 11, content: "第一条", completion: "complete" };
  const secondMessage = { chatLogId: 12, content: "第二条", completion: "complete" };

  const first = controller.replay(firstMessage);
  assert.equal(firstMessage.replayLoading, true);
  const second = controller.replay(secondMessage);
  assert.equal(firstMessage.replayLoading, false, "replaced replay cannot stay stuck loading");
  assert.equal(firstMessage.replayPlaying, false);
  assert.equal(secondMessage.replayLoading, true);
  assert.equal(player.active()?.owner, "chat-replay");

  requests[1].resolve({ base64_audio: "new-audio", duration_ms: 800, available: true });
  assert.equal(await second, true);
  assert.equal(secondMessage.replayLoading, false);
  assert.equal(secondMessage.replayPlaying, true);

  requests[0].resolve({ base64_audio: "old-audio", duration_ms: 800, available: true });
  assert.equal(await first, false);
  assert.equal(player.enqueueCalls.length, 1);
  assert.equal(player.enqueueCalls[0][0], "new-audio");
  assert.equal(secondMessage.replayPlaying, true);
});

test("replay stays loading until real playback becomes active and follows pause/resume", async () => {
  const player = createFakePlayer();
  const enqueue = createDeferred();
  let playbackOptions;
  player.enqueue = async (...args) => {
    player.enqueueCalls.push(args);
    playbackOptions = args[5];
    await enqueue.promise;
    return true;
  };
  const controller = createChatReplayController({
    requestReplay: async () => ({ base64_audio: "audio", duration_ms: 800, available: true }),
    audioPlayer: player,
    getSessionId: () => "session",
    getVoice: () => null,
    getRate: () => 1,
  });
  const message = { chatLogId: 21, content: "等待播放", completion: "complete" };

  const pending = controller.replay(message);
  await Promise.resolve();
  await Promise.resolve();
  assert.equal(message.replayLoading, true, "fetched audio still waits for decode/onstart");
  assert.equal(message.replayPlaying, false, "replay must not mark playing before real playback starts");

  playbackOptions.onPlaybackActiveChange(true);
  assert.equal(message.replayLoading, false);
  assert.equal(message.replayPlaying, true);

  playbackOptions.onPlaybackActiveChange(false);
  assert.equal(message.replayPlaying, false, "suspend/pause clears playing state");
  playbackOptions.onPlaybackActiveChange(true);
  assert.equal(message.replayPlaying, true, "resume restores playing state");

  playbackOptions.onPlaybackActiveChange(false);
  player.enqueueCalls.at(-1)[2]();
  enqueue.resolve();
  await pending;
  assert.equal(message.replayPlaying, false);
  assert.equal(message.replayLoading, false);
});

test("a preempted replay request failing late cannot set replayError on the old message", async () => {
  const player = createFakePlayer();
  const request = createDeferred();
  request.promise = new Promise((resolve, reject) => {
    request.resolve = resolve;
    request.reject = reject;
  });
  const controller = createChatReplayController({
    requestReplay: () => request.promise,
    audioPlayer: player,
    getSessionId: () => "session",
    getVoice: () => null,
    getRate: () => 1,
  });
  const message = { chatLogId: 31, content: "被抢占", completion: "complete" };

  const pending = controller.replay(message);
  player.claimPlayback("map-narration");
  request.reject(new Error("late request failure"));

  assert.equal(await pending, false);
  assert.equal(message.replayError, "", "preempted request must not leave a late error");
  assert.equal(message.replayLoading, false);
  assert.equal(message.replayPlaying, false);
  assert.equal(player.enqueueCalls.length, 0);
});
