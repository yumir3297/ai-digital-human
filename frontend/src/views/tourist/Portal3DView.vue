<template>
  <main class="portal-3d-page" :class="{ 'is-ready': sceneReady }">
    <!-- Graceful Non-WebGL Fallback -->
    <PortalFallback
      v-if="webglFailed"
      :brand-name="brandName"
      :brand-tagline="brandTagline"
      :primary-entry="primaryEntry"
      :tool-entries="toolEntries"
      :reason="fallbackReason"
      @enter="enterImmediate"
    />

    <!-- Full Immersive 3D World -->
    <template v-else>
      <PortalCanvas
        ref="canvasRef"
        :entries="allEntries"
        :focused-id="effectiveFocusedId"
        :short-intro="shortIntro"
        :reduced-motion="reducedMotion"
        @ready="onSceneReady"
        @error="onSceneError"
        @mode-change="onModeChange"
        @hover-landmark="onCanvasHover"
        @select-landmark="onLandmarkSelected"
        @update:markers="markers = $event"
      />

      <PortalOverlay
        :brand-name="brandName"
        :brand-tagline="brandTagline"
        :weather-caption="weatherCaption"
        :weather-color-label="weatherColorLabel"
        :scenic-color-hex="scenicColor.hex"
        :primary-entry="primaryEntry"
        :tool-entries="toolEntries"
        :all-entries="allEntries"
        :markers="markers"
        :focused-id="effectiveFocusedId"
        :mode="cameraMode"
        :audio-playing="audioState.playing"
        :audio-waiting-gesture="audioState.waitingGesture"
        @skip-intro="handleSkipIntro"
        @replay-intro="handleReplayIntro"
        @reset-view="handleResetView"
        @toggle-audio="handleToggleAudio"
        @focus="onOverlayFocus"
        @pin-click="onPinClick"
        @dock-tool-click="onDockToolClick"
        @enter="enterWithFlight"
      />

      <!-- Brief Initial Mist Loader (fades immediately on frame 1; navigation remains accessible) -->
      <transition name="loader-fade">
        <div v-if="!sceneReady" class="portal-loader" role="status" aria-live="polite">
          <div class="loader-inner">
            <p class="loader-title">{{ brandName }}</p>
            <p class="loader-sub">正在展开灵山晨曦画卷…</p>
            <div class="loader-quick">
              <button type="button" class="loader-skip" @click="enterImmediate(primaryEntry.id)">
                直接进入导览
              </button>
            </div>
          </div>
        </div>
      </transition>

      <!-- Warm Morning Mist Curtain during Stage-4 Landmark Entry Transition -->
      <div class="portal-transition-veil" :class="{ active: transitionActive }" aria-hidden="true"></div>
    </template>
  </main>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref } from "vue";
import { useRouter } from "vue-router";
import PortalCanvas from "../../components/portal3d/PortalCanvas.vue";
import PortalOverlay from "../../components/portal3d/PortalOverlay.vue";
import PortalFallback from "../../components/portal3d/PortalFallback.vue";
import { createOfflineStorage } from "../../offline/offline-storage.js";
import {
  markPortalVisited,
  readPortalSessionFlags,
  usePortalConfig,
} from "../../composables/portal3d/usePortalConfig.js";
import { createPortalAudioEngine } from "../../composables/portal3d/usePortalAudio.js";

const APP_VERSION = typeof __APP_VERSION__ !== "undefined" ? __APP_VERSION__ : "dev";

const router = useRouter();
const {
  brandName,
  brandTagline,
  primaryEntry,
  toolEntries,
  allEntries,
  scenicColor,
  weatherCaption,
  weatherColorLabel,
} = usePortalConfig();

const canvasRef = ref(null);
const sceneReady = ref(false);
const webglFailed = ref(false);
const fallbackReason = ref("");
const cameraMode = ref("intro");
const markers = ref([]);
const hoveredCanvasId = ref("");
const focusedOverlayId = ref("");
const transitionActive = ref(false);

const audioState = reactive({
  enabled: true,
  playing: false,
  waitingGesture: false,
});

const sessionFlags = readPortalSessionFlags();
const shortIntro = ref(sessionFlags.hasVisited);
const reducedMotion = ref(
  typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches === true,
);

let audioEngine = null;
let isEntering = false;
let mobilePreviewId = "";
let fallbackTimer = null;

const effectiveFocusedId = computed(() => focusedOverlayId.value || hoveredCanvasId.value || "");

function isCompactViewport() {
  return typeof window !== "undefined" && window.innerWidth < 768;
}

function resolveEntry(id) {
  return allEntries.value.find((entry) => entry.id === id) || primaryEntry.value;
}

function onSceneReady() {
  sceneReady.value = true;
  if (fallbackTimer) {
    window.clearTimeout(fallbackTimer);
    fallbackTimer = null;
  }
  markPortalVisited();
  if (sessionFlags.lastLandmarkId && allEntries.value.some((e) => e.id === sessionFlags.lastLandmarkId)) {
    focusedOverlayId.value = sessionFlags.lastLandmarkId;
  }
}

function onSceneError(message) {
  webglFailed.value = true;
  fallbackReason.value = message || "当前设备暂不支持三维渲染，已为您切换至快捷导览。";
}

function onModeChange(nextMode) {
  cameraMode.value = nextMode;
}

function onCanvasHover(id) {
  hoveredCanvasId.value = id;
}

function onOverlayFocus(id) {
  focusedOverlayId.value = id;
}

