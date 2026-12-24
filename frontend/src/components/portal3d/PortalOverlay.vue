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

    <!-- Museum Exhibition Placard Card (Matte Xuanzhi Paper + Fine 1px Sumi Ink Rules) -->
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

    <!-- Architectural Floorplan Index Dock (Matte Paper + Deep Sumi-Pine Focal Block) -->
    <footer class="portal-dock-wrap" :class="{ 'has-focus-brief': Boolean(activeEntry) }">
      <p class="scene-cue" aria-hidden="true">
        <span class="cue-desktop">拖拽环视山水 · 点击地标或下方导览索引进入 · 艺术示意非测绘地图</span>
        <span class="cue-mobile">滑动环视山水 · 点选地标开启导览</span>
      </p>

      <div class="portal-dock" role="navigation" aria-label="核心功能入口">
        <!-- Secondary Editorial Index Columns (Zero nested boxes, clean hairline grid) -->
        <div class="dock-tools">
          <button
            v-for="(tool, idx) in toolEntries"
            :key="tool.id"
            type="button"
            class="dock-tool-btn"
            :class="{ 'is-focused': focusedId === tool.id, 'is-offline': tool.isOfflineGame }"
            @mouseenter="$emit('focus', tool.id)"
            @mouseleave="$emit('focus', '')"
            @focus="$emit('focus', tool.id)"
            @click="$emit('dock-tool-click', tool.id)"
          >
            <span class="tool-index" aria-hidden="true">0{{ idx + 1 }}</span>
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
.portal-overlay {
  --font-serif: "Guide Name Serif", "Noto Serif SC", "Source Han Serif SC", "Songti SC", "STSong", serif;
  --font-sans: "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Noto Sans SC", system-ui, sans-serif;
  --paper: #f7f4ec;
  --paper-soft: rgba(247, 244, 236, 0.94);
  --paper-hover: #efeae0;
  --ink: #18231e;
  --ink-secondary: #4e5d55;
  --ink-muted: #76847d;
  --pine: #1b362d;
  --pine-hover: #142a22;
  --vermilion: #9f392c;
  --rule: rgba(24, 35, 30, 0.13);
  --rule-strong: rgba(24, 35, 30, 0.24);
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

.portal-overlay.is-entering {
  opacity: 0;
}

/* ==================== Top Editorial Bar ==================== */
.portal-topbar {
  position: relative;
  z-index: 30;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
  padding: max(22px, env(safe-area-inset-top)) clamp(20px, 3vw, 40px) 0;
}

/* Pure Architectural Print-Editorial Title */
.hero-masthead {
  position: relative;
  isolation: isolate;
  display: flex;
  align-items: center;
  pointer-events: auto;
}

.hero-masthead::before {
  content: "";
  position: absolute;
  inset: -40px -120px -56px -52px;
  z-index: -1;
  background: radial-gradient(
    ellipse 70% 66% at 24% 42%,
    rgba(16, 28, 23, 0.54) 0%,
    rgba(16, 28, 23, 0.2) 48%,
    transparent 74%
  );
  pointer-events: none;
}

.masthead-title {
  margin: 0;
  font-family: var(--font-serif);
  font-size: clamp(24px, 2.5vw, 36px);
  font-weight: 600;
  line-height: 1.15;
  letter-spacing: 0.11em;
  color: #fbf9f3;
  text-shadow: 0 2px 14px rgba(10, 20, 15, 0.62), 0 1px 2px rgba(10, 20, 15, 0.78);
}

/* Crisp Matte Paper Segmented Utility Toolbar */
.portal-header-actions {
  pointer-events: auto;
  display: inline-flex;
  align-items: center;
  height: 42px;
  background: var(--paper-soft);
  border: 1px solid var(--rule);
  border-radius: 5px;
  box-shadow: 0 8px 24px rgba(14, 24, 20, 0.12);
  color: var(--ink);
  overflow: hidden;
  flex-shrink: 0;
}

.util-btn {
  appearance: none;
  border: 0;
  background: transparent;
  color: var(--ink);
  height: 100%;
  padding: 0 15px;
  display: inline-flex;
  align-items: center;
  gap: 7px;
  font-size: 13px;
  font-weight: 500;
  letter-spacing: 0.06em;
  cursor: pointer;
  white-space: nowrap;
  transition: background 150ms ease, color 150ms ease;
}

.util-btn:hover {
  background: var(--paper-hover);
}

.music-toggle.is-active {
  color: var(--pine);
}

.util-divider {
  width: 1px;
  height: 18px;
  background: var(--rule);
  flex: 0 0 auto;
}

.header-weather {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 0 13px;
  font-size: 13px;
  color: var(--ink-secondary);
  white-space: nowrap;
}

.weather-dot {
  width: 7px;
  height: 7px;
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
  opacity: 0.42;
}

.pin-card {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 8px 15px;
  border-radius: 4px;
  background: rgba(247, 244, 236, 0.95);
  border: 1px solid rgba(24, 35, 30, 0.16);
  color: var(--ink);
  box-shadow: 0 8px 22px rgba(14, 24, 20, 0.16);
  white-space: nowrap;
  transition: transform 180ms ease, background 160ms ease, color 160ms ease, border-color 160ms ease;
}

.spatial-pin.is-primary .pin-card {
  background: var(--pine);
  border-color: var(--pine);
  color: var(--paper);
  padding: 9px 18px;
}

.pin-seal-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #d56552;
  flex: 0 0 auto;
}

