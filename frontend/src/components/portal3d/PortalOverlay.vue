<template>
  <div class="portal-overlay" :class="{ 'is-intro': mode === 'intro', 'is-entering': mode === 'entering' }">
    <!-- Top Editorial Monograph Bar -->
    <header class="portal-topbar">
      <!-- Pure Architectural Title Only -->
      <div class="hero-masthead" aria-label="作品名称">
        <h1 class="masthead-title">{{ brandName }}</h1>
      </div>

      <!-- Crisp Matte Paper Segmented Utility Bar -->
      <div class="portal-header-actions" role="toolbar" aria-label="视图与音效控制">
        <button
          type="button"
          class="util-btn music-toggle"
          :class="{ 'is-active': audioPlaying }"
          :aria-label="audioPlaying ? '关闭入场雅乐' : '开启入场雅乐'"
          :aria-pressed="audioPlaying"
          :title="audioPlaying ? '关闭入场雅乐' : audioWaitingGesture ? '点击开启入场雅乐' : '开启入场雅乐'"
          @click="$emit('toggle-audio')"
        >
          <svg viewBox="0 0 20 20" width="15" height="15" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round">
            <path d="M8 14V5l8-2v9M8 14a2.5 1.8 0 1 1-5 0 2.5 1.8 0 1 1 5 0Zm8-2a2.5 1.8 0 1 1-5 0 2.5 1.8 0 1 1 5 0Z" />
            <path v-if="!audioPlaying" d="m3 3 14 14" />
          </svg>
          <span class="util-label">{{ audioPlaying ? '雅乐' : '静音' }}</span>
        </button>

        <template v-if="weatherCaption">
          <span class="util-divider" aria-hidden="true"></span>
          <div class="header-weather" :title="weatherColorLabel || undefined">
            <i class="weather-dot" :style="{ background: scenicColorHex }" aria-hidden="true"></i>
            <span>{{ weatherCaption }}</span>
          </div>
        </template>

        <span class="util-divider" aria-hidden="true"></span>
        <button
          v-if="mode === 'intro'"
          type="button"
          class="util-btn"
          @click="$emit('skip-intro')"
        >
          跳过开场
        </button>
        <template v-else-if="mode === 'interactive'">
          <button
            type="button"
            class="util-btn"
            title="重置全景视角"
            @click="$emit('reset-view')"
          >
            全景复位
          </button>
          <span class="util-divider util-desktop-only" aria-hidden="true"></span>
          <button
            type="button"
            class="util-btn util-desktop-only"
            title="重播开场入境镜头"
            @click="$emit('replay-intro')"
          >
            重播入境
          </button>
        </template>
      </div>
    </header>

    <!-- 3D Projected Spatial Museum Tags -->
    <nav class="spatial-pins-layer" aria-label="三维地标导览入口">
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
          <i v-if="pin.isPrimary" class="pin-seal-dot" aria-hidden="true"></i>
          <span class="pin-landmark">{{ pin.landmarkName }}</span>
          <span class="pin-sep" aria-hidden="true">/</span>
          <span class="pin-module">{{ pin.title }}</span>
        </span>
        <span class="pin-stem" aria-hidden="true"></span>
        <span class="pin-anchor" aria-hidden="true"></span>
      </button>
    </nav>

    <!-- Architectural Floorplan Index Dock (Unified 24px/32px Rail + Exact 16px Gap to Focus Brief) -->
    <footer class="portal-dock-wrap" :class="{ 'has-focus-brief': Boolean(activeEntry && mode !== 'entering') }">
      <!-- Museum Exhibition Placard Card (Matte Xuanzhi Paper + Carved Corners, Exact 16px above Dock) -->
      <transition name="card-fade">
        <aside
          v-if="activeEntry && mode !== 'entering'"
          class="focus-brief"
          aria-live="polite"
        >
          <div class="placard-meta">
            <div class="placard-meta-left">
              <span class="placard-index">{{ activeIndexLabel }}</span>
              <span class="placard-category">{{ activeEntry.title }}</span>
              <span class="placard-dot" aria-hidden="true">·</span>
              <span class="placard-sub">{{ activeEntry.landmarkSub }}</span>
            </div>
            <button
              type="button"
              class="placard-close"
              aria-label="关闭地标简介"
              @click="$emit('focus', '')"
            >
              <GuideIcon name="close" class="close-icon" />
            </button>
          </div>

          <div class="placard-body">
            <h2 class="placard-title">{{ activeEntry.landmarkName }}</h2>
            <p class="placard-desc">{{ activeEntry.description }}</p>
          </div>

          <button
            type="button"
            class="placard-action"
            @click="$emit('enter', activeEntry.id)"
          >
            <span>{{ activeEntry.actionLabel }}</span>
            <span class="placard-arrow" aria-hidden="true">⟶</span>
          </button>
        </aside>
      </transition>

      <p v-if="!(activeEntry && mode !== 'entering')" class="scene-cue" aria-hidden="true">
        <span class="cue-desktop">拖拽环视山水 · 点选地标或下方导览索引开启体验</span>
        <span class="cue-mobile">滑动环视山水 · 点选地标开启导览</span>
      </p>

      <div class="portal-dock" role="navigation" aria-label="核心功能入口">
        <!-- Secondary Editorial Index Columns (Unified icon-first hairline grid) -->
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
            <GuideIcon :name="tool.icon" class="dock-icon" />
            <span class="dock-tool-copy">
              <strong>{{ tool.title }}</strong>
              <small>{{ tool.landmarkName }}</small>
            </span>
          </button>
        </div>

        <!-- Primary Matte Deep Sumi-Pine Entry Block (Quiet Authority, Zero Fake Gradients) -->
        <button
          type="button"
          class="dock-primary"
          :class="{ 'is-focused': focusedId === primaryEntry.id }"
          @mouseenter="$emit('focus', primaryEntry.id)"
          @mouseleave="$emit('focus', '')"
          @focus="$emit('focus', primaryEntry.id)"
          @click="$emit('enter', primaryEntry.id)"
        >
          <GuideIcon :name="primaryEntry.icon" class="primary-icon" />
          <span class="dock-primary-text">
            <strong>{{ primaryEntry.ctaTitle }}</strong>
            <small>灵山大佛 · 实时语音伴游</small>
          </span>
          <span class="dock-go-arrow" aria-hidden="true">⟶</span>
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

