<template>
  <div class="portal-overlay" :class="{ 'is-intro': mode === 'intro', 'is-entering': mode === 'entering' }">
    <!-- Top Editorial Bar — aligned directly with ChatView courtyard-stage visual grammar -->
    <header class="portal-topbar">
      <div class="brand-cluster">
        <div class="portal-brand" aria-label="景区品牌标题">
          <GuideIcon name="landmark" class="brand-icon" />
          <strong>{{ brandName }}</strong>
        </div>
        <div class="stage-heading">
          <h1>灵山入境</h1>
          <p>{{ brandTagline }}</p>
        </div>
      </div>

      <!-- Unified Dark-Jade Header Actions Pill (mirrors ChatView .header-actions + GardenAtmosphere music toggle) -->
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

    <!-- Celadon-Parchment Focus Card — aligned directly with ChatView courtyard-stage sheet gradient -->
    <transition name="card-fade">
      <aside
        v-if="activeEntry && mode !== 'entering'"
        class="focus-brief"
        aria-live="polite"
      >
        <header class="focus-brief-head">
          <span class="focus-kicker">{{ activeEntry.landmarkName }} · {{ activeEntry.landmarkSub }}</span>
          <span class="focus-badge" :class="{ 'focus-badge--offline': activeEntry.isOfflineGame }">{{ activeEntry.title }}</span>
        </header>
        <div class="focus-brief-body">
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

    <!-- Borderless Deep-Jade Bottom Scrim Dock — aligned directly with ChatView courtyard-stage guide-dock -->
    <footer class="portal-dock-wrap" :class="{ 'has-focus-brief': Boolean(activeEntry) }">
      <p class="scene-cue" aria-hidden="true">
        <span class="cue-desktop">拖拽环视山水 · 点击地标或下方入口开启导览 · 艺术示意非测绘地图</span>
        <span class="cue-mobile">滑动环视灵山 · 点选地标进入导览</span>
      </p>

      <div class="portal-dock" role="navigation" aria-label="核心功能入口">
        <!-- Secondary Dynamically Configured Tools + Offline Mountain Trail Runner -->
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

        <!-- Primary Luminous Jade-Ivory CTA (exact main-page voice-primary surface grammar) -->
        <button
          type="button"
          class="dock-primary"
          :class="{ 'is-focused': focusedId === primaryEntry.id }"
          @mouseenter="$emit('focus', primaryEntry.id)"
          @mouseleave="$emit('focus', '')"
          @focus="$emit('focus', primaryEntry.id)"
          @click="$emit('enter', primaryEntry.id)"
        >
          <GuideIcon :name="primaryEntry.icon" class="dock-icon" />
          <span class="dock-primary-text">
            <strong>{{ primaryEntry.ctaTitle }}</strong>
            <small>灵山大佛 · 实时语音伴游</small>
          </span>
          <span class="dock-go" aria-hidden="true">开启</span>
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

/* ==================== Top Header (Aligned with ChatView Courtyard-Stage) ==================== */
.portal-topbar {
  position: relative;
  z-index: 30;
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  padding: max(14px, env(safe-area-inset-top)) clamp(16px, 2.4vw, 30px) 0;
}

.brand-cluster {
  position: relative;
  isolation: isolate;
  display: flex;
  flex-direction: column;
  gap: 4px;
  pointer-events: auto;
}

/* Soft localized radial ink-green scrim matching .tourist-page.courtyard-stage .guide-brand::before */
.brand-cluster::before {
  content: "";
  position: absolute;
  inset: -32px -120px -64px -44px;
  z-index: -1;
  background: radial-gradient(ellipse 68% 64% at 24% 36%, rgba(16, 29, 22, 0.62) 0%, rgba(16, 29, 22, 0.28) 44%, transparent 72%);
  pointer-events: none;
}

.portal-brand {
  display: inline-flex;
  align-items: center;
  gap: 9px;
  color: #fffbed;
  text-shadow: 0 1px 4px #0a1710, 0 2px 12px #0a1710;
}