.pin-landmark {
  font-family: var(--font-serif);
  font-size: 15px;
  font-weight: 600;
  letter-spacing: 0.07em;
}

.spatial-pin.is-primary .pin-landmark {
  font-size: 16px;
}

.pin-sep {
  opacity: 0.34;
  font-size: 12px;
}

.pin-module {
  font-size: 13px;
  letter-spacing: 0.04em;
  color: var(--ink-secondary);
}

.spatial-pin.is-primary .pin-module {
  color: rgba(247, 244, 236, 0.82);
}

.pin-stem {
  width: 1px;
  height: 24px;
  background: rgba(247, 244, 236, 0.88);
  box-shadow: 0 0 2px rgba(16, 28, 23, 0.45);
  transition: height 180ms ease;
}

.spatial-pin.is-primary .pin-stem {
  height: 28px;
}

.pin-anchor {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--paper);
  border: 1.5px solid var(--pine);
  box-shadow: 0 1px 4px rgba(14, 24, 20, 0.35);
}

.spatial-pin:hover .pin-card,
.spatial-pin.is-focused .pin-card {
  transform: translateY(-3px);
  background: var(--ink);
  border-color: var(--ink);
  color: var(--paper);
}

.spatial-pin:hover .pin-module,
.spatial-pin.is-focused .pin-module {
  color: rgba(247, 244, 236, 0.78);
}

.spatial-pin:hover .pin-stem,
.spatial-pin.is-focused .pin-stem {
  height: 29px;
}

/* ==================== Museum Exhibition Placard Card ==================== */
.focus-brief {
  position: absolute;
  left: clamp(20px, 3vw, 40px);
  bottom: 144px;
  z-index: 28;
  width: min(428px, calc(100vw - 40px));
  border-radius: 6px;
  background: var(--paper-soft);
  border: 1px solid var(--rule);
  box-shadow: 0 20px 48px rgba(14, 24, 20, 0.2);
  pointer-events: auto;
  overflow: hidden;
}

.placard-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 12px 18px;
  border-bottom: 1px solid var(--rule);
}

.placard-meta-left {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12.5px;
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
  color: var(--ink);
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
  width: 15px;
  height: 15px;
}

.placard-body {
  padding: 18px 20px 20px;
}

.placard-title {
  margin: 0 0 9px;
  font-family: var(--font-serif);
  font-size: 24px;
  font-weight: 600;
  letter-spacing: 0.08em;
  color: var(--ink);
  line-height: 1.25;
}

.placard-desc {
  margin: 0;
  font-size: 14.5px;
  line-height: 1.72;
  color: var(--ink-secondary);
}