const activeIndexLabel = computed(() => {
  if (!activeEntry.value) return "00";
  if (activeEntry.value.isPrimary) return "主";
  const idx = props.toolEntries.findIndex((item) => item.id === activeEntry.value.id);
  return idx >= 0 ? `0${idx + 1}` : "00";
});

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
@font-face {
  font-family: "Folio XiaoWei";
  src: url("../../assets/fonts/ZCOOLXiaoWei-Regular.ttf") format("truetype");
  font-style: normal;
  font-weight: 400;
  font-display: swap;
}

.portal-overlay {
  /* 4px 基准间距体系：外页边 24/32px > 组/卡间 16px > 组内标题与说明 8px > 图文 4px */
  --sp-1: 4px;
  --sp-2: 8px;
  --sp-3: 12px;
  --sp-4: 16px;
  --sp-6: 24px;
  --sp-8: 32px;
  --sp-page: var(--sp-8);

  --font-serif: "Folio XiaoWei", "Noto Serif SC", "Source Han Serif SC", "Songti SC", "STSong", serif;
  --font-sans: "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Noto Sans SC", system-ui, sans-serif;
  --paper: #f6f3eb;
  --paper-card: #fcfaf4;
  --paper-hover: #efeae0;
  --ink: #1a2a23;
  --ink-secondary: #4e5f56;
  --ink-muted: #74847b;
  --pine: #163329;
  --pine-hover: #1e4437;
  --gold: #cfa562;
  --gold-dim: rgba(207, 165, 98, 0.44);
  --ivory: #fffdf6;
  --ivory-soft: rgba(246, 241, 228, 0.78);
  --vermilion: #a64032;
  --rule: rgba(26, 42, 35, 0.14);
  --rule-gold: rgba(207, 165, 98, 0.28);
  --cn-ease: cubic-bezier(0.22, 1, 0.36, 1);

  --svg-corner-tl: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='22' height='22' viewBox='0 0 22 22' fill='none'%3E%3Cpath d='M1 21V1h20M5 17V5h12M5 11h6V5' stroke='%23cfa562' stroke-width='1.1' stroke-opacity='0.82'/%3E%3Ccircle cx='8' cy='8' r='1.1' fill='%23cfa562' fill-opacity='0.75'/%3E%3C/svg%3E");
  --svg-corner-tr: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='22' height='22' viewBox='0 0 22 22' fill='none'%3E%3Cpath d='M21 21V1H1M17 17V5H5M17 11h-6V5' stroke='%23cfa562' stroke-width='1.1' stroke-opacity='0.82'/%3E%3Ccircle cx='14' cy='8' r='1.1' fill='%23cfa562' fill-opacity='0.75'/%3E%3C/svg%3E");
  --svg-corner-bl: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='22' height='22' viewBox='0 0 22 22' fill='none'%3E%3Cpath d='M1 1v20h20M5 5v12h12M5 11h6v6' stroke='%23cfa562' stroke-width='1.1' stroke-opacity='0.82'/%3E%3Ccircle cx='8' cy='14' r='1.1' fill='%23cfa562' fill-opacity='0.75'/%3E%3C/svg%3E");
  --svg-corner-br: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='22' height='22' viewBox='0 0 22 22' fill='none'%3E%3Cpath d='M21 1v20H1M17 5v12H5M17 11h-6v6' stroke='%23cfa562' stroke-width='1.1' stroke-opacity='0.82'/%3E%3Ccircle cx='14' cy='14' r='1.1' fill='%23cfa562' fill-opacity='0.75'/%3E%3C/svg%3E");
  --svg-lattice: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='44' height='44' viewBox='0 0 44 44' fill='none'%3E%3Cpath d='M22 2L42 22L22 42L2 22Z M22 10L34 22L22 34L10 22Z' stroke='%23cfa562' stroke-width='0.65' stroke-opacity='0.14'/%3E%3C/svg%3E");
  --svg-paper-tl: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='18' height='18' viewBox='0 0 18 18' fill='none'%3E%3Cpath d='M1 17V1h16M4.5 13.5V4.5h9M4.5 9H9V4.5' stroke='%23224b3d' stroke-width='1' stroke-opacity='0.48'/%3E%3C/svg%3E");
  --svg-paper-br: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='18' height='18' viewBox='0 0 18 18' fill='none'%3E%3Cpath d='M17 1v16H1M13.5 4.5v9h-9M13.5 9H9v4.5' stroke='%23224b3d' stroke-width='1' stroke-opacity='0.48'/%3E%3C/svg%3E");

  position: absolute;
  inset: 0;
  pointer-events: none;
  z-index: 10;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  font-family: var(--font-sans);
  color: var(--ink);
  transition: opacity 400ms ease;
}