function handleSkipIntro() {
  canvasRef.value?.skipIntro();
  cameraMode.value = "interactive";
}

function handleReplayIntro() {
  focusedOverlayId.value = "";
  mobilePreviewId = "";
  canvasRef.value?.replayIntro();
}

function handleResetView() {
  focusedOverlayId.value = "";
  mobilePreviewId = "";
  canvasRef.value?.resetView();
}

function handleToggleAudio() {
  void audioEngine?.toggle();
}

function onLandmarkSelected(id) {
  if (isCompactViewport() && mobilePreviewId !== id) {
    mobilePreviewId = id;
    focusedOverlayId.value = id;
    return;
  }
  enterWithFlight(id);
}

function onPinClick(id) {
  if (isCompactViewport() && mobilePreviewId !== id) {
    mobilePreviewId = id;
    focusedOverlayId.value = id;
    return;
  }
  enterWithFlight(id);
}

function onDockToolClick(id) {
  if (isCompactViewport() && mobilePreviewId !== id) {
    mobilePreviewId = id;
    focusedOverlayId.value = id;
    return;
  }
  enterWithFlight(id);
}

async function navigateToEntry(entry) {
  markPortalVisited(entry.id);
  // Gracefully fade out entrance music and release WebGL context before target route mounts
  audioEngine?.dispose();
  audioEngine = null;
  canvasRef.value?.teardownBeforeNavigate();

  if (entry.externalHref) {
    try {
      const storage = createOfflineStorage({ appVersion: APP_VERSION });
      await storage.save({ returnTarget: "/tourist" });
    } catch {
      // Proceed even if storage is restricted.
    }
    window.location.assign(entry.externalHref);
    return;
  }
  router.push(entry.to);
}

function enterImmediate(id) {
  if (isEntering) return;
  isEntering = true;
  void navigateToEntry(resolveEntry(id));
}

function enterWithFlight(id) {
  if (isEntering) return;
  const entry = resolveEntry(id);
  if (!canvasRef.value || webglFailed.value || reducedMotion.value) {
    enterImmediate(entry.id);
    return;
  }
  isEntering = true;
  focusedOverlayId.value = entry.id;
  cameraMode.value = "entering";
  audioEngine?.pause({ fadeMs: 420 });

  window.setTimeout(() => {
    transitionActive.value = true;
  }, 480);

  canvasRef.value.flyToLandmark(entry.id, () => {
    transitionActive.value = true;
    window.setTimeout(() => {
      void navigateToEntry(entry);
    }, 160);
  });
}

function onKeydown(event) {
  if (event.key === "Escape") {
    if (cameraMode.value === "intro") {
      handleSkipIntro();
    } else {
      focusedOverlayId.value = "";
      mobilePreviewId = "";
    }
  }
}

onMounted(() => {
  window.addEventListener("keydown", onKeydown);
  audioEngine = createPortalAudioEngine({
    reducedMotion: reducedMotion.value,
    onStateChange(next) {
      audioState.enabled = next.enabled;
      audioState.playing = next.playing;
      audioState.waitingGesture = next.waitingGesture;
    },
  });
  audioEngine.start();

  fallbackTimer = window.setTimeout(() => {
    if (!sceneReady.value && !webglFailed.value) {
      onSceneError("三维画卷加载超时，已切换至快捷导览入口。");
    }
  }, 6000);
});

onBeforeUnmount(() => {
  window.removeEventListener("keydown", onKeydown);
  audioEngine?.dispose();
  audioEngine = null;
  if (fallbackTimer) {
    window.clearTimeout(fallbackTimer);
    fallbackTimer = null;
  }
});
</script>

<style scoped>
.portal-3d-page {
  position: relative;
  width: 100%;
  height: 100dvh;
  min-height: 100vh;
  overflow: hidden;
  background: linear-gradient(180deg, #86a6b2 0%, #d4ddd4 54%, #efe4cf 100%);
}

.portal-loader {
  position: absolute;
  inset: 0;
  z-index: 40;
  display: grid;
  place-items: center;
  background: radial-gradient(circle at 60% 35%, #f3e6ce 0%, #c8d7d1 55%, #7f9fa9 100%);
}

.loader-inner {
  text-align: center;
  color: #1c332b;
  padding: 24px;
}

.loader-title {
  margin: 0;
  font-family: "Guide Name Serif", "Noto Serif SC", "Songti SC", "STSong", serif;
  font-size: 28px;
  letter-spacing: 0.16em;
}

.loader-sub {
  margin: 8px 0 18px;
  font-size: 13px;
  letter-spacing: 0.14em;
  color: #3f574e;
}

.loader-skip {
  appearance: none;
  border: 1px solid rgba(29, 58, 48, 0.28);
  background: rgba(248, 244, 236, 0.86);
  color: #1d3a30;
  padding: 8px 18px;
  border-radius: 999px;
  font-size: 13px;
  letter-spacing: 0.08em;
  cursor: pointer;
}

.loader-fade-leave-active {
  transition: opacity 420ms ease;
  pointer-events: none;
}

.loader-fade-leave-to {
  opacity: 0;
}

.portal-transition-veil {
  position: absolute;
  inset: 0;
  z-index: 50;
  pointer-events: none;
  opacity: 0;
  background: radial-gradient(circle at 50% 45%, rgba(242, 245, 236, 0.96) 0%, rgba(224, 234, 226, 0.99) 100%);
  transition: opacity 380ms ease;
}

.portal-transition-veil.active {
  opacity: 1;
}
</style>