.brand-icon {
  width: 21px;
  height: 21px;
  color: #d8e5c9;
  filter: drop-shadow(0 1px 3px #0e1c13);
}

.portal-brand strong {
  font-size: 17.5px;
  font-weight: 600;
  letter-spacing: 0.08em;
}

.stage-heading {
  display: flex;
  align-items: baseline;
  gap: 10px;
  padding-left: 2px;
  text-shadow: 0 1px 3px #0a1710, 0 2px 12px #0a1710cc;
}

.stage-heading h1 {
  margin: 0;
  font-family: var(--portal-display-font);
  font-size: clamp(24px, 2.4vw, 34px);
  font-weight: 600;
  line-height: 1.15;
  letter-spacing: 0.1em;
  color: #fffdf3;
}

.stage-heading p {
  margin: 0;
  font-size: 12.5px;
  letter-spacing: 0.08em;
  color: #e6eee4;
}

/* Unified Dark-Jade Header Actions Capsule (exact ChatView .header-actions DNA) */
.portal-header-actions {
  pointer-events: auto;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 44px;
  padding: 4px 10px;
  border-radius: 999px;
  border: 1px solid rgba(255, 255, 255, 0.16);
  background: linear-gradient(118deg, rgba(21, 39, 30, 0.88), rgba(21, 39, 30, 0.68));
  color: #f4f6ef;
  font-size: 13px;
  backdrop-filter: blur(12px);
  -webkit-backdrop-filter: blur(12px);
}

.music-toggle {
  appearance: none;
  border: 0;
  background: transparent;
  color: #d0d9ce;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 36px;
  padding: 0 9px;
  border-radius: 999px;
  font-size: 12.5px;
  letter-spacing: 0.04em;
  cursor: pointer;
  transition: background 160ms ease, color 160ms ease;
}

.music-toggle[aria-pressed="true"] {
  color: #d9edb9;
}

.music-toggle:hover {
  background: rgba(255, 255, 255, 0.1);
}

.header-sep {
  width: 1px;
  height: 16px;
  background: rgba(227, 244, 229, 0.22);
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
  background: rgba(255, 255, 255, 0.12);
  color: #ffffff;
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
  opacity: 0.48;
}

.pin-card {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 12px;
  border-radius: 999px;
  background: rgba(18, 36, 27, 0.84);
  border: 1px solid rgba(220, 231, 215, 0.34);
  color: #f4f6ef;
  box-shadow: 0 8px 22px rgba(8, 20, 15, 0.28);
  backdrop-filter: blur(10px);
  -webkit-backdrop-filter: blur(10px);
  white-space: nowrap;
  transition: transform 200ms cubic-bezier(0.22, 1, 0.36, 1), background 200ms ease, border-color 200ms ease, color 200ms ease;
}

.spatial-pin.is-primary .pin-card {
  background: rgba(16, 36, 27, 0.92);
  border-color: rgba(226, 193, 122, 0.72);
  padding: 7px 14px;
}

.spatial-pin.is-offline .pin-card {
  border-color: rgba(232, 158, 124, 0.56);
}

.pin-landmark {
  font-family: var(--portal-display-font);
  font-size: 13.5px;
  font-weight: 600;
  letter-spacing: 0.08em;
  color: #fffdf5;
}

.pin-sep {
  opacity: 0.45;
  font-size: 11px;
}

.pin-module {
  font-size: 12px;
  letter-spacing: 0.04em;
  color: #cde0d2;
}

.spatial-pin.is-primary .pin-module {
  color: #ebd08f;
}

.spatial-pin.is-offline .pin-module {
  color: #f3c6a8;
}

.pin-stem {
  width: 1px;
  height: 22px;
  background: linear-gradient(180deg, rgba(220, 231, 215, 0.88), rgba(220, 231, 215, 0.14));
  transition: height 200ms ease;
}

.spatial-pin.is-primary .pin-stem {
  height: 26px;
  background: linear-gradient(180deg, #e7c272, rgba(231, 194, 114, 0.16));
}

.pin-anchor {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #f2f4e3;
  border: 2px solid #315d50;
  box-shadow: 0 0 0 3px rgba(242, 244, 227, 0.28);
}

.spatial-pin.is-primary .pin-anchor {
  border-color: #c99a44;
}

.spatial-pin:hover .pin-card,
.spatial-pin.is-focused .pin-card {
  transform: translateY(-4px);
  background: linear-gradient(180deg, #f2f5ec, #dce7da);
  border-color: #315d50;
  color: #1d352a;
}

.spatial-pin:hover .pin-landmark,
.spatial-pin.is-focused .pin-landmark {
  color: #193227;
}

.spatial-pin:hover .pin-module,
.spatial-pin.is-focused .pin-module {
  color: #315d50;
}

.spatial-pin:hover .pin-stem,
.spatial-pin.is-focused .pin-stem {
  height: 28px;
}

/* ==================== Celadon-Parchment Focus Card (Matches Main Page Sheets) ==================== */
.focus-brief {
  position: absolute;
  left: clamp(16px, 2.4vw, 30px);
  bottom: 138px;
  z-index: 28;
  width: min(352px, calc(100vw - 32px));
  border-radius: 16px;
  overflow: hidden;
  background: linear-gradient(155deg, #f2f5ec, #e0eae2);
  border: 1px solid rgba(199, 215, 203, 0.78);
  color: #26332f;
  box-shadow: 0 18px 44px rgba(13, 27, 22, 0.28);
  pointer-events: auto;
}

.focus-brief-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 11px 16px;
  background: linear-gradient(110deg, #dce9db, rgba(238, 243, 233, 0.72));
  border-bottom: 1px solid rgba(38, 51, 47, 0.1);
}

.focus-kicker {
  font-family: var(--portal-display-font);
  font-size: 13.5px;
  font-weight: 600;
  color: #203b31;
  letter-spacing: 0.05em;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.focus-badge {
  font-size: 11.5px;
  padding: 2px 9px;
  border-radius: 999px;
  background: rgba(49, 93, 80, 0.12);
  color: #264d41;
  letter-spacing: 0.04em;
  white-space: nowrap;
  flex-shrink: 0;
}

.focus-badge--offline {
  background: rgba(180, 70, 47, 0.13);
  color: #963623;
}

.focus-brief-body {
  padding: 12px 16px 14px;
}

.focus-desc {
  margin: 0 0 12px;
  font-size: 13px;
  line-height: 1.65;
  color: #465850;
}

.focus-enter-btn {
  appearance: none;
  border: 0;
  border-radius: 999px;
  background: #315d50;
  color: #f6f9f4;
  padding: 7px 14px;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12.5px;
  font-weight: 600;
  letter-spacing: 0.06em;
  cursor: pointer;
  transition: background 180ms ease, transform 180ms ease;
}

.focus-enter-btn:hover {
  background: #244a3f;
  transform: translateY(-1px);
}

.focus-enter-btn:hover .enter-arrow {
  transform: translateX(3px);
}

.enter-arrow {
  transition: transform 180ms ease;
}

.card-fade-enter-active,
.card-fade-leave-active {
  transition: opacity 200ms ease, transform 200ms ease;
}

.card-fade-enter-from,
.card-fade-leave-to {
  opacity: 0;
  transform: translateY(8px);
}

/* ==================== Borderless Deep-Jade Bottom Dock (Exact ChatView Courtyard Scrim) ==================== */
.portal-dock-wrap {
  position: relative;
  isolation: isolate;
  z-index: 30;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  padding: 18px clamp(12px, 2vw, 24px) max(16px, env(safe-area-inset-bottom));
}

.portal-dock-wrap::before {
  content: "";
  position: absolute;
  z-index: -1;
  inset: -26px 0 0;
  background: linear-gradient(
    to bottom,
    transparent 0%,
    rgba(11, 23, 18, 0.56) 28%,
    rgba(11, 23, 18, 0.82) 68%,
    rgba(11, 23, 18, 0.93) 100%
  );
  pointer-events: none;
}

.scene-cue {
  margin: 0;
  font-size: 12px;
  letter-spacing: 0.08em;
  color: rgba(224, 237, 227, 0.88);
  text-shadow: 0 1px 4px rgba(7, 18, 12, 0.8);
  transition: opacity 180ms ease;
}

.cue-mobile {
  display: none;
}

.portal-dock {
  pointer-events: auto;
  width: min(100%, 920px);
  display: flex;
  flex-direction: row-reverse;
  align-items: center;
  justify-content: center;
  gap: 14px;
}

/* Primary luminous jade-ivory pill matching .tourist-page.courtyard-stage .voice-primary */
.dock-primary {
  appearance: none;
  border: 0;
  border-radius: 999px;
  background: linear-gradient(180deg, #f2f4e3 0%, #dce7d1 55%, #cedcc3 100%);
  color: #19392c;
  min-height: 52px;
  padding: 8px 18px;
  display: inline-flex;
  align-items: center;
  gap: 10px;
  cursor: pointer;
  flex: 0 0 auto;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.72), 0 8px 24px rgba(4, 16, 13, 0.32);
  transition: transform 180ms ease, box-shadow 180ms ease, filter 180ms ease;
}

.dock-primary:hover,
.dock-primary.is-focused {
  transform: translateY(-1px);
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.84), 0 12px 28px rgba(4, 16, 13, 0.42);
  filter: brightness(1.03);
}

.dock-primary-text {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  line-height: 1.22;
}

.dock-primary-text strong {
  font-family: var(--portal-display-font);
  font-size: 15.5px;
  font-weight: 600;
  letter-spacing: 0.06em;
}

.dock-primary-text small {
  font-size: 11px;
  color: #365948;
  letter-spacing: 0.03em;
}

.dock-go {
  font-size: 12px;
  font-weight: 600;
  padding: 4px 10px;
  border-radius: 999px;
  background: rgba(25, 57, 44, 0.12);
  color: #19392c;
  letter-spacing: 0.06em;
}

/* Borderless secondary tool bar matching .tourist-page.courtyard-stage .tool-dock */
.dock-tools {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 4px 0;
  border-block: 1px solid rgba(227, 244, 229, 0.22);
}

.dock-tool-btn {
  appearance: none;
  border: 0;
  background: transparent;
  color: #f4f6ef;
  border-radius: 8px;
  min-height: 46px;
  padding: 6px 12px;
  display: inline-flex;
  align-items: center;
  gap: 8px;
  cursor: pointer;
  white-space: nowrap;
  text-shadow: 0 1px 4px #07120c;
  transition: background 160ms ease, color 160ms ease;
}

.dock-tool-btn .dock-icon {
  color: #b9ddc8;
}

.dock-tool-btn.is-offline .dock-icon {
  color: #f0c29e;
}

.dock-tool-btn:hover,
.dock-tool-btn.is-focused {
  background: rgba(227, 244, 229, 0.13);
  color: #ffffff;
}

.dock-tool-btn.is-focused .dock-tool-copy strong {
  text-decoration: underline;
  text-decoration-color: rgba(208, 229, 212, 0.72);
  text-underline-offset: 0.24em;
}

.dock-tool-copy {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  line-height: 1.2;
}

.dock-tool-copy strong {
  font-size: 13.5px;
  font-weight: 600;
  letter-spacing: 0.04em;
}

.dock-tool-copy small {
  font-size: 11px;
  color: rgba(206, 224, 210, 0.78);
}

.dock-icon {
  width: 19px;
  height: 19px;
  flex: 0 0 auto;
}

/* ==================== Tablet & Compact Desktop ==================== */
@media (max-width: 1080px) {
  .dock-tool-btn {
    padding: 6px 9px;
  }

  .dock-tool-copy small {
    display: none;
  }

  .stage-heading p {
    display: none;
  }
}

/* ==================== Dedicated Mobile Portrait Layout (390x844 / 430x932) ==================== */
@media (max-width: 767px) {
  .portal-topbar {
    padding: max(12px, env(safe-area-inset-top)) 12px 0;
    gap: 8px;
  }

  .portal-brand strong {
    font-size: 15.5px;
  }

  .brand-icon {
    width: 18px;
    height: 18px;
  }

  .stage-heading h1 {
    font-size: 21px;
  }

  .stage-heading p,
  .header-weather,
  .weather-extra,
  .music-label,
  .header-action-btn--desktop,
  .cue-desktop {
    display: none;
  }

  .portal-header-actions {
    min-height: 40px;
    padding: 2px 6px;
    gap: 2px;
  }

  .music-toggle {
    min-width: 38px;
    justify-content: center;
    padding: 0 6px;
  }

  .header-action-btn {
    padding: 0 8px;
    font-size: 12px;
  }

  /* Compact non-overlapping spatial pins on narrow portrait viewports */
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

  .focus-brief {
    left: 12px;
    right: 12px;
    width: auto;
    bottom: 162px;
  }

  .focus-brief-head {
    padding: 9px 13px;
  }

  .focus-brief-body {
    padding: 10px 13px 12px;
  }

  .focus-desc {
    font-size: 12.5px;
    margin-bottom: 9px;
  }

  .cue-mobile {
    display: inline;
  }

  .portal-dock-wrap {
    padding: 12px 12px max(12px, env(safe-area-inset-bottom));
    gap: 6px;
  }

  .portal-dock-wrap.has-focus-brief .scene-cue {
    opacity: 0;
    pointer-events: none;
  }

  .portal-dock {
    width: 100%;
    flex-direction: column;
    align-items: stretch;
    gap: 8px;
  }

  .dock-tools {
    width: 100%;
    display: grid;
    grid-template-columns: repeat(5, minmax(0, 1fr));
    gap: 2px;
    padding: 4px 0;
  }

  .dock-tool-btn {
    flex-direction: column;
    justify-content: center;
    align-items: center;
    gap: 4px;
    padding: 6px 2px;
    min-height: 54px;
  }

  .dock-tool-copy {
    align-items: center;
  }

  .dock-tool-copy strong {
    font-size: 11.5px;
    letter-spacing: 0;
  }

  .dock-tool-copy small {
    display: none;
  }

  .dock-primary {
    width: 100%;
    justify-content: space-between;
    padding: 9px 16px;
    min-height: 52px;
  }
}

/* Landscape short phones */
@media (max-height: 500px) and (orientation: landscape) {
  .stage-heading,
  .scene-cue,
  .focus-brief {
    display: none;
  }

  .portal-topbar {
    padding: 8px 16px 0;
  }

  .portal-dock-wrap {
    padding: 8px 14px 10px;
  }

  .dock-primary {
    min-height: 44px;
    padding: 6px 14px;
  }

  .dock-primary-text small {
    display: none;
  }
}
</style>