/* 顶沿单层自然天光暗角（无硬框边缘，与 /tourist 上半区一脉相承） */
.portal-overlay::before {
  content: "";
  position: absolute;
  inset: 0 0 auto 0;
  height: 160px;
  background: linear-gradient(
    to bottom,
    rgba(6, 15, 11, 0.52) 0%,
    rgba(6, 15, 11, 0.18) 56%,
    transparent 100%
  );
  pointer-events: none;
  z-index: 0;
}

.portal-overlay.is-entering {
  opacity: 0;
}

/* ==================== Top Editorial Bar（32px 桌面 / 24px 手机页边线） ==================== */
.portal-topbar {
  position: relative;
  z-index: 30;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--sp-4);
  padding: max(var(--sp-6), env(safe-area-inset-top)) var(--sp-page) 0;
}

.hero-masthead {
  position: relative;
  display: flex;
  align-items: center;
  padding-left: var(--sp-3);
  border-left: 2px solid rgba(232, 198, 134, 0.88);
  pointer-events: auto;
}

.hero-masthead::before {
  content: "";
  position: absolute;
  top: -3px;
  left: -4px;
  width: 6px;
  height: 6px;
  background: var(--gold);
  transform: rotate(45deg);
  box-shadow: 0 0 8px rgba(207, 165, 98, 0.65);
  pointer-events: none;
}

