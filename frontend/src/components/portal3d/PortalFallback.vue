<template>
  <section class="portal-fallback" aria-label="AI 数字人智能导览平台快捷入口">
    <div class="fallback-backdrop" aria-hidden="true">
      <svg viewBox="0 0 1600 900" preserveAspectRatio="xMidYMid slice" class="fallback-art">
        <defs>
          <linearGradient id="ls-sky" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="#6b93a5" />
            <stop offset="56%" stop-color="#c6d5ce" />
            <stop offset="100%" stop-color="#f1e4cc" />
          </linearGradient>
          <linearGradient id="ls-mtn-far" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="#5d8386" />
            <stop offset="100%" stop-color="#d7d8cc" />
          </linearGradient>
          <linearGradient id="ls-mtn-near" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="#2c5950" />
            <stop offset="100%" stop-color="#1b3a34" />
          </linearGradient>
        </defs>
        <rect width="1600" height="900" fill="url(#ls-sky)" />
        <circle cx="1180" cy="215" r="96" fill="#fbe4b8" opacity="0.72" />
        <path d="M0 540 Q280 370 560 470 T1160 430 T1600 490 V900 H0 Z" fill="url(#ls-mtn-far)" opacity="0.78" />
        <path d="M0 640 Q320 490 780 510 T1600 610 V900 H0 Z" fill="url(#ls-mtn-near)" />
        <rect y="700" width="1600" height="200" fill="#2c5a60" opacity="0.88" />
      </svg>
    </div>

    <div class="fallback-card">
      <header class="fallback-head">
        <span class="fallback-icon" aria-hidden="true"><GuideIcon name="landmark" /></span>
        <div>
          <h1>{{ brandName }}</h1>
          <p>{{ brandTagline }}</p>
        </div>
      </header>

      <p v-if="reason" class="fallback-note" role="status">{{ reason }}</p>

      <button type="button" class="fallback-primary" @click="$emit('enter', primaryEntry.id)">
        <GuideIcon :name="primaryEntry.icon" />
        <span>
          <strong>{{ primaryEntry.ctaTitle }}</strong>
          <small>{{ primaryEntry.description }}</small>
        </span>
      </button>

      <div class="fallback-grid">
        <button
          v-for="tool in toolEntries"
          :key="tool.id"
          type="button"
          class="fallback-tile"
          @click="$emit('enter', tool.id)"
        >
          <GuideIcon :name="tool.icon" />
          <strong>{{ tool.title }}</strong>
          <small>{{ tool.landmarkName }}</small>
        </button>
      </div>
    </div>
  </section>
</template>

<script setup>
import GuideIcon from "../GuideIcon.vue";

defineProps({
  brandName: { type: String, required: true },
  brandTagline: { type: String, required: true },
  primaryEntry: { type: Object, required: true },
  toolEntries: { type: Array, required: true },
  reason: { type: String, default: "" },
});

defineEmits(["enter"]);
</script>

<style scoped>
.portal-fallback {
  --sp-1: 4px;
  --sp-2: 8px;
  --sp-3: 12px;
  --sp-4: 16px;
  --sp-6: 24px;
  position: relative;
  min-height: 100vh;
  display: grid;
  place-items: center;
  padding: var(--sp-6);
  overflow: hidden;
}

.fallback-backdrop {
  position: absolute;
  inset: 0;
}

.fallback-art {
  width: 100%;
  height: 100%;
  display: block;
}

.fallback-card {
  position: relative;
  z-index: 2;
  width: min(560px, 100%);
  display: flex;
  flex-direction: column;
  gap: var(--sp-4);
  padding: var(--sp-6);
  border-radius: 4px;
  background: linear-gradient(160deg, rgba(252, 250, 244, 0.96), rgba(244, 240, 230, 0.94));
  border: 1px solid rgba(181, 141, 77, 0.42);
  border-top: 2px solid #b58d4d;
  box-shadow:
    0 24px 56px rgba(13, 27, 22, 0.28),
    inset 0 1px 0 rgba(255, 255, 255, 0.85);
}

.fallback-card::before,
.fallback-card::after {
  content: "";
  position: absolute;
  width: 12px;
  height: 12px;
  pointer-events: none;
  border-color: rgba(181, 141, 77, 0.36);
  border-style: solid;
}

.fallback-card::before {
  top: 8px;
  left: 8px;
  border-width: 1px 0 0 1px;
}

.fallback-card::after {
  right: 8px;
  bottom: 8px;
  border-width: 0 1px 1px 0;
}

.fallback-head {
  display: flex;
  align-items: center;
  gap: var(--sp-3);
}

.fallback-head > div {
  display: flex;
  flex-direction: column;
  gap: var(--sp-2);
}

.fallback-icon {
  width: 44px;
  height: 44px;
  border-radius: 4px;
  display: grid;
  place-items: center;
  background: #163329;
  border: 1px solid rgba(207, 165, 98, 0.38);
  color: #f6eedc;
  flex: 0 0 auto;
}

.fallback-head h1 {
  margin: 0;
  font-family: "Folio XiaoWei", "Songti SC", "STSong", "Noto Serif SC", serif;
  font-size: 24px;
  font-weight: 400;
  line-height: 1.2;
  letter-spacing: 0.1em;
  color: #163329;
}

.fallback-head p {
  margin: 0;
  font-size: 13px;
  line-height: 1.5;
  color: #55665d;
}

.fallback-note {
  margin: 0;
  padding: var(--sp-2) var(--sp-3);
  border-radius: 4px;
  border: 1px solid rgba(181, 141, 77, 0.28);
  background: rgba(22, 51, 41, 0.06);
  color: #344d42;
  font-size: 12.5px;
  line-height: 1.5;
}

.fallback-primary {
  width: 100%;
  border: 1px solid rgba(207, 165, 98, 0.48);
  border-radius: 4px;
  background: linear-gradient(135deg, #163329 0%, #244d3e 100%);
  color: #faf5ea;
  padding: var(--sp-4);
  display: flex;
  align-items: center;
  gap: var(--sp-3);
  text-align: left;
  cursor: pointer;
  box-shadow: inset 0 1px 0 rgba(236, 206, 148, 0.24);
  transition: background 0.16s ease, border-color 0.16s ease;
}

.fallback-primary:hover {
  background: linear-gradient(135deg, #1d4235 0%, #2b5a49 100%);
  border-color: rgba(226, 186, 102, 0.7);
}

.fallback-primary > span {
  display: flex;
  flex-direction: column;
  gap: var(--sp-1);
}

.fallback-primary strong {
  display: block;
  font-family: "Folio XiaoWei", "Songti SC", "STSong", "Noto Serif SC", serif;
  font-size: 18px;
  font-weight: 400;
  line-height: 1.25;
  letter-spacing: 0.06em;
}

.fallback-primary small {
  display: block;
  font-size: 12.5px;
  line-height: 1.45;
  color: rgba(244, 224, 180, 0.9);
}

.fallback-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--sp-4);
}

.fallback-tile {
  border: 1px solid #d9d1bf;
  border-radius: 4px;
  background: rgba(255, 253, 248, 0.92);
  padding: var(--sp-4);
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: var(--sp-2);
  color: #1c2e26;
  cursor: pointer;
  transition: border-color 0.16s ease, background 0.16s ease;
}

.fallback-tile:hover {
  border-color: #b58d4d;
  background: #ffffff;
}

.fallback-tile strong {
  font-size: 14.5px;
  line-height: 1.3;
  color: #163329;
}

.fallback-tile small {
  font-size: 12px;
  line-height: 1.4;
  color: #5d6e65;
}
</style>
