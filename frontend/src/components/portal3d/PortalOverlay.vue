<template>
  <div class="portal-overlay" :class="{ 'is-intro': mode === 'intro', 'is-entering': mode === 'entering' }">
    <!-- Top Editorial Bar -->
    <header class="portal-topbar">
      <!-- Monumental Flagship Work Title Masthead -->
      <div class="hero-masthead" aria-label="作品名称与导览主题">
        <span class="masthead-rail" aria-hidden="true">
          <i class="masthead-diamond"></i>
          <i class="masthead-line"></i>
        </span>

        <div class="masthead-body">
          <div class="masthead-eyebrow">
            <GuideIcon name="landmark" class="eyebrow-icon" />
            <span>无锡灵山胜境</span>
            <i class="eyebrow-dot" aria-hidden="true"></i>
            <span class="eyebrow-tag">3D 沉浸导览</span>
          </div>

          <div class="masthead-title-row">
            <h1 class="masthead-title" :data-text="brandName">{{ brandName }}</h1>
            <span class="masthead-seal" aria-hidden="true">灵山</span>
          </div>

          <p class="masthead-subtitle">{{ brandTagline }}</p>
        </div>
      </div>

      <!-- Unified Smoked-Jade & Champagne-Gold Utility Pill -->
      <div class="portal-header-actions">
        <button
          type="button"
          class="music-toggle"
          :aria-label="audioPlaying ? '关闭入场雅乐' : '开启入场雅乐'"
          :aria-pressed="audioPlaying"
          :title="audioPlaying ? '关闭入场雅乐' : audioWaitingGesture ? '点击开启东方入场雅乐' : '开启入场雅乐'"
          @click="$emit('toggle-audio')"
        >
          <svg viewBox="0 0 20 20" width="16" height="16" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.55" stroke-linecap="round">
            <path d="M8 14V5l8-2v9M8 14a2.5 1.8 0 1 1-5 0 2.5 1.8 0 1 1 5 0Zm8-2a2.5 1.8 0 1 1-5 0 2.5 1.8 0 1 1 5 0Z" />
            <path v-if="!audioPlaying" d="m3 3 14 14" />
          </svg>
          <span class="music-label">{{ audioPlaying ? '雅乐' : '静音' }}</span>
        </button>

        <span v-if="weatherCaption" class="header-sep" aria-hidden="true"></span>
        <div v-if="weatherCaption" class="header-weather" :title="weatherColorLabel || undefined">
          <i class="weather-dot" :style="{ background: scenicColorHex }" aria-hidden="true"></i>
          <span>{{ weatherCaption }}</span>
          <span v-if="weatherColorLabel" class="weather-extra">· {{ weatherColorLabel }}</span>
        </div>

        <span class="header-sep" aria-hidden="true"></span>
        <button
          v-if="mode === 'intro'"
          type="button"
          class="header-action-btn"
          @click="$emit('skip-intro')"
        >
          跳过开场
        </button>
        <template v-else-if="mode === 'interactive'">
          <button
            type="button"
            class="header-action-btn"
            title="重置全景视角"
            @click="$emit('reset-view')"
          >
            全景复位
          </button>
          <button
            type="button"
            class="header-action-btn header-action-btn--desktop"
            title="重播开场入境镜头"
            @click="$emit('replay-intro')"
          >
            重播入境
          </button>
        </template>
      </div>
    </header>

    <!-- 3D Projected Spatial Landmark Pins -->
    <nav class="spatial-pins-layer" aria-label="灵山三维地标导览入口">
      <button
        v-for="pin in renderedPins"
        :key="pin.id"
        type="button"
        class="spatial-pin"
        :class="{
          'is-primary': pin.isPrimary,
          'is-offline': pin.isOfflineGame,
          'is-focused': focusedId === pin.id,
          'is-dimmed': focusedId && focusedId !== pin.id,
        }"
        :style="pin.style"
        :aria-label="`${pin.landmarkName} · ${pin.title}`"
        @mouseenter="$emit('focus', pin.id)"
        @mouseleave="$emit('focus', '')"
        @focus="$emit('focus', pin.id)"
        @blur="$emit('focus', '')"
        @click="$emit('pin-click', pin.id)"
      >
        <span class="pin-card">
          <span class="pin-landmark">{{ pin.landmarkName }}</span>
          <span class="pin-sep" aria-hidden="true">·</span>
          <span class="pin-module">{{ pin.title }}</span>
        </span>
        <span class="pin-stem" aria-hidden="true"></span>
        <span class="pin-anchor" aria-hidden="true"></span>
      </button>
    </nav>

    <!-- Luxury Smoked-Jade Glass Focus Card (Compact, High-Contrast, Non-Intrusive) -->
    <transition name="card-fade">
      <aside
        v-if="activeEntry && mode !== 'entering'"
        class="focus-brief"
        :class="{ 'is-offline': activeEntry.isOfflineGame }"
        aria-live="polite"
      >
        <div class="focus-brief-top">
          <div class="focus-title-group">
            <span class="focus-kicker">{{ activeEntry.landmarkSub }}</span>
            <h2 class="focus-title">{{ activeEntry.landmarkName }}</h2>
          </div>
          <div class="focus-top-right">
            <span class="focus-badge" :class="{ 'focus-badge--offline': activeEntry.isOfflineGame }">
              {{ activeEntry.title }}
            </span>
            <button
              type="button"
              class="focus-dismiss"
              aria-label="关闭地标简介"
              @click="$emit('focus', '')"
            >
              <GuideIcon name="close" class="dismiss-icon" />
            </button>
          </div>
        </div>

        <div class="focus-brief-bottom">
          <p class="focus-desc">{{ activeEntry.description }}</p>
          <button
            type="button"
            class="focus-enter-btn"
            @click="$emit('enter', activeEntry.id)"
          >
            <span>{{ activeEntry.actionLabel }}</span>
            <span class="enter-arrow" aria-hidden="true">→</span>
          </button>
        </div>
      </aside>
    </transition>

    <!-- Luxury Floating Smoked-Jade & Champagne-Gold Bottom Console -->
    <footer class="portal-dock-wrap" :class="{ 'has-focus-brief': Boolean(activeEntry) }">
      <p class="scene-cue" aria-hidden="true">
        <span class="cue-desktop">拖拽环视山水 · 点击地标或下方控制台开启导览 · 艺术示意非测绘地图</span>
        <span class="cue-mobile">滑动环视灵山 · 点选地标进入导览</span>
      </p>

      <div class="portal-dock" role="navigation" aria-label="核心功能入口">
        <!-- Secondary Sculpted Module Medallions -->
        <div class="dock-tools">
          <button
            v-for="tool in toolEntries"
            :key="tool.id"
            type="button"
            class="dock-tool-btn"
            :class="{ 'is-focused': focusedId === tool.id, 'is-offline': tool.isOfflineGame }"
            @mouseenter="$emit('focus', tool.id)"
            @mouseleave="$emit('focus', '')"
            @focus="$emit('focus', tool.id)"
            @click="$emit('dock-tool-click', tool.id)"
          >
            <span class="tool-medallion" aria-hidden="true">
              <GuideIcon :name="tool.icon" class="dock-icon" />
            </span>
            <span class="dock-tool-copy">
              <strong>{{ tool.title }}</strong>
              <small>{{ tool.landmarkName }}</small>
            </span>
          </button>
        </div>

        <span class="dock-gold-divider" aria-hidden="true"></span>

        <!-- Signature Brushed Champagne-Gold Flagship CTA -->
        <button
          type="button"
          class="dock-primary"
          :class="{ 'is-focused': focusedId === primaryEntry.id }"
          @mouseenter="$emit('focus', primaryEntry.id)"
          @mouseleave="$emit('focus', '')"
          @focus="$emit('focus', primaryEntry.id)"
          @click="$emit('enter', primaryEntry.id)"
        >
          <span class="primary-emblem" aria-hidden="true">
            <GuideIcon :name="primaryEntry.icon" class="dock-icon" />
          </span>
          <span class="dock-primary-text">
            <strong>{{ primaryEntry.ctaTitle }}</strong>
            <small>灵山大佛 · 实时语音伴游</small>
          </span>
          <span class="dock-go" aria-hidden="true">
            <span>开启导览</span>
            <span class="dock-go-arrow">→</span>
          </span>
        </button>
      </div>
    </footer>
  </div>