.masthead-title {
  margin: 0;
  font-family: var(--font-serif);
  font-size: clamp(22px, 2.3vw, 32px);
  font-weight: 400;
  font-synthesis: none;
  line-height: 1.15;
  letter-spacing: 0.12em;
  color: var(--ivory);
  white-space: nowrap;
  text-shadow: 0 2px 14px rgba(6, 15, 11, 0.72), 0 0 24px rgba(6, 15, 11, 0.34);
}

/* 光学液态晶透顶控条（与 /tourist 同源液态晶透玻璃，零厚重白条） */
.portal-header-actions {
  pointer-events: auto;
  display: inline-flex;
  align-items: center;
  height: 40px;
  background: linear-gradient(
    180deg,
    rgba(255, 255, 255, 0.20) 0%,
    rgba(255, 255, 255, 0.06) 48%,
    rgba(255, 252, 245, 0.12) 100%
  );
  backdrop-filter: blur(20px) saturate(200%) brightness(0.76) contrast(1.06);
  -webkit-backdrop-filter: blur(20px) saturate(200%) brightness(0.76) contrast(1.06);
  border: 1px solid rgba(255, 255, 255, 0.32);
  border-radius: 4px;
  box-shadow:
    0 8px 24px rgba(4, 12, 9, 0.18),
    inset 0 1px 0 rgba(255, 255, 255, 0.56);
  color: var(--ivory);
  overflow: hidden;
  flex-shrink: 0;
}

/* 图标与文字严格 4px（--sp-1），按钮内边距严格 12px（--sp-3） */
.util-btn {
  appearance: none;
  border: 0;
  background: transparent;
  color: var(--ivory);
  height: 100%;
  padding: 0 var(--sp-3);
  display: inline-flex;
  align-items: center;
  gap: var(--sp-1);
  font-family: var(--font-sans);
  font-size: 13px;
  font-weight: 500;
  letter-spacing: 0.04em;
  text-shadow: 0 1px 6px rgba(0, 0, 0, 0.72);
  cursor: pointer;
  white-space: nowrap;
  transition: background 160ms var(--cn-ease), color 160ms var(--cn-ease);
}

.util-btn:hover {
  background: rgba(255, 255, 255, 0.14);
}

.music-toggle svg {
  color: #ffe3a8;
}

.music-toggle.is-active {
  color: #ffebc0;
}

.util-divider {
  width: 1px;
  height: 16px;
  background: rgba(255, 255, 255, 0.24);
  flex: 0 0 auto;
}

.header-weather {
  display: inline-flex;
  align-items: center;
  gap: var(--sp-1);
  padding: 0 var(--sp-3);
  font-size: 12.5px;
  color: rgba(255, 253, 246, 0.92);
  text-shadow: 0 1px 5px rgba(0, 0, 0, 0.65);
  white-space: nowrap;
}

.weather-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  flex: 0 0 auto;
}

/* ==================== 3D Projected Spatial Diorama Tags ==================== */
.spatial-pins-layer {
  position: absolute;
  inset: 0;
  pointer-events: none;
  transition: opacity 550ms ease;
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
  transition: opacity 200ms ease;
}

.spatial-pin.is-dimmed {
  opacity: 0.84;
}

.pin-card {
  display: inline-flex;
  align-items: center;
  gap: var(--sp-2);
  padding: var(--sp-2) var(--sp-3);
  border-radius: 4px;
  background: rgba(16, 38, 30, 0.82);
  backdrop-filter: blur(12px) saturate(140%);
  -webkit-backdrop-filter: blur(12px) saturate(140%);
  border: 1px solid rgba(207, 165, 98, 0.42);
  color: var(--ivory);
  box-shadow: 0 8px 20px rgba(6, 15, 11, 0.28);
  white-space: nowrap;
  transition: transform 180ms var(--cn-ease), background 160ms ease, color 160ms ease, border-color 160ms ease;
}

.spatial-pin.is-primary .pin-card {
  background: linear-gradient(160deg, rgba(22, 51, 41, 0.94), rgba(14, 34, 27, 0.97));
  border-color: rgba(207, 165, 98, 0.65);
  color: var(--ivory);
  padding: var(--sp-2) var(--sp-4);
}

