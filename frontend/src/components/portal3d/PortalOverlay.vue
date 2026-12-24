<template>
  <div class="portal-overlay" :class="{ 'is-intro': mode === 'intro', 'is-entering': mode === 'entering' }">
    <!-- Subtle editorial top vignette for crisp typography contrast without darkening the sky -->
    <div class="top-veil" aria-hidden="true"></div>
    <div class="bottom-veil" aria-hidden="true"></div>

    <!-- Top Editorial Bar -->
    <header class="portal-topbar">
      <div class="brand-lockup">
        <span class="brand-seal" aria-hidden="true">灵</span>
        <div class="brand-copy">
          <div class="brand-title-row">
            <h1>{{ brandName }}</h1>
            <span class="brand-divider" aria-hidden="true"></span>
            <span class="brand-sub">灵山入境</span>
          </div>
          <p class="brand-tagline">{{ brandTagline }}</p>
        </div>
      </div>

      <div class="topbar-utilities">
        <div v-if="weatherCaption" class="weather-note" :title="weatherColorLabel || undefined">
          <i class="weather-dot" :style="{ background: scenicColorHex }" aria-hidden="true"></i>
          <span>{{ weatherCaption }}</span>
          <span v-if="weatherColorLabel" class="weather-extra">· {{ weatherColorLabel }}</span>
        </div>

        <button
          v-if="mode === 'intro'"
          type="button"
          class="quiet-btn"
          @click="$emit('skip-intro')"
        >
          跳过开场
        </button>
        <template v-else-if="mode === 'interactive'">
          <button
            type="button"
            class="quiet-btn"
            title="重置全景视角"
            @click="$emit('reset-view')"
          >
            全景复位
          </button>
          <button
            type="button"
            class="quiet-btn quiet-btn--desktop"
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

    <!-- Subtle Contextual Landmark Preview Strip (only when hovering/selecting a landmark) -->
    <transition name="card-fade">
      <aside
        v-if="activeEntry && mode !== 'entering'"
        class="focus-brief"
        aria-live="polite"
      >
        <div class="focus-brief-head">
          <span class="focus-kicker">{{ activeEntry.landmarkName }} · {{ activeEntry.landmarkSub }}</span>
          <span class="focus-badge">{{ activeEntry.title }}</span>
        </div>
        <p class="focus-desc">{{ activeEntry.description }}</p>
        <button
          type="button"
          class="focus-enter-link"
          @click="$emit('enter', activeEntry.id)"
        >
          <span>{{ activeEntry.actionLabel }}</span>
          <span class="enter-arrow" aria-hidden="true">→</span>
        </button>
      </aside>
    </transition>

    <!-- Bottom Navigation Dock (Desktop & Dedicated Mobile Layout) -->
    <footer class="portal-dock-wrap" :class="{ 'has-focus-brief': Boolean(activeEntry) }">
      <p class="scene-cue" aria-hidden="true">
        <span class="cue-desktop">拖拽环视山水 · 点击地标或下方入口开启导览 · 艺术示意非测绘地图</span>
        <span class="cue-mobile">滑动环视灵山 · 点选地标进入导览</span>
      </p>

      <div class="portal-dock" role="navigation" aria-label="核心功能入口">
        <!-- Primary Center Action: AI 数字人导游 -->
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
          <span class="dock-go" aria-hidden="true">进入</span>
        </button>

        <span class="dock-rule" aria-hidden="true"></span>

        <!-- Secondary Dynamically Configured Modules -->
        <div class="dock-tools">
          <button
            v-for="tool in toolEntries"
            :key="tool.id"
            type="button"
            class="dock-tool-btn"
            :class="{ 'is-focused': focusedId === tool.id }"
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
});