.placard-action {
  appearance: none;
  border: 0;
  border-top: 1px solid var(--rule);
  background: transparent;
  width: 100%;
  padding: 14px 20px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 14.5px;
  font-weight: 600;
  letter-spacing: 0.08em;
  color: var(--pine);
  cursor: pointer;
  transition: background 160ms ease, color 160ms ease;
}

.placard-action:hover {
  background: var(--pine);
  color: var(--paper);
}

.placard-arrow {
  font-size: 16px;
  transition: transform 180ms ease;
}

.placard-action:hover .placard-arrow {
  transform: translateX(3px);
}

.card-fade-enter-active,
.card-fade-leave-active {
  transition: opacity 180ms ease, transform 180ms ease;
}

.card-fade-enter-from,
.card-fade-leave-to {
  opacity: 0;
  transform: translateY(6px);
}

/* ==================== Architectural Matte-Paper Bottom Index Bar ==================== */
.portal-dock-wrap {
  position: relative;
  isolation: isolate;
  z-index: 30;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
  padding: 12px clamp(16px, 2.2vw, 32px) max(22px, env(safe-area-inset-bottom));
}

.portal-dock-wrap::before {
  content: "";
  position: absolute;
  z-index: -1;
  inset: -28px 0 0;
  background: linear-gradient(to bottom, transparent 0%, rgba(12, 22, 18, 0.34) 68%, rgba(12, 22, 18, 0.52) 100%);
  pointer-events: none;
}

.scene-cue {
  margin: 0;
  font-size: 12.5px;
  letter-spacing: 0.1em;
  color: rgba(247, 244, 236, 0.9);
  text-shadow: 0 1px 6px rgba(10, 18, 14, 0.72);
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
  background: var(--paper-soft);
  border: 1px solid var(--rule);
  border-radius: 6px;
  box-shadow: 0 20px 48px rgba(12, 22, 18, 0.24);
  overflow: hidden;
  width: min(1240px, calc(100vw - 40px));
}

/* Primary Matte Deep Pine Focal Action */
.dock-primary {
  appearance: none;
  border: 0;
  background: var(--pine);
  color: var(--paper);
  padding: 16px 26px;
  display: inline-flex;
  align-items: center;
  gap: 14px;
  cursor: pointer;
  flex: 0 0 auto;
  min-width: 268px;
  transition: background 160ms ease;
}

.dock-primary:hover,
.dock-primary.is-focused {
  background: var(--pine-hover);
}

.primary-icon {
  width: 24px;
  height: 24px;
  color: rgba(247, 244, 236, 0.88);
  flex: 0 0 auto;
}

.dock-primary-text {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 2px;
  line-height: 1.24;
}

.dock-primary-text strong {
  font-family: var(--font-serif);
  font-size: 17px;
  font-weight: 600;
  letter-spacing: 0.08em;
  color: var(--paper);
}

.dock-primary-text small {
  font-size: 12.5px;
  color: rgba(247, 244, 236, 0.72);
  letter-spacing: 0.04em;
}

.dock-go-arrow {
  font-size: 17px;
  color: rgba(247, 244, 236, 0.86);
  margin-left: auto;
  padding-left: 8px;
  transition: transform 180ms ease;
}

.dock-primary:hover .dock-go-arrow {
  transform: translateX(3px);
}

/* Clean Hairline Architectural Module Strip */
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
  border-left: 1px solid var(--rule);
  background: transparent;
  color: var(--ink);
  padding: 15px 18px;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 11px;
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
  height: 2.5px;
  background: var(--pine);
  transform: scaleX(0);
  transform-origin: left;
  transition: transform 200ms ease;
}

.dock-tool-btn.is-offline::after {
  background: var(--vermilion);
}

.dock-tool-btn:hover,
.dock-tool-btn.is-focused {
  background: var(--paper-hover);
}

.dock-tool-btn:hover::after,
.dock-tool-btn.is-focused::after {
  transform: scaleX(1);
}

.tool-index {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 11px;
  color: var(--ink-muted);
  align-self: flex-start;
  margin-top: 2px;
}

.dock-tool-btn.is-focused .tool-index {
  color: var(--vermilion);
}