.pin-seal-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #e06a56;
  flex: 0 0 auto;
}

.pin-landmark {
  font-family: var(--font-sans);
  font-size: 13.5px;
  font-weight: 600;
  letter-spacing: 0.04em;
}

.spatial-pin.is-primary .pin-landmark {
  font-size: 14.5px;
}

.pin-sep {
  opacity: 0.45;
  color: var(--gold);
  font-size: 12px;
}

.pin-module {
  font-size: 12px;
  letter-spacing: 0.03em;
  color: rgba(255, 235, 192, 0.88);
}

.spatial-pin.is-primary .pin-module {
  color: #ffebc0;
}

.pin-stem {
  width: 1px;
  height: 24px;
  background: rgba(255, 253, 246, 0.88);
  box-shadow: 0 0 2px rgba(16, 28, 23, 0.45);
  transition: height 180ms ease;
}

.spatial-pin.is-primary .pin-stem {
  height: 28px;
}

.pin-anchor {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--paper-card);
  border: 1.5px solid var(--pine);
  box-shadow: 0 1px 4px rgba(14, 24, 20, 0.35);
}

.spatial-pin:hover .pin-card,
.spatial-pin.is-focused .pin-card {
  transform: translateY(-4px);
  background: var(--pine);
  border-color: var(--gold);
  color: var(--ivory);
}

.spatial-pin:hover .pin-module,
.spatial-pin.is-focused .pin-module {
  color: #ffebc0;
}

.spatial-pin:hover .pin-stem,
.spatial-pin.is-focused .pin-stem {
  height: 28px;
}

/* ==================== Museum Exhibition Placard Card（与底栏共享 32px/24px 页边线，严格 16px 垂直间距） ==================== */
.focus-brief {
  position: relative;
  z-index: 28;
  align-self: flex-start;
  width: min(448px, 100%);
  border-radius: 4px;
  background:
    var(--svg-paper-tl) top 4px left 4px / 14px 14px no-repeat,
    var(--svg-paper-br) bottom 4px right 4px / 14px 14px no-repeat,
    rgba(252, 250, 244, 0.96);
  backdrop-filter: blur(18px);
  -webkit-backdrop-filter: blur(18px);
  border: 1px solid rgba(181, 141, 77, 0.48);
  box-shadow: 0 20px 48px rgba(10, 20, 16, 0.24);
  pointer-events: auto;
  overflow: hidden;
}

.placard-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--sp-2);
  padding: var(--sp-3) var(--sp-4);
  border-bottom: 1px solid var(--rule);
}

.placard-meta-left {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  font-size: 12px;
  letter-spacing: 0.08em;
  color: var(--ink-muted);
  min-width: 0;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.placard-index {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 12px;
  font-weight: 600;
  color: var(--vermilion);
  letter-spacing: 0.04em;
}

.placard-category {
  color: var(--pine);
  font-weight: 600;
}

.placard-dot {
  opacity: 0.4;
}

.placard-close {
  appearance: none;
  border: 0;
  background: transparent;
  color: var(--ink-muted);
  width: 28px;
  height: 28px;
  margin-right: -4px;
  border-radius: 4px;
  display: grid;
  place-items: center;
  cursor: pointer;
  flex-shrink: 0;
  transition: background 140ms ease, color 140ms ease;
}

.placard-close:hover {
  background: var(--paper-hover);
  color: var(--ink);
}

.close-icon {
  width: 16px;
  height: 16px;
}

.placard-body {
  display: flex;
  flex-direction: column;
  gap: var(--sp-2);
  padding: var(--sp-4);
}

.placard-title {
  margin: 0;
  font-family: var(--font-serif);
  font-size: 22px;
  font-weight: 400;
  font-synthesis: none;
  letter-spacing: 0.08em;
  color: var(--pine);
  line-height: 1.25;
}

.placard-desc {
  margin: 0;
  font-size: 13.5px;
  line-height: 1.55;
  color: var(--ink-secondary);
  text-wrap: pretty;
}

.placard-action {
  appearance: none;
  border: 0;
  border-top: 1px solid var(--rule);
  background: transparent;
  width: 100%;
  padding: var(--sp-3) var(--sp-4);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--sp-2);
  font-family: var(--font-sans);
  font-size: 14px;
  font-weight: 600;
  letter-spacing: 0.06em;
  color: var(--pine);
  cursor: pointer;
  transition: background 160ms var(--cn-ease), color 160ms var(--cn-ease);
}

