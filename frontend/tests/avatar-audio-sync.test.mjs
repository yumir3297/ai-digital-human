import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  useAvatar,
  isAvatarAudioActive,
  resolveAvatarDisplayState,
} from "../src/composables/useAvatar.js";

const chatView = readFileSync(new URL("../src/views/tourist/ChatView.vue", import.meta.url), "utf8");
const mapView = readFileSync(new URL("../src/views/tourist/MapView.vue", import.meta.url), "utf8");

test("viseme_text with happy emotion keeps the emotion but does not simulate speech without real audio", () => {
  const avatar = useAvatar();
  const round = avatar.beginRound();
  assert.equal(avatar.handleAvatarEvent({ viseme_text: "mouth:欢迎游览", emotion: "happy" }, "modern", round), true);
  assert.equal(avatar.currentEmotion.value, "happy");
  assert.equal(avatar.currentState.value, "happy");
  assert.equal(avatar.currentViseme.value, "mouth:欢迎游览");
  assert.equal(isAvatarAudioActive({ playbackActive: false }), false);
  assert.equal(
    resolveAvatarDisplayState({
      avatarState: avatar.currentState.value,
      emotion: avatar.currentEmotion.value,
      audioActive: false,
    }),
    "happy",
    "emotion stays visible while the mouth remains closed",
  );
});

test("actual playback activity alone drives speaking and sync signals", () => {
  assert.equal(isAvatarAudioActive({ playbackActive: true }), true);
  assert.equal(isAvatarAudioActive({ playbackActive: false, isPlaying: true, activeAudioSegments: 2 }), false);
  assert.equal(isAvatarAudioActive({ playbackActive: false, mapNarrationActive: true, mouthAnalysisActive: true }), false);
});

test("avatar state never shows speaking without playback but preserves explicit emotions and map/replay speaking", () => {
  assert.equal(resolveAvatarDisplayState({ avatarState: "speaking", emotion: "neutral", audioActive: false }), "idle");
  assert.equal(resolveAvatarDisplayState({ avatarState: "speaking", emotion: "happy", audioActive: false }), "happy");
  assert.equal(resolveAvatarDisplayState({ avatarState: "happy", emotion: "happy", audioActive: false }), "happy");
  assert.equal(resolveAvatarDisplayState({ avatarState: "thinking", emotion: "neutral", audioActive: false }), "thinking");
  assert.equal(resolveAvatarDisplayState({ avatarState: "idle", emotion: "neutral", audioActive: true }), "speaking");
  assert.equal(resolveAvatarDisplayState({ avatarState: "happy", emotion: "happy", audioActive: true }), "happy");
  assert.equal(resolveAvatarDisplayState({ avatarState: "speaking", emotion: "happy", audioActive: true }), "speaking");
});

test("ChatView uses actual playback start for speaking, sync and avatar state and cancels replay on stop/safety hold", () => {
  assert.match(chatView, /isAvatarAudioActive/);
  assert.match(chatView, /const\s+avatarAudioActive\s*=\s*computed\(/);
  assert.match(chatView, /playbackActive\.value/);
  assert.match(chatView, /const\s+digitalHumanSpeaking\s*=\s*computed\(\(\)\s*=>\s*avatarAudioActive\.value\)/);
  assert.match(chatView, /const\s+digitalHumanSpeechSync\s*=\s*computed\(\(\)\s*=>\s*avatarAudioActive\.value\)/);
  assert.match(chatView, /resolveAvatarDisplayState\(/);
  assert.match(chatView, /function\s+stopAudioOutput\(\)\s*\{[\s\S]*chatReplay\.cancel\(\)/);
  assert.match(chatView, /watch\(\(\)\s*=>\s*guideSafety\.hold,[\s\S]*?stopAudioOutput\(\)/);
});

test("welcome audio pending requests are cancelled by safety hold/stop before enqueue", () => {
  assert.match(chatView, /function\s+cancelWelcomeAudio\(\)\s*\{[\s\S]*welcomeRequestToken \+= 1/);
  assert.match(chatView, /function\s+stopAudioOutput\(\)\s*\{[\s\S]*cancelWelcomeAudio\(\)/);
  assert.match(chatView, /const\s+audio\s*=\s*await\s+fetchWelcomeAudio\(\);[\s\S]*?guideSafety\.hold[\s\S]*?requestToken !== welcomeRequestToken[\s\S]*?avatar\.roundId\.value !== round[\s\S]*?audioPlayer\.enqueue\(/);
  assert.match(chatView, /onBeforeUnmount\(\(\)\s*=>\s*\{[\s\S]*?cancelWelcomeAudio\(\)/);
});

test("MapView shows playing only for live playback and keeps session progress monotonic", () => {
  const block = mapView.match(/const narrationIsPlaying = computed\(\(\) => Boolean\(([\s\S]*?)\)\);/);
  assert.ok(block, "narrationIsPlaying exists");
  assert.match(block[1], /audio\.playbackActive\.value/);
  assert.doesNotMatch(block[1], /audio\.isPlaying\.value/);
  assert.match(mapView, /function\s+updateNarrationProgress\([^)]*\)\s*\{[\s\S]*?Math\.max\(narrationProgress\.value,\s*bounded\)/);
  assert.match(mapView, /\(p\)\s*=>\s*updateNarrationProgress\(request,\s*playbackSession\.id,\s*p\)/);
});

test("a stale 600ms streaming idle timer cannot end a newer thinking round", () => {
  const timers = [];
  const avatar = useAvatar({
    setTimeout(fn, delay) {
      timers.push({ fn, delay, cleared: false });
      return timers.length;
    },
    clearTimeout(id) {
      if (timers[id - 1]) timers[id - 1].cleared = true;
    },
  });
  const first = avatar.beginRound();
  avatar.setState("thinking", first);
  avatar.scheduleIdle(600, first, { states: ["speaking", "thinking"] });

  const second = avatar.beginRound();
  avatar.setState("thinking", second);
  assert.equal(timers[0].cleared, true);
  timers[0].fn();
  assert.equal(avatar.roundId.value, second);
  assert.equal(avatar.currentState.value, "thinking");
});

test("round idle fallback waits out real audio and still idles the same round when silent", () => {
  const timers = [];
  const avatar = useAvatar({
    setTimeout(fn, delay) {
      timers.push({ fn, delay });
      return timers.length;
    },
    clearTimeout() {},
  });
  const round = avatar.beginRound();
  avatar.setState("thinking", round);
  let audioActive = true;
  avatar.scheduleIdle(600, round, {
    states: ["speaking", "thinking"],
    canIdle: () => !audioActive,
  });
  timers.at(-1).fn();
  assert.equal(avatar.currentState.value, "thinking");

  avatar.scheduleIdle(600, round, {
    states: ["speaking", "thinking"],
    canIdle: () => !audioActive,
  });
  audioActive = false;
  timers.at(-1).fn();
  assert.equal(avatar.currentState.value, "idle");
});