.dock-icon {
  width: 21px;
  height: 21px;
  color: var(--pine);
  flex: 0 0 auto;
}

.dock-tool-btn.is-offline .dock-icon {
  color: var(--vermilion);
}

.dock-tool-copy {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 2px;
  line-height: 1.24;
}

.dock-tool-copy strong {
  font-size: 15px;
  font-weight: 600;
  letter-spacing: 0.04em;
  color: var(--ink);
}

.dock-tool-copy small {
  font-size: 12.5px;
  color: var(--ink-muted);
}

/* ==================== Tablet & Compact Desktop ==================== */
@media (max-width: 1180px) {
  .portal-dock {
    width: calc(100vw - 32px);
  }

  .dock-primary {
    min-width: 224px;
    padding: 14px 18px;
  }

  .dock-tool-btn {
    padding: 13px 10px;
    gap: 8px;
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

/* ==================== Mobile Portrait Layout (390x844 / 430x932) ==================== */
@media (max-width: 767px) {
  .portal-topbar {
    padding: max(14px, env(safe-area-inset-top)) 12px 0;
    gap: 8px;
  }

  .hero-masthead {
    max-width: calc(100vw - 122px);
  }

  .header-weather,
  .util-label,
  .util-desktop-only,
  .cue-desktop {
    display: none;
  }

  .masthead-title {
    font-size: 19px;
    letter-spacing: 0.06em;
  }

  .portal-header-actions {
    height: 36px;
  }

  .util-btn {
    padding: 0 10px;
    font-size: 12px;
  }

  /* Readable spatial pins on narrow viewports */
  .pin-card {
    padding: 5px 10px;
    gap: 5px;
  }

  .spatial-pin.is-primary .pin-card {
    padding: 6px 12px;
  }

  .pin-landmark {
    font-size: 13px;
  }

  .spatial-pin.is-primary .pin-landmark {
    font-size: 13.5px;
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

  /* Spacious Xuanzhi museum placard above bottom dock */
  .focus-brief {
    left: 12px;
    right: 12px;
    width: auto;
    bottom: 162px;
  }

  .placard-meta {
    padding: 9px 14px;
  }

  .placard-meta-left {
    font-size: 11.5px;
  }

  .placard-body {
    padding: 13px 14px 14px;
  }

  .placard-title {
    font-size: 19px;
    margin-bottom: 5px;
  }

  .placard-desc {
    font-size: 13.5px;
    line-height: 1.62;
  }

  .placard-action {
    padding: 12px 14px;
    font-size: 13.5px;
  }

  .cue-mobile {
    display: inline;
  }

  .portal-dock-wrap {
    padding: 6px 12px max(12px, env(safe-area-inset-bottom));
    gap: 6px;
  }

  .portal-dock-wrap.has-focus-brief .scene-cue {
    opacity: 0;
    pointer-events: none;
  }

  .portal-dock {
    width: 100%;
    max-width: 100%;
    flex-direction: column;
    border-radius: 6px;
  }

  .dock-tools {
    width: 100%;
    display: grid;
    grid-template-columns: repeat(5, minmax(0, 1fr));
  }

  .dock-tool-btn {
    border-left: 0;
    border-right: 1px solid var(--rule);
    flex-direction: column;
    justify-content: center;
    align-items: center;
    gap: 5px;
    padding: 10px 2px 9px;
    min-height: 62px;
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
    font-size: 12px;
    letter-spacing: 0;
  }

  .dock-tool-copy small {
    display: none;
  }

  .dock-primary {
    width: 100%;
    min-width: 0;
    border-top: 1px solid rgba(24, 35, 30, 0.14);
    padding: 13px 16px;
    min-height: 56px;
  }

  .dock-primary-text {
    flex: 1;
    min-width: 0;
  }

  .dock-primary-text strong {
    font-size: 15.5px;
  }

  .dock-primary-text small {
    font-size: 12px;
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
    padding: 8px 16px 0;
  }

  .portal-dock-wrap {
    padding: 6px 14px 8px;
  }

  .dock-primary {
    padding: 8px 14px;
    min-width: 0;
  }

  .dock-primary-text small {
    display: none;
  }
}
</style>