.placard-action:hover {
  background: var(--pine);
  color: var(--ivory);
}

.placard-arrow {
  font-size: 16px;
  transition: transform 180ms ease;
}

.placard-action:hover .placard-arrow {
  transform: translateX(4px);
}

.card-fade-enter-active,
.card-fade-leave-active {
  transition: opacity 180ms ease, transform 180ms ease;
}

.card-fade-enter-from,
.card-fade-leave-to {
  opacity: 0;
  transform: translateY(8px);
}

/* ==================== 一体化苏式熏翠雕花屏风底栏（与 /tourist 同源材质与 24/16/8/4 体系，桌面严格对齐 32px 轨） ==================== */
.portal-dock-wrap {
  position: relative;
  isolation: isolate;
  z-index: 30;
  display: flex;
  flex-direction: column;
  align-items: stretch;
  gap: var(--sp-4);
  width: 100%;
  max-width: 1440px;
  margin-inline: auto;
  padding: 0 var(--sp-page) max(var(--sp-6), env(safe-area-inset-bottom));
  box-sizing: border-box;
}

.portal-dock-wrap::before {
  content: "";
  position: absolute;
  z-index: -1;
  inset: auto 0 0;
  height: 136px;
  background: linear-gradient(to bottom, transparent 0%, rgba(6, 15, 11, 0.40) 100%);
  pointer-events: none;
}

.scene-cue {
  align-self: center;
  margin: 0;
  padding: var(--sp-1) var(--sp-3);
  border-radius: 4px;
  background: rgba(12, 28, 22, 0.56);
  backdrop-filter: blur(8px);
  -webkit-backdrop-filter: blur(8px);
  font-size: 12px;
  line-height: 1.4;
  letter-spacing: 0.08em;
  color: rgba(255, 253, 246, 0.94);
  text-shadow: 0 1px 4px rgba(6, 15, 11, 0.72);
  transition: opacity 160ms ease;
}

.cue-mobile {
  display: none;
}

.portal-dock {
  pointer-events: auto;
  display: flex;
  flex-direction: row-reverse;
  align-items: stretch;
  background:
    var(--svg-corner-tl) top 4px left 4px / 16px 16px no-repeat,
    var(--svg-corner-tr) top 4px right 4px / 16px 16px no-repeat,
    var(--svg-corner-bl) bottom 4px left 4px / 14px 14px no-repeat,
    var(--svg-corner-br) bottom 4px right 4px / 14px 14px no-repeat,
    var(--svg-lattice) center / 48px 48px repeat,
    linear-gradient(170deg, rgba(14, 34, 27, 0.58) 0%, rgba(9, 23, 18, 0.76) 100%);
  backdrop-filter: blur(26px) saturate(185%) contrast(1.05);
  -webkit-backdrop-filter: blur(26px) saturate(185%) contrast(1.05);
  border: 1px solid rgba(224, 186, 122, 0.48);
  border-radius: 4px;
  box-shadow:
    0 18px 44px rgba(4, 11, 8, 0.38),
    inset 0 1px 0 rgba(255, 252, 244, 0.32);
  overflow: hidden;
  width: 100%;
}