</template>

<script setup>
import { computed } from "vue";
import GuideIcon from "../GuideIcon.vue";

const props = defineProps({
  brandName: { type: String, required: true },
  brandTagline: { type: String, required: true },
  weatherCaption: { type: String, default: "" },
  weatherColorLabel: { type: String, default: "" },
  scenicColorHex: { type: String, default: "#2d5a4b" },
  primaryEntry: { type: Object, required: true },
  toolEntries: { type: Array, required: true },
  allEntries: { type: Array, required: true },
  markers: { type: Array, default: () => [] },
  focusedId: { type: String, default: "" },
  mode: { type: String, default: "intro" },
  audioPlaying: { type: Boolean, default: false },
  audioWaitingGesture: { type: Boolean, default: false },
});

defineEmits([
  "skip-intro",
  "replay-intro",
  "reset-view",
  "toggle-audio",
  "focus",
  "pin-click",
  "dock-tool-click",
  "enter",
]);

const entryMap = computed(() => new Map(props.allEntries.map((item) => [item.id, item])));

const activeEntry = computed(() => (props.focusedId ? entryMap.value.get(props.focusedId) || null : null));

const renderedPins = computed(() => {
  return props.markers
    .filter((m) => m.visible && entryMap.value.has(m.id))
    .map((m) => {
      const entry = entryMap.value.get(m.id);
      return {
        ...entry,
        style: {
          transform: `translate3d(${m.x}px, ${m.y}px, 0)`,
          zIndex: props.focusedId === m.id ? 26 : entry.isPrimary ? 22 : 16,
        },
      };
    });
});
</script>