defineEmits([
  "skip-intro",
  "replay-intro",
  "reset-view",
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
  position: absolute;
  inset: 0;
  pointer-events: none;
  z-index: 10;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  font-family: "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Noto Sans SC", system-ui, sans-serif;
  color: #1f332b;
  transition: opacity 420ms ease;
}

.portal-overlay.is-entering {
  opacity: 0;
}

.top-veil {
  position: absolute;
  inset: 0 0 auto 0;
  height: 150px;
  background: linear-gradient(180deg, rgba(236, 230, 218, 0.72) 0%, rgba(236, 230, 218, 0.24) 55%, rgba(236, 230, 218, 0) 100%);
  pointer-events: none;
}

.bottom-veil {
  position: absolute;
  inset: auto 0 0 0;
  height: 185px;
  background: linear-gradient(0deg, rgba(24, 44, 39, 0.56) 0%, rgba(24, 44, 39, 0.2) 52%, rgba(24, 44, 39, 0) 100%);
  pointer-events: none;
}

/* ==================== Top Editorial Bar ==================== */
.portal-topbar {
  position: relative;
  z-index: 30;
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  padding: max(22px, env(safe-area-inset-top)) 32px 0;
}

.brand-lockup {
  display: flex;
  align-items: center;
  gap: 14px;
  pointer-events: auto;
}

.brand-seal {
  display: grid;
  place-items: center;
  width: 38px;
  height: 38px;
  border-radius: 6px;
  background: #8f322b;
  color: #f8f2e4;
  font-family: "Songti SC", "STSong", "Noto Serif SC", "Source Han Serif SC", serif;
  font-size: 20px;
  font-weight: 600;
  letter-spacing: 0.04em;
  box-shadow: 0 6px 18px rgba(45, 34, 24, 0.18), inset 0 0 0 1px rgba(248, 242, 228, 0.34);
  flex: 0 0 auto;
}

.brand-title-row {
  display: flex;
  align-items: center;
  gap: 10px;
}

.brand-copy h1 {
  margin: 0;
  font-family: "Songti SC", "STSong", "Noto Serif SC", "Source Han Serif SC", Georgia, serif;
  font-size: clamp(21px, 2.2vw, 28px);
  font-weight: 600;
  letter-spacing: 0.14em;
  line-height: 1.15;
  color: #192d26;
  text-shadow: 0 1px 12px rgba(248, 244, 236, 0.72);
}

.brand-divider {
  width: 1px;
  height: 16px;
  background: rgba(31, 51, 43, 0.28);
}

.brand-sub {
  font-family: "Songti SC", "STSong", "Noto Serif SC", serif;
  font-size: 13px;
  letter-spacing: 0.22em;
  color: #465e55;
}

.brand-tagline {
  margin: 4px 0 0;
  font-size: 12.5px;
  letter-spacing: 0.12em;
  color: #3f554c;
  text-shadow: 0 1px 8px rgba(248, 244, 236, 0.8);
}

.topbar-utilities {
  display: flex;
  align-items: center;
  gap: 10px;
  pointer-events: auto;
}

.weather-note {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 6px 12px;
  border-radius: 999px;
  background: rgba(248, 244, 235, 0.78);
  border: 1px solid rgba(45, 90, 75, 0.16);
  color: #274036;
  font-size: 12.5px;
  letter-spacing: 0.04em;
  backdrop-filter: blur(8px);
}

.weather-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  flex: 0 0 auto;
}

.quiet-btn {
  appearance: none;
  border: 1px solid rgba(31, 51, 43, 0.2);
  background: rgba(248, 244, 235, 0.8);
  color: #1f332b;
  padding: 7px 14px;
  border-radius: 999px;
  font-size: 12.5px;
  letter-spacing: 0.08em;
  cursor: pointer;
  backdrop-filter: blur(8px);
  transition: background 180ms ease, border-color 180ms ease, transform 180ms ease;
}

.quiet-btn:hover {
  background: rgba(255, 252, 245, 0.96);
  border-color: rgba(185, 138, 60, 0.55);
  transform: translateY(-1px);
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
  transition: opacity 240ms ease;
}

.spatial-pin.is-dimmed {
  opacity: 0.54;
}

.pin-card {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 12px;
  border-radius: 999px;
  background: rgba(248, 244, 236, 0.88);
  border: 1px solid rgba(36, 68, 57, 0.22);
  box-shadow: 0 8px 22px rgba(24, 42, 37, 0.16);
  backdrop-filter: blur(10px);
  white-space: nowrap;
  transition: transform 220ms cubic-bezier(0.22, 1, 0.36, 1), background 220ms ease, border-color 220ms ease, box-shadow 220ms ease;
}

.spatial-pin.is-primary .pin-card {
  background: rgba(28, 56, 47, 0.9);
  border-color: rgba(218, 176, 98, 0.65);
  color: #f8f1e2;
  padding: 7px 14px;
}

.pin-landmark {
  font-family: "Songti SC", "STSong", "Noto Serif SC", serif;
  font-size: 13.5px;
  font-weight: 600;
  letter-spacing: 0.08em;
  color: inherit;
}

.pin-sep {
  opacity: 0.45;
  font-size: 11px;
}

.pin-module {
  font-size: 12px;
  letter-spacing: 0.05em;
  color: #5b6d64;
}

.spatial-pin.is-primary .pin-module {
  color: #e9c983;
}

.pin-stem {
  width: 1px;
  height: 22px;
  background: linear-gradient(180deg, rgba(214, 171, 90, 0.9), rgba(248, 244, 236, 0.2));
  transition: height 220ms ease;
}

