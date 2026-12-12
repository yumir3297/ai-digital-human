<template>
  <div class="garden-control">
    <audio
      ref="audioRef"
      loop
      preload="none"
      class="garden-audio"
      @error="handleAudioError"
    ></audio>
    <button
      type="button"
      class="garden-toggle"
      :aria-pressed="optedIn"
      :disabled="blocked && !optedIn"
      @click="toggleAmbience"
    >
      <svg viewBox="0 0 20 20" width="15" height="15" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.5"><path d="M8 14V5l8-2v9M8 14a2.5 1.8 0 1 1-5 0 2.5 1.8 0 1 1 5 0Zm8-2a2.5 1.8 0 1 1-5 0 2.5 1.8 0 1 1 5 0Z" /></svg>
      <span>园林音乐</span>
      <small aria-hidden="true">{{ optedIn ? (blocked ? '暂歇' : '开') : '关' }}</small>
    </button>
    <p v-if="statusText" class="garden-status" role="status" aria-live="polite">{{ statusText }}</p>
  </div>

  <div v-if="showButterfly" class="garden-butterfly" aria-hidden="true">
    <svg viewBox="0 0 24 18" focusable="false">
      <g class="garden-butterfly__wings">
        <path d="M12 8C9.6 2.6 5.4.2 2.4 1.8-.2 3.2-0.4 8 2.2 10.6L8.6 17z" />
        <path d="M12 8C14.4 2.6 18.6.2 21.6 1.8 24.2 3.2 24.4 8 21.8 10.6L15.4 17z" />
      </g>
      <path class="garden-butterfly__body" d="M11.2 2.2h1.6l.5 12.2-1.3 1.6-1.3-1.6z" />
    </svg>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";

const ambienceSource = new URL("../../assets/courtyard/garden-ambience.mp3", import.meta.url).href;

const props = defineProps({
  blocked: { type: Boolean, default: false },
});

const audioRef = ref(null);
const optedIn = ref(false);
const pageHidden = ref(typeof document !== "undefined" && document.visibilityState === "hidden");
const statusText = ref("");

const showButterfly = computed(() => !props.blocked && !pageHidden.value);

function handleAudioError() {
  if (!optedIn.value) return;
  releaseAudio();
  optedIn.value = false;
  statusText.value = "环境音暂时无法播放，请稍后再试。";
}

function releaseAudio() {
  const audio = audioRef.value;
  if (!audio?.hasAttribute("src")) return;
  audio.pause();
  audio.removeAttribute("src");
  audio.load();
}

async function startAmbience() {
  const audio = audioRef.value;
  if (!audio || !optedIn.value || props.blocked || pageHidden.value) return;
  if (!audio.hasAttribute("src") || audio.error) audio.src = ambienceSource;
  try {
    await audio.play();
    if (optedIn.value && !props.blocked && !pageHidden.value) statusText.value = "";
  } catch (error) {
    if (!optedIn.value || props.blocked || pageHidden.value || error?.name === "AbortError") return;
    optedIn.value = false;
    releaseAudio();
    statusText.value = error?.name === "NotAllowedError"
      ? "浏览器未允许播放，请再次点击开启。"
      : "环境音暂时无法播放，请稍后再试。";
  }
}

function toggleAmbience() {
  if (optedIn.value) {
    optedIn.value = false;
    releaseAudio();
    statusText.value = "";
    return;
  }
  if (props.blocked) return;
  optedIn.value = true;
  statusText.value = "正在开启庭院环境音…";
  startAmbience();
}

function handleVisibilityChange() {
  pageHidden.value = document.visibilityState === "hidden";
}

watch(
  () => props.blocked,
  (isBlocked) => {
    if (isBlocked) {
      if (optedIn.value) {
        audioRef.value?.pause();
        statusText.value = "";
      }
      return;
    }
    if (optedIn.value && !pageHidden.value) startAmbience();
  },
);

watch(pageHidden, (hidden) => {
  if (hidden) {
    if (optedIn.value && !props.blocked) {
      audioRef.value?.pause();
      statusText.value = "页面切到后台，环境音已暂停。";
    }
    return;
  }
  if (optedIn.value && !props.blocked) startAmbience();
});