/* 嵌玉式主入口按钮（与 /tourist「语音提问」统一暖玉金材质） */
.dock-primary {
  appearance: none;
  border: 1px solid rgba(235, 204, 145, 0.72);
  border-radius: 2px;
  margin: var(--sp-2);
  background:
    var(--svg-corner-tl) top 4px left 4px / 12px 12px no-repeat,
    var(--svg-corner-tr) top 4px right 4px / 12px 12px no-repeat,
    var(--svg-corner-bl) bottom 4px left 4px / 12px 12px no-repeat,
    var(--svg-corner-br) bottom 4px right 4px / 12px 12px no-repeat,
    linear-gradient(180deg, #eee6d3 0%, #d9ccb2 100%);
  color: #152b23;
  padding: var(--sp-3) var(--sp-6);
  display: inline-flex;
  align-items: center;
  gap: var(--sp-3);
  cursor: pointer;
  flex: 0 0 auto;
  min-width: 264px;
  box-shadow: 0 4px 16px rgba(4, 12, 9, 0.30), inset 0 1px 0 rgba(255, 253, 246, 0.78);
  transition: filter 160ms var(--cn-ease), transform 160ms var(--cn-ease);
}

.dock-primary:hover,
.dock-primary.is-focused {
  filter: brightness(1.04);
}

.primary-icon {
  width: 24px;
  height: 24px;
  color: #1c4335;
  flex: 0 0 auto;
}

.dock-primary-text {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: var(--sp-1);
  line-height: 1.2;
}

.dock-primary-text strong {
  font-family: var(--font-serif);
  font-size: 18px;
  font-weight: 400;
  font-synthesis: none;
  letter-spacing: 0.08em;
  color: #152b23;
}

.dock-primary-text small {
  font-size: 12px;
  color: #465b51;
  letter-spacing: 0.04em;
}

.dock-go-arrow {
  font-size: 16px;
  color: #1c4335;
  margin-left: auto;
  padding-left: var(--sp-2);
  transition: transform 180ms ease;
}

.dock-primary:hover .dock-go-arrow {
  transform: translateX(4px);
}

/* 共享 1px 金线窗棂隔断的五格功能索引 */
.dock-tools {
  flex: 1;
  min-width: 0;
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  align-items: stretch;
}

.dock-tool-btn {
  position: relative;
  appearance: none;
  border: 0;
  border-left: 1px solid var(--rule-gold);
  background: transparent;
  color: var(--ivory);
  padding: var(--sp-4);
  display: flex;
  align-items: center;
  justify-content: center;
  gap: var(--sp-2);
  cursor: pointer;
  white-space: nowrap;
  transition: background 150ms ease, color 150ms ease;
}

.dock-tool-btn::after {
  content: "";
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  height: 2px;
  background: var(--gold);
  transform: scaleX(0);
  transform-origin: left;
  transition: transform 200ms var(--cn-ease);
}

.dock-tool-btn:hover,
.dock-tool-btn.is-focused {
  background: rgba(207, 165, 98, 0.14);
}

.dock-tool-btn:hover::after,
.dock-tool-btn.is-focused::after {
  transform: scaleX(1);
}

.dock-icon {
  width: 20px;
  height: 20px;
  color: var(--gold);
  flex: 0 0 auto;
}

.dock-tool-btn:hover .dock-icon,
.dock-tool-btn.is-focused .dock-icon {
  color: #ffebc0;
}

.dock-tool-copy {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: var(--sp-1);
  line-height: 1.2;
}

.dock-tool-copy strong {
  font-family: var(--font-sans);
  font-size: 14px;
  font-weight: 500;
  letter-spacing: 0.04em;
  color: var(--ivory);
}

.dock-tool-copy small {
  font-size: 11.5px;
  color: var(--ivory-soft);
}

/* ==================== Tablet & Compact Desktop ==================== */
@media (max-width: 1180px) {
  .portal-overlay {
    --sp-page: var(--sp-6);
  }

  .dock-primary {
    min-width: 224px;
    padding: var(--sp-3) var(--sp-4);
  }

  .dock-tool-btn {
    padding: var(--sp-3) var(--sp-2);
    gap: var(--sp-1);
  }

  .tool-index {
    display: none;
  }
}

@media (max-width: 960px) {
  .dock-tool-copy small {
    display: none;
  }
}

/* ==================== Mobile Portrait Layout（严格对齐 24px 页边线，与 /tourist 统一） ==================== */
@media (max-width: 767px) {
  .portal-overlay {
    --sp-page: var(--sp-6);
  }

  .portal-topbar {
    padding: max(var(--sp-4), env(safe-area-inset-top)) var(--sp-page) 0;
    gap: var(--sp-2);
  }

  .hero-masthead {
    max-width: calc(100vw - 172px);
    padding-left: var(--sp-2);
  }

  .header-weather,
  .util-label,
  .util-desktop-only,
  .cue-desktop {
    display: none;
  }

  .masthead-title {
    font-size: clamp(14.5px, 4vw, 17px);
    letter-spacing: 0.04em;
    line-height: 1.25;
    white-space: nowrap;
  }

  .portal-header-actions {
    height: 40px;
  }

  .util-btn {
    padding: 0 var(--sp-3);
    font-size: 12.5px;
  }

  /* 空间地标签：严格 4px 间距与 4px/8px 内距 */
  .pin-card {
    padding: var(--sp-1) var(--sp-2);
    gap: var(--sp-1);
  }

  .spatial-pin.is-primary .pin-card {
    padding: var(--sp-2) var(--sp-3);
  }

  .pin-landmark {
    font-size: 13px;
  }

  .spatial-pin.is-primary .pin-landmark {
    font-size: 14px;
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
    font-size: 11.5px;
  }

  .pin-stem {
    height: 16px;
  }

  .spatial-pin.is-primary .pin-stem {
    height: 20px;
  }

  /* 展签卡片：处于底栏容器内正常流，严格对齐 24px 页边线、距底栏精确 16px */
  .focus-brief {
    width: 100%;
  }

  .placard-meta {
    padding: var(--sp-3) var(--sp-4);
  }

  .placard-body {
    padding: var(--sp-3) var(--sp-4);
    gap: var(--sp-2);
  }

  .placard-title {
    font-size: 20px;
  }

  .placard-desc {
    font-size: 13px;
    line-height: 1.5;
  }

  .placard-action {
    padding: var(--sp-3) var(--sp-4);
    font-size: 13.5px;
  }

  .cue-mobile {
    display: inline;
  }

  .portal-dock-wrap {
    padding: 0 var(--sp-page) max(var(--sp-6), env(safe-area-inset-bottom));
    gap: var(--sp-4);
  }

  .portal-dock {
    width: 100%;
    max-width: 100%;
    flex-direction: column;
    border-radius: 4px;
  }

  .dock-tools {
    width: 100%;
    display: grid;
    grid-template-columns: repeat(5, minmax(0, 1fr));
  }

  .dock-tool-btn {
    border-left: 0;
    border-right: 1px solid var(--rule-gold);
    flex-direction: column;
    justify-content: center;
    align-items: center;
    gap: var(--sp-1);
    padding: var(--sp-3) var(--sp-1);
    min-height: 60px;
  }

  .dock-tool-btn:last-child {
    border-right: 0;
  }

  .dock-tool-btn::after {
    top: 0;
    bottom: auto;
  }

  .tool-index {
    display: none;
  }

  .dock-icon {
    width: 20px;
    height: 20px;
  }

  .dock-tool-copy {
    align-items: center;
  }

  .dock-tool-copy strong {
    font-family: var(--font-sans);
    font-size: 12px;
    font-weight: 500;
    letter-spacing: 0.02em;
  }

  .dock-tool-copy small {
    display: none;
  }

  .dock-primary {
    width: calc(100% - var(--sp-4));
    min-width: 0;
    margin: var(--sp-2);
    padding: var(--sp-3) var(--sp-4);
    min-height: 52px;
    gap: var(--sp-2);
  }

  .dock-primary-text {
    flex: 1;
    min-width: 0;
    gap: var(--sp-1);
  }

  .dock-primary-text strong {
    font-size: 15.5px;
  }

  .dock-primary-text small {
    font-size: 11.5px;
  }

  .dock-go-arrow {
    margin-left: auto;
  }
}

/* Landscape short phones */
@media (max-height: 500px) and (orientation: landscape) {
  .scene-cue,
  .focus-brief {
    display: none;
  }

  .portal-topbar {
    padding: var(--sp-2) var(--sp-4) 0;
  }

  .portal-dock-wrap {
    padding: 0 var(--sp-4) var(--sp-2);
  }

  .dock-primary {
    padding: var(--sp-2) var(--sp-4);
    min-width: 0;
  }

  .dock-primary-text small {
    display: none;
  }
}
</style>