.spatial-pin.is-primary .pin-stem {
  height: 28px;
  background: linear-gradient(180deg, #e5bd6c, rgba(229, 189, 108, 0.18));
}

.pin-anchor {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #f5ecd8;
  border: 2px solid #b98a3c;
  box-shadow: 0 0 0 3px rgba(245, 236, 216, 0.32);
}

.spatial-pin:hover .pin-card,
.spatial-pin.is-focused .pin-card {
  transform: translateY(-4px);
  border-color: #c89842;
  background: rgba(255, 252, 245, 0.98);
  box-shadow: 0 12px 28px rgba(24, 42, 37, 0.24);
}

.spatial-pin.is-primary:hover .pin-card,
.spatial-pin.is-primary.is-focused .pin-card {
  background: #1c3a30;
  border-color: #e9c372;
}

.spatial-pin:hover .pin-stem,
.spatial-pin.is-focused .pin-stem {
  height: 28px;
}

/* ==================== Focus Brief Card ==================== */
.focus-brief {
  position: absolute;
  left: 32px;
  bottom: 126px;
  z-index: 28;
  width: min(350px, calc(100vw - 64px));
  padding: 16px 18px;
  border-radius: 14px;
  background: rgba(248, 244, 236, 0.92);
  border: 1px solid rgba(196, 155, 76, 0.36);
  box-shadow: 0 18px 40px rgba(20, 38, 32, 0.22);
  backdrop-filter: blur(12px);
  pointer-events: auto;
}

.focus-brief-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 6px;
}

.focus-kicker {
  font-family: "Songti SC", "STSong", "Noto Serif SC", serif;
  font-size: 13.5px;
  font-weight: 600;
  color: #1d352d;
  letter-spacing: 0.06em;
}

.focus-badge {
  font-size: 11.5px;
  padding: 2px 9px;
  border-radius: 999px;
  background: rgba(45, 90, 75, 0.11);
  color: #245042;
  letter-spacing: 0.04em;
  white-space: nowrap;
  flex-shrink: 0;
}

.focus-desc {
  margin: 0 0 10px;
  font-size: 13px;
  line-height: 1.62;
  color: #445850;
}

.focus-enter-link {
  appearance: none;
  border: none;
  background: none;
  padding: 0;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: #8f6420;
  font-size: 13px;
  font-weight: 600;
  letter-spacing: 0.06em;
  cursor: pointer;
}

.focus-enter-link:hover .enter-arrow {
  transform: translateX(3px);
}

.enter-arrow {
  transition: transform 180ms ease;
}

.card-fade-enter-active,
.card-fade-leave-active {
  transition: opacity 220ms ease, transform 220ms ease;
}

.card-fade-enter-from,
.card-fade-leave-to {
  opacity: 0;
  transform: translateY(8px);
}

/* ==================== Bottom Editorial Dock ==================== */
.portal-dock-wrap {
  position: relative;
  z-index: 30;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
  padding: 0 24px max(22px, env(safe-area-inset-bottom));
}

.scene-cue {
  margin: 0;
  font-size: 12px;
  letter-spacing: 0.1em;
  color: rgba(246, 242, 232, 0.86);
  text-shadow: 0 1px 6px rgba(16, 30, 26, 0.55);
}

.cue-mobile {
  display: none;
}

.portal-dock {
  pointer-events: auto;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 10px;
  border-radius: 18px;
  background: rgba(247, 243, 234, 0.9);
  border: 1px solid rgba(255, 255, 255, 0.56);
  box-shadow: 0 16px 42px rgba(18, 35, 30, 0.28);
  backdrop-filter: blur(14px);
  max-width: min(980px, calc(100vw - 32px));
}