onMounted(() => {
  if (audioRef.value) audioRef.value.volume = 0.3;
  document.addEventListener("visibilitychange", handleVisibilityChange);
});

onBeforeUnmount(() => {
  document.removeEventListener("visibilitychange", handleVisibilityChange);
  releaseAudio();
});
</script>

<style scoped>
.garden-control {
  position: absolute;
  top: calc(clamp(66px, 8.5vh, 96px) + 84px);
  left: clamp(16px, 3vw, 44px);
  z-index: 5;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 4px;
  width: max-content;
  max-width: min(240px, 52vw);
  pointer-events: none;
}

.garden-audio {
  display: none;
}

.garden-toggle {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 44px;
  pointer-events: auto;
  appearance: none;
  margin: 0;
  padding: 6px 10px;
  border: 1px solid #ffffff3d;
  border-radius: 6px;
  background: #0b1710e8;
  color: #f4f8f0;
  font: inherit;
  font-size: 12px;
  line-height: 1.3;
  letter-spacing: 0.02em;
  text-align: left;
  cursor: pointer;
  box-shadow: 0 2px 10px #00000040;
}
.garden-toggle small { color: #d3dccc; font-size: 11px; }
.garden-toggle[aria-pressed="true"] { border-color: #b5cdb4; }

.garden-toggle:hover:not(:disabled) {
  background: #16281ceb;
  border-color: #ffffff66;
}

.garden-toggle:focus-visible {
  outline: 2px solid #f4f8f0;
  outline-offset: 2px;
}

.garden-toggle:disabled {
  cursor: default;
  opacity: 0.7;
}

.garden-status {
  pointer-events: none;
  margin: 0;
  padding: 4px 7px;
  border-radius: 5px;
  background: #0b1710d9;
  color: #eef4ea;
  font-size: 10.5px;
  line-height: 1.35;
}

.garden-butterfly {
  position: absolute;
  left: clamp(135px, 24vw, 31vw);
  top: 35%;
  z-index: 2;
  width: 20px;
  height: 15px;
  color: #ddbb81;
  filter: drop-shadow(0 1px 1px #2f2719);
  pointer-events: none;
  user-select: none;
  opacity: 0;
  animation: garden-butterfly-crossing 20s linear infinite;
  animation-delay: -13s;
}

.garden-butterfly svg {
  display: block;
  width: 100%;
  height: 100%;
  fill: currentColor;
  overflow: visible;
}

.garden-butterfly__wings {
  transform-origin: 12px 9px;
  animation: garden-butterfly-flap 0.22s ease-in-out infinite alternate;
}

.garden-butterfly__body {
  fill: currentColor;
}

@keyframes garden-butterfly-crossing {
  0%, 82% {
    opacity: 0;
    transform: translate3d(0, 0, 0) rotate(-6deg);
  }
  84% {
    opacity: 0.72;
    transform: translate3d(-10px, -4px, 0) rotate(-14deg);
  }
  87% {
    opacity: 0.8;
    transform: translate3d(-24px, -10px, 0) rotate(5deg);
  }
  91% {
    opacity: 0.74;
    transform: translate3d(-38px, -5px, 0) rotate(-8deg);
  }
  95% {
    opacity: 0.5;
    transform: translate3d(-52px, -12px, 0) rotate(4deg);
  }
  97%, 100% {
    opacity: 0;
    transform: translate3d(-62px, -9px, 0) rotate(-6deg);
  }
}

@keyframes garden-butterfly-flap {
  from { transform: scaleX(1); }
  to { transform: scaleX(0.38); }
}

@media (max-width: 720px) {
  .garden-control {
    top: 84px;
    left: 14px;
    max-width: 60vw;
  }
  .garden-butterfly { left: auto; right: -28px; top: 21%; width: 16px; height: 12px; }
}

@media (max-height: 520px) and (orientation: landscape) {
  .garden-control {
    top: 46px;
    left: 12px;
  }
  .garden-toggle {
    padding: 5px 8px;
    font-size: 11px;
  }
  .garden-butterfly {
    left: 35%;
    right: auto;
    top: 25%;
    width: 17px;
    height: 13px;
  }
}

@media (prefers-reduced-motion: reduce) {
  .garden-butterfly {
    display: none;
    animation: none;
  }
  .garden-butterfly__wings {
    animation: none;
  }
}
</style>