<style scoped>
.portal-overlay {
  --portal-display-font: "Guide Name Serif", "Noto Serif SC", "Source Han Serif SC", "Songti SC", "STSong", serif;
  --jade-glass: linear-gradient(155deg, rgba(16, 34, 26, 0.84) 0%, rgba(10, 22, 17, 0.9) 100%);
  --jade-glass-soft: linear-gradient(125deg, rgba(18, 37, 29, 0.84) 0%, rgba(11, 24, 18, 0.72) 100%);
  --gold-border: rgba(232, 200, 132, 0.3);
  --gold-border-strong: rgba(242, 212, 146, 0.62);
  --gold-foil: linear-gradient(135deg, #f8eac6 0%, #e4c175 52%, #cda04c 100%);
  --gold-text: #f3dca4;
  position: absolute;
  inset: 0;
  pointer-events: none;
  z-index: 10;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  font-family: "PingFang SC", "Microsoft YaHei UI", "Microsoft YaHei", "Noto Sans SC", system-ui, sans-serif;
  color: #f4f6ef;
  transition: opacity 420ms ease;
}

.portal-overlay.is-entering {
  opacity: 0;
}

/* ==================== Top Editorial Bar ==================== */
.portal-topbar {
  position: relative;
  z-index: 30;
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  padding: max(18px, env(safe-area-inset-top)) clamp(18px, 2.6vw, 34px) 0;
}

/* Monumental Flagship Work Masthead */
.hero-masthead {
  position: relative;
  isolation: isolate;
  display: flex;
  align-items: stretch;
  gap: 13px;
  pointer-events: auto;
}

/* Wide seamless radial atmospheric mist backing — zero visible box edges */
.hero-masthead::before {
  content: "";
  position: absolute;
  inset: -42px -150px -76px -54px;
  z-index: -1;
  background: radial-gradient(
    ellipse 72% 68% at 24% 38%,
    rgba(11, 24, 18, 0.68) 0%,
    rgba(11, 24, 18, 0.32) 45%,
    transparent 74%
  );
  pointer-events: none;
}

.masthead-rail {
  display: flex;
  flex-direction: column;
  align-items: center;
  padding-top: 4px;
  gap: 5px;
  flex: 0 0 auto;
}

.masthead-diamond {
  width: 7px;
  height: 7px;
  transform: rotate(45deg);
  background: var(--gold-foil);
  box-shadow: 0 0 10px rgba(240, 206, 130, 0.65);
}

.masthead-line {
  width: 1.5px;
  flex: 1;
  min-height: 36px;
  background: linear-gradient(180deg, rgba(240, 206, 130, 0.85) 0%, rgba(212, 175, 55, 0.12) 100%);
}

.masthead-body {
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.masthead-eyebrow {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  font-size: 12px;
  font-weight: 500;
  letter-spacing: 0.18em;
  color: rgba(235, 242, 234, 0.9);
  text-shadow: 0 1px 6px rgba(7, 17, 12, 0.85);
}

.eyebrow-icon {
  width: 15px;
  height: 15px;
  color: #e8c77b;
  filter: drop-shadow(0 1px 4px rgba(7, 17, 12, 0.7));
}

.eyebrow-dot {
  width: 3px;
  height: 3px;
  border-radius: 50%;
  background: rgba(236, 202, 128, 0.85);
}

.eyebrow-tag {
  color: #f0d79c;
  letter-spacing: 0.16em;
}

.masthead-title-row {
  display: flex;
  align-items: center;
  gap: 10px;
}

.masthead-title {
  margin: 0;
  font-family: var(--portal-display-font);
  font-size: clamp(22px, 2.35vw, 33px);
  font-weight: 700;
  line-height: 1.18;
  letter-spacing: 0.08em;
  background: linear-gradient(
    112deg,
    #fffdf7 0%,
    #f8e5b7 32%,
    #ffffff 48%,
    #e5be6c 72%,
    #fff7e2 100%
  );
  background-size: 220% 100%;
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
  filter: drop-shadow(0 2px 10px rgba(7, 18, 13, 0.78)) drop-shadow(0 1px 2px rgba(7, 18, 13, 0.92));
  animation: gold-foil-sweep 9s ease-in-out infinite;
}

@keyframes gold-foil-sweep {
  0%, 100% { background-position: 0% 50%; }
  50% { background-position: 100% 50%; }
}

.masthead-seal {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 2px 6px;
  border-radius: 4px;
  background: rgba(154, 46, 38, 0.82);
  border: 1px solid rgba(246, 214, 150, 0.45);
  color: #fdf3dc;
  font-family: var(--portal-display-font);
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.14em;
  line-height: 1.3;
  box-shadow: 0 4px 12px rgba(15, 22, 18, 0.35);
  flex: 0 0 auto;
}

.masthead-subtitle {
  margin: 1px 0 0;
  font-size: 12.5px;
  letter-spacing: 0.12em;
  color: rgba(226, 236, 228, 0.86);
  text-shadow: 0 1px 8px rgba(7, 18, 12, 0.88);
}

/* Unified Smoked-Jade Top-Right Utility Capsule */
.portal-header-actions {
  pointer-events: auto;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  min-height: 44px;
  padding: 4px 10px;
  border-radius: 999px;
  border: 1px solid var(--gold-border);
  background: var(--jade-glass-soft);
  color: #f4f6ef;
  font-size: 13px;
  box-shadow: 0 12px 30px rgba(7, 17, 13, 0.32), inset 0 1px 0 rgba(255, 250, 236, 0.1);
  backdrop-filter: blur(16px) saturate(1.2);
  -webkit-backdrop-filter: blur(16px) saturate(1.2);
}

.music-toggle {
  appearance: none;
  border: 0;
  background: transparent;
  color: #cbd8ce;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 36px;
  padding: 0 9px;
  border-radius: 999px;
  font-size: 12.5px;
  letter-spacing: 0.05em;
  cursor: pointer;
  transition: background 160ms ease, color 160ms ease;
}

.music-toggle[aria-pressed="true"] {
  color: var(--gold-text);
}

.music-toggle:hover {
  background: rgba(232, 200, 132, 0.12);
}

.header-sep {
  width: 1px;
  height: 15px;
  background: linear-gradient(180deg, transparent, rgba(232, 200, 132, 0.36), transparent);
  flex: 0 0 auto;
}

.header-weather {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 0 4px;
  font-size: 12.5px;
  color: #dde8de;
  white-space: nowrap;
}

.weather-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  flex: 0 0 auto;
}

.header-action-btn {
  appearance: none;
  border: 0;
  background: transparent;
  color: #f4f6ef;
  min-height: 36px;
  padding: 0 10px;
  border-radius: 999px;
  font-size: 12.5px;
  letter-spacing: 0.05em;
  cursor: pointer;
  transition: background 160ms ease, color 160ms ease;
}

.header-action-btn:hover {
  background: rgba(232, 200, 132, 0.14);
  color: #fff8e6;
}

/* ==================== 3D Projected Spatial Pins ==================== */
.spatial-pins-layer {
  position: absolute;
  inset: 0;
  pointer-events: none;
  transition: opacity 600ms ease;
}

.portal-overlay.is-intro .spatial-pins-layer {
  opacity: 0;
  pointer-events: none;
}

.spatial-pin {
  position: absolute;
  top: 0;
  left: 0;
  appearance: none;
  border: none;
  background: none;
  padding: 0;
  margin: 0;
  pointer-events: auto;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  align-items: center;
  translate: -50% -100%;
  transition: opacity 220ms ease;
}

.spatial-pin.is-dimmed {
  opacity: 0.44;
}

.pin-card {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 12px;
  border-radius: 999px;
  background: rgba(13, 29, 22, 0.82);
  border: 1px solid rgba(232, 200, 132, 0.32);
  color: #f5f7f0;
  box-shadow: 0 10px 24px rgba(7, 18, 13, 0.32), inset 0 1px 0 rgba(255, 250, 236, 0.09);
  backdrop-filter: blur(12px);
  -webkit-backdrop-filter: blur(12px);
  white-space: nowrap;
  transition: transform 220ms cubic-bezier(0.22, 1, 0.36, 1), background 200ms ease, border-color 200ms ease, box-shadow 200ms ease;
}

.spatial-pin.is-primary .pin-card {
  background: linear-gradient(135deg, rgba(16, 36, 27, 0.92), rgba(24, 51, 39, 0.9));
  border-color: rgba(240, 206, 130, 0.7);
  padding: 7px 14px;
}

.spatial-pin.is-offline .pin-card {
  border-color: rgba(236, 166, 128, 0.56);
}

.pin-landmark {
  font-family: var(--portal-display-font);
  font-size: 13.5px;
  font-weight: 600;
  letter-spacing: 0.08em;
  color: #fffdf5;
}

.pin-sep {
  opacity: 0.42;
  font-size: 11px;
}

.pin-module {
  font-size: 12px;
  letter-spacing: 0.04em;
  color: #cce0d2;
}

.spatial-pin.is-primary .pin-module {
  color: var(--gold-text);
}

.spatial-pin.is-offline .pin-module {
  color: #f5c9a8;
}

.pin-stem {
  width: 1px;
  height: 22px;
  background: linear-gradient(180deg, rgba(236, 204, 134, 0.85), rgba(236, 204, 134, 0.12));
  transition: height 200ms ease;
}

.spatial-pin.is-primary .pin-stem {
  height: 26px;
  background: linear-gradient(180deg, #efd087, rgba(239, 208, 135, 0.14));
}

.pin-anchor {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #f8eac6;
  border: 2px solid #2b5446;
  box-shadow: 0 0 0 3px rgba(242, 214, 148, 0.28);
}

.spatial-pin:hover .pin-card,
.spatial-pin.is-focused .pin-card {
  transform: translateY(-4px);
  background: var(--gold-foil);
  border-color: #fff2ce;
  box-shadow: 0 14px 30px rgba(8, 20, 15, 0.4), 0 0 20px rgba(232, 196, 118, 0.25);
}

.spatial-pin:hover .pin-landmark,
.spatial-pin.is-focused .pin-landmark {
  color: #13281f;
}

.spatial-pin:hover .pin-module,
.spatial-pin.is-focused .pin-module {
  color: #2c4a3d;
}

.spatial-pin:hover .pin-stem,
.spatial-pin.is-focused .pin-stem {
  height: 28px;
}

/* ==================== Luxury Smoked-Jade Glass Focus Card ==================== */
.focus-brief {
  position: absolute;
  left: clamp(18px, 2.6vw, 34px);
  bottom: 136px;
  z-index: 28;
  width: min(400px, calc(100vw - 36px));
  padding: 15px 18px 16px;
  border-radius: 18px;
  background: var(--jade-glass);
  border: 1px solid var(--gold-border);
  box-shadow:
    0 24px 54px rgba(6, 15, 11, 0.48),
    inset 0 1px 0 rgba(255, 250, 236, 0.12);
  backdrop-filter: blur(22px) saturate(1.25);
  -webkit-backdrop-filter: blur(22px) saturate(1.25);
  pointer-events: auto;
  overflow: hidden;
}

/* Top brushed champagne-gold specular accent hairline */
.focus-brief::before {
  content: "";
  position: absolute;
  inset: 0 18px auto;
  height: 1px;
  background: linear-gradient(90deg, transparent, rgba(246, 220, 158, 0.78), transparent);
  pointer-events: none;
}

.focus-brief-top {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 9px;
}

.focus-title-group {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.focus-kicker {
  font-size: 11px;
  letter-spacing: 0.14em;
  color: var(--gold-text);
  opacity: 0.92;
}

.focus-title {
  margin: 0;
  font-family: var(--portal-display-font);
  font-size: 18px;
  font-weight: 600;
  letter-spacing: 0.08em;
  color: #fffdf5;
  line-height: 1.25;
}

.focus-top-right {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
}

.focus-badge {
  font-size: 11px;
  padding: 3px 9px;
  border-radius: 999px;
  background: rgba(232, 200, 132, 0.14);
  border: 1px solid rgba(232, 200, 132, 0.34);
  color: #f4dfa8;
  letter-spacing: 0.05em;
  white-space: nowrap;
}

.focus-badge--offline {
  background: rgba(214, 118, 76, 0.18);
  border-color: rgba(238, 166, 128, 0.42);
  color: #fbd1b4;
}

.focus-dismiss {
  appearance: none;
  border: 1px solid rgba(255, 255, 255, 0.12);
  background: rgba(255, 255, 255, 0.05);
  color: #cad8ce;
  width: 26px;
  height: 26px;
  border-radius: 50%;
  display: grid;
  place-items: center;
  cursor: pointer;
  transition: background 160ms ease, color 160ms ease;
}

.focus-dismiss:hover {
  background: rgba(255, 255, 255, 0.14);
  color: #ffffff;
}

.dismiss-icon {
  width: 13px;
  height: 13px;
}

.focus-brief-bottom {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 12px;
}

.focus-desc {
  margin: 0;
  font-size: 12.8px;
  line-height: 1.62;
  color: rgba(226, 236, 229, 0.86);
}

.focus-enter-btn {
  position: relative;
  overflow: hidden;
  appearance: none;
  border: 1px solid rgba(255, 245, 214, 0.52);
  border-radius: 999px;
  background: var(--gold-foil);
  color: #13281f;
  padding: 8px 16px;
  display: inline-flex;
  align-items: center;
  gap: 7px;
  font-size: 12.8px;
  font-weight: 600;
  letter-spacing: 0.06em;
  cursor: pointer;
  box-shadow: 0 8px 22px rgba(0, 0, 0, 0.28), inset 0 1px 0 rgba(255, 255, 255, 0.55);
  transition: transform 200ms cubic-bezier(0.16, 1, 0.3, 1), box-shadow 200ms ease, filter 200ms ease;
}

.focus-enter-btn::after {
  content: "";
  position: absolute;
  inset: 0 auto 0 -110%;
  width: 75%;
  background: linear-gradient(90deg, transparent, rgba(255, 255, 255, 0.45), transparent);
  transform: skewX(-20deg);
  transition: left 520ms ease;
}

.focus-enter-btn:hover {
  transform: translateY(-1px);
  box-shadow: 0 12px 28px rgba(0, 0, 0, 0.35), 0 0 18px rgba(232, 198, 122, 0.28);
  filter: brightness(1.04);
}

.focus-enter-btn:hover::after {
  left: 140%;
}

.focus-enter-btn:hover .enter-arrow {
  transform: translateX(3px);
}

.enter-arrow {
  transition: transform 180ms ease;
}

.card-fade-enter-active,
.card-fade-leave-active {
  transition: opacity 220ms ease, transform 220ms cubic-bezier(0.16, 1, 0.3, 1);
}

.card-fade-enter-from,
.card-fade-leave-to {
  opacity: 0;
  transform: translateY(10px) scale(0.985);
}

/* ==================== Luxury Floating Smoked-Jade Bottom Console ==================== */
.portal-dock-wrap {
  position: relative;
  isolation: isolate;
  z-index: 30;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 9px;
  padding: 16px clamp(14px, 2vw, 24px) max(18px, env(safe-area-inset-bottom));
}

.portal-dock-wrap::before {
  content: "";
  position: absolute;
  z-index: -1;
  inset: -32px 0 0;
  background: linear-gradient(
    to bottom,
    transparent 0%,
    rgba(8, 19, 14, 0.42) 34%,
    rgba(8, 19, 14, 0.76) 76%,
    rgba(7, 16, 12, 0.9) 100%
  );
  pointer-events: none;
}

.scene-cue {
  margin: 0;
  font-size: 11.8px;
  letter-spacing: 0.1em;
  color: rgba(226, 236, 228, 0.82);
  text-shadow: 0 1px 6px rgba(6, 16, 11, 0.85);
  transition: opacity 180ms ease;
}

.cue-mobile {
  display: none;
}

.portal-dock {
  position: relative;
  pointer-events: auto;
  display: flex;
  flex-direction: row-reverse;
  align-items: center;
  gap: 10px;
  padding: 8px 10px;
  border-radius: 22px;
  background: var(--jade-glass);
  border: 1px solid var(--gold-border);
  box-shadow:
    0 22px 54px rgba(5, 14, 10, 0.5),
    inset 0 1px 0 rgba(255, 250, 236, 0.12);
  backdrop-filter: blur(22px) saturate(1.25);
  -webkit-backdrop-filter: blur(22px) saturate(1.25);
  max-width: min(1040px, calc(100vw - 28px));
}

/* Subtle metallic top specular rim across the console */
.portal-dock::before {
  content: "";
  position: absolute;
  inset: 0 28px auto;
  height: 1px;
  background: linear-gradient(90deg, transparent, rgba(246, 220, 158, 0.62), transparent);
  pointer-events: none;
}

.dock-gold-divider {
  width: 1px;
  height: 36px;
  background: linear-gradient(180deg, transparent, rgba(232, 200, 132, 0.42), transparent);
  flex: 0 0 auto;
}

/* Signature Brushed Champagne-Gold Primary Flagship CTA */
.dock-primary {
  position: relative;
  overflow: hidden;
  appearance: none;
  border: 1px solid rgba(255, 245, 214, 0.62);
  border-radius: 15px;
  background: var(--gold-foil);
  color: #12261d;
  min-height: 54px;
  padding: 8px 14px 8px 10px;
  display: inline-flex;
  align-items: center;
  gap: 11px;
  cursor: pointer;
  flex: 0 0 auto;
  box-shadow:
    0 10px 26px rgba(6, 16, 11, 0.36),
    inset 0 1px 0 rgba(255, 255, 255, 0.65);
  transition: transform 220ms cubic-bezier(0.16, 1, 0.3, 1), box-shadow 220ms ease, filter 200ms ease;
}

.dock-primary::after {
  content: "";
  position: absolute;
  inset: 0 auto 0 -110%;
  width: 72%;
  background: linear-gradient(90deg, transparent, rgba(255, 255, 255, 0.48), transparent);
  transform: skewX(-20deg);
  transition: left 580ms ease;
}

.dock-primary:hover,
.dock-primary.is-focused {
  transform: translateY(-2px);
  box-shadow:
    0 14px 32px rgba(6, 16, 11, 0.44),
    0 0 24px rgba(236, 202, 126, 0.3);
  filter: brightness(1.04);
}

.dock-primary:hover::after {
  left: 145%;
}

.primary-emblem {
  width: 36px;
  height: 36px;
  border-radius: 11px;
  display: grid;
  place-items: center;
  background: linear-gradient(145deg, #1b3f32 0%, #10261d 100%);
  color: #f4dca2;
  box-shadow: inset 0 1px 0 rgba(255, 244, 212, 0.25), 0 4px 10px rgba(10, 22, 17, 0.28);
  flex: 0 0 auto;
}

.dock-primary-text {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  line-height: 1.2;
}

.dock-primary-text strong {
  font-family: var(--portal-display-font);
  font-size: 15.5px;
  font-weight: 700;
  letter-spacing: 0.06em;
  color: #11241b;
}

.dock-primary-text small {
  font-size: 11px;
  color: #2f4d3f;
  letter-spacing: 0.03em;
}

.dock-go {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 5px 11px;
  border-radius: 999px;
  background: rgba(17, 36, 27, 0.9);
  color: #f5dfaa;
  font-size: 11.8px;
  font-weight: 600;
  letter-spacing: 0.05em;
  margin-left: 4px;
  transition: transform 200ms ease, background 200ms ease;
}

.dock-primary:hover .dock-go-arrow {
  transform: translateX(2px);
}

.dock-go-arrow {
  transition: transform 180ms ease;
}

/* Secondary Sculpted Module Medallions */
.dock-tools {
  display: flex;
  align-items: center;
  gap: 4px;
}

.dock-tool-btn {
  position: relative;
  appearance: none;
  border: 1px solid transparent;
  background: transparent;
  color: #eef3ee;
  border-radius: 14px;
  min-height: 52px;
  padding: 7px 11px;
  display: inline-flex;
  align-items: center;
  gap: 9px;
  cursor: pointer;
  white-space: nowrap;
  transition: transform 220ms cubic-bezier(0.16, 1, 0.3, 1), background 180ms ease, border-color 180ms ease;
}

.dock-tool-btn::after {
  content: "";
  position: absolute;
  left: 18%;
  right: 18%;
  bottom: 2px;
  height: 2px;
  border-radius: 2px;
  background: var(--gold-foil);
  opacity: 0;
  transform: scaleX(0.4);
  transition: opacity 200ms ease, transform 220ms cubic-bezier(0.16, 1, 0.3, 1);
}

.tool-medallion {
  width: 34px;
  height: 34px;
  border-radius: 10px;
  display: grid;
  place-items: center;
  background: rgba(255, 255, 255, 0.055);
  border: 1px solid rgba(226, 238, 228, 0.14);
  color: #c8e2d1;
  flex: 0 0 auto;
  transition: background 180ms ease, border-color 180ms ease, color 180ms ease, box-shadow 180ms ease;
}

.dock-tool-btn.is-offline .tool-medallion {
  color: #f3c6a3;
  border-color: rgba(243, 198, 163, 0.22);
}

.dock-tool-btn:hover,
.dock-tool-btn.is-focused {
  background: rgba(232, 200, 132, 0.1);
  border-color: rgba(232, 200, 132, 0.32);
  transform: translateY(-2px);
}

.dock-tool-btn:hover .tool-medallion,
.dock-tool-btn.is-focused .tool-medallion {
  background: rgba(232, 200, 132, 0.18);
  border-color: rgba(242, 212, 146, 0.54);
  color: #fae6b4;
  box-shadow: 0 0 14px rgba(232, 200, 132, 0.2);
}

.dock-tool-btn.is-focused::after {
  opacity: 1;
  transform: scaleX(1);
}

.dock-tool-copy {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  line-height: 1.22;
}

.dock-tool-copy strong {
  font-size: 13.2px;
  font-weight: 600;
  letter-spacing: 0.04em;
  color: #f8faf6;
}

.dock-tool-copy small {
  font-size: 11px;
  color: rgba(206, 224, 211, 0.72);
}

.dock-icon {
  width: 18px;
  height: 18px;
  flex: 0 0 auto;
}

/* ==================== Tablet & Compact Desktop ==================== */
@media (max-width: 1140px) {
  .dock-tool-btn {
    padding: 6px 8px;
  }

  .dock-tool-copy small {
    display: none;
  }

  .masthead-subtitle {
    display: none;
  }
}

/* ==================== Dedicated Luxury Mobile Portrait Layout (390x844 / 430x932) ==================== */
@media (max-width: 767px) {
  .portal-topbar {
    padding: max(12px, env(safe-area-inset-top)) 12px 0;
    gap: 8px;
  }

  .hero-masthead {
    gap: 8px;
    max-width: calc(100vw - 128px);
  }

  .masthead-rail {
    padding-top: 3px;
  }

  .masthead-diamond {
    width: 6px;
    height: 6px;
  }

  .masthead-line {
    min-height: 28px;
  }

  .masthead-eyebrow {
    font-size: 10.5px;
    letter-spacing: 0.12em;
    gap: 5px;
  }

  .eyebrow-icon {
    width: 13px;
    height: 13px;
  }

  .eyebrow-tag,
  .eyebrow-dot,
  .masthead-seal,
  .masthead-subtitle,
  .header-weather,
  .weather-extra,
  .music-label,
  .header-action-btn--desktop,
  .cue-desktop {
    display: none;
  }

  .masthead-title {
    font-size: 18.5px;
    letter-spacing: 0.05em;
  }

  .portal-header-actions {
    min-height: 38px;
    padding: 2px 6px;
    gap: 2px;
    flex-shrink: 0;
  }

  .music-toggle {
    min-width: 34px;
    min-height: 34px;
    justify-content: center;
    padding: 0 5px;
  }

  .header-action-btn {
    min-height: 34px;
    padding: 0 8px;
    font-size: 11.8px;
  }

  /* Compact spatial pins on mobile */
  .pin-card {
    padding: 4px 9px;
    gap: 4px;
  }

  .spatial-pin.is-primary .pin-card {
    padding: 5px 11px;
  }

  .pin-landmark {
    font-size: 11.5px;
  }

  .pin-sep,
  .pin-module {
    display: none;
  }

  .spatial-pin.is-focused .pin-sep,
  .spatial-pin.is-focused .pin-module,
  .spatial-pin.is-primary .pin-sep,
  .spatial-pin.is-primary .pin-module {
    display: inline;
    font-size: 10.5px;
  }

  .pin-stem {
    height: 14px;
  }

  .spatial-pin.is-primary .pin-stem {
    height: 18px;
  }

  /* Sleek compact smoked-jade focus card positioned cleanly above mobile console */
  .focus-brief {
    left: 12px;
    right: 12px;
    width: auto;
    bottom: 176px;
    padding: 13px 14px;
    border-radius: 16px;
  }

  .focus-brief-top {
    margin-bottom: 7px;
  }

  .focus-title {
    font-size: 16px;
  }

  .focus-brief-bottom {
    flex-direction: row;
    align-items: flex-end;
    justify-content: space-between;
    gap: 10px;
  }

  .focus-desc {
    font-size: 12px;
    line-height: 1.5;
    flex: 1;
    min-width: 0;
  }

  .focus-enter-btn {
    padding: 8px 13px;
    font-size: 12px;
    white-space: nowrap;
    flex-shrink: 0;
  }

  .cue-mobile {
    display: inline;
  }

  .portal-dock-wrap {
    padding: 8px 12px max(12px, env(safe-area-inset-bottom));
    gap: 6px;
  }

  .portal-dock-wrap.has-focus-brief .scene-cue {
    opacity: 0;
    pointer-events: none;
  }

  /* Two-tier sculpted luxury mobile console: smoked-jade medallion dock + gold flagship CTA */
  .portal-dock {
    width: 100%;
    max-width: 100%;
    flex-direction: column;
    align-items: stretch;
    gap: 8px;
    padding: 8px;
    border-radius: 20px;
  }

  .dock-gold-divider {
    display: none;
  }

  .dock-tools {
    width: 100%;
    display: grid;
    grid-template-columns: repeat(5, minmax(0, 1fr));
    gap: 4px;
  }

  .dock-tool-btn {
    flex-direction: column;
    justify-content: center;
    align-items: center;
    gap: 5px;
    padding: 6px 2px 7px;
    min-height: 60px;
    border-radius: 13px;
  }

  .dock-tool-btn::after {
    left: 28%;
    right: 28%;
    bottom: 2px;
  }

  .tool-medallion {
    width: 32px;
    height: 32px;
    border-radius: 10px;
  }

  .dock-tool-copy {
    align-items: center;
  }

  .dock-tool-copy strong {
    font-size: 11px;
    letter-spacing: 0;
  }

  .dock-tool-copy small {
    display: none;
  }

  .dock-primary {
    width: 100%;
    justify-content: flex-start;
    padding: 8px 10px;
    min-height: 54px;
    border-radius: 14px;
  }

  .dock-primary-text {
    flex: 1;
    min-width: 0;
  }

  .dock-primary-text strong {
    font-size: 15px;
  }

  .dock-go {
    margin-left: auto;
    padding: 6px 12px;
  }
}

/* Landscape short phones */
@media (max-height: 500px) and (orientation: landscape) {
  .masthead-subtitle,
  .scene-cue,
  .focus-brief {
    display: none;
  }

  .portal-topbar {
    padding: 8px 16px 0;
  }

  .portal-dock-wrap {
    padding: 6px 14px 8px;
  }

  .portal-dock {
    padding: 5px 8px;
  }

  .dock-primary {
    min-height: 44px;
    padding: 5px 10px;
  }

  .dock-primary-text small {
    display: none;
  }
}

@media (prefers-reduced-motion: reduce) {
  .masthead-title {
    animation: none;
  }
}
</style>