.dock-primary {
  appearance: none;
  border: 1px solid rgba(226, 186, 102, 0.45);
  background: linear-gradient(135deg, #1d4034 0%, #2a5647 100%);
  color: #faf5ea;
  border-radius: 13px;
  padding: 10px 16px;
  display: inline-flex;
  align-items: center;
  gap: 11px;
  cursor: pointer;
  flex: 0 0 auto;
  box-shadow: 0 8px 20px rgba(24, 53, 43, 0.26);
  transition: transform 180ms ease, box-shadow 180ms ease, filter 180ms ease;
}

.dock-primary:hover,
.dock-primary.is-focused {
  transform: translateY(-2px);
  box-shadow: 0 12px 26px rgba(24, 53, 43, 0.34);
  filter: brightness(1.06);
}

.dock-primary-text {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  line-height: 1.25;
}

.dock-primary-text strong {
  font-family: "Songti SC", "STSong", "Noto Serif SC", serif;
  font-size: 15px;
  font-weight: 600;
  letter-spacing: 0.08em;
}

.dock-primary-text small {
  font-size: 11px;
  color: rgba(238, 215, 165, 0.9);
  letter-spacing: 0.04em;
}

.dock-go {
  font-size: 12px;
  padding: 4px 10px;
  border-radius: 999px;
  background: rgba(232, 194, 114, 0.22);
  color: #f4d898;
  letter-spacing: 0.08em;
  margin-left: 4px;
}

.dock-rule {
  width: 1px;
  height: 34px;
  background: rgba(31, 51, 43, 0.14);
  flex: 0 0 auto;
}

.dock-tools {
  display: flex;
  align-items: center;
  gap: 6px;
}

.dock-tool-btn {
  appearance: none;
  border: 1px solid transparent;
  background: transparent;
  color: #21372f;
  border-radius: 12px;
  padding: 9px 13px;
  display: inline-flex;
  align-items: center;
  gap: 9px;
  cursor: pointer;
  white-space: nowrap;
  transition: background 180ms ease, border-color 180ms ease, transform 180ms ease;
}

.dock-tool-btn:hover,
.dock-tool-btn.is-focused {
  background: rgba(45, 90, 75, 0.09);
  border-color: rgba(196, 155, 76, 0.42);
  transform: translateY(-1px);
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
  color: #63756c;
}

.dock-icon {
  width: 19px;
  height: 19px;
  flex: 0 0 auto;
}

/* ==================== Tablet & Compact Desktop ==================== */
@media (max-width: 1040px) {
  .portal-topbar {
    padding: max(16px, env(safe-area-inset-top)) 20px 0;
  }

  .focus-brief {
    left: 20px;
    bottom: 122px;
  }

  .dock-tool-btn {
    padding: 8px 10px;
  }

  .dock-tool-copy small {
    display: none;
  }
}

/* ==================== Dedicated Mobile Portrait Layout (390x844 / 430x932) ==================== */
@media (max-width: 767px) {
  .top-veil {
    height: 126px;
  }

  .bottom-veil {
    height: 230px;
  }

  .portal-topbar {
    padding: max(14px, env(safe-area-inset-top)) 14px 0;
    gap: 8px;
  }

  .brand-seal {
    width: 32px;
    height: 32px;
    font-size: 17px;
  }

  .brand-copy h1 {
    font-size: 19px;
    letter-spacing: 0.1em;
  }

  .brand-divider,
  .brand-sub,
  .weather-extra,
  .quiet-btn--desktop,
  .cue-desktop {
    display: none;
  }

  .brand-tagline {
    font-size: 11.5px;
    letter-spacing: 0.06em;
  }

  .weather-note {
    padding: 5px 9px;
    font-size: 11.5px;
  }

  .quiet-btn {
    padding: 6px 11px;
    font-size: 11.5px;
  }

  /* Compact non-overlapping spatial pins on narrow portrait viewports */
  .pin-card {
    padding: 4px 8px;
    gap: 4px;
  }

  .spatial-pin.is-primary .pin-card {
    padding: 5px 10px;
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
    left: 14px;
    right: 14px;
    width: auto;
    bottom: 162px;
    padding: 12px 14px;
  }

  .focus-desc {
    font-size: 12.5px;
    margin-bottom: 8px;
  }

  .cue-mobile {
    display: inline;
  }

  .portal-dock-wrap.has-focus-brief .scene-cue {
    opacity: 0;
    pointer-events: none;
  }

  .portal-dock-wrap {
    padding: 0 12px max(14px, env(safe-area-inset-bottom));
    gap: 8px;
  }

  .portal-dock {
    width: 100%;
    max-width: 100%;
    flex-direction: column;
    align-items: stretch;
    gap: 8px;
    padding: 10px;
    border-radius: 16px;
  }

  .dock-primary {
    width: 100%;
    justify-content: space-between;
    padding: 11px 14px;
    min-height: 48px;
  }

  .dock-rule {
    display: none;
  }

  .dock-tools {
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 6px;
  }

  .dock-tool-btn {
    flex-direction: column;
    justify-content: center;
    align-items: center;
    gap: 4px;
    padding: 8px 4px;
    min-height: 52px;
    border-radius: 11px;
    background: rgba(45, 90, 75, 0.055);
  }

  .dock-tool-copy {
    align-items: center;
  }

  .dock-tool-copy strong {
    font-size: 12px;
  }

  .dock-tool-copy small {
    display: none;
  }
}

/* Landscape short phones */
@media (max-height: 500px) and (orientation: landscape) {
  .brand-tagline,
  .scene-cue,
  .focus-brief {
    display: none;
  }

  .portal-topbar {
    padding: 10px 18px 0;
  }

  .portal-dock-wrap {
    padding: 0 14px 10px;
  }

  .portal-dock {
    padding: 6px 8px;
  }

  .dock-primary {
    padding: 7px 12px;
  }

  .dock-primary-text small {
    display: none;
  }
}
</style>
