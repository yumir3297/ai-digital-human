<template>
  <section class="portal-fallback" aria-label="灵山胜境快捷导览入口">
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
        <span class="fallback-seal" aria-hidden="true">灵</span>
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
  position: relative;
  min-height: 100vh;
  display: grid;
  place-items: center;
  padding: 24px 16px;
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
  padding: 28px 24px;
  border-radius: 18px;
  background: rgba(248, 244, 236, 0.94);
  border: 1px solid rgba(196, 155, 76, 0.36);
  box-shadow: 0 24px 54px rgba(18, 38, 32, 0.28);
}

.fallback-head {
  display: flex;
  align-items: center;
  gap: 14px;
  margin-bottom: 16px;
}

.fallback-seal {
  width: 42px;
  height: 42px;
  border-radius: 8px;
  display: grid;
  place-items: center;
  background: #8f322b;
  color: #f8f2e4;
  font-family: "Songti SC", "STSong", "Noto Serif SC", serif;
  font-size: 22px;
  flex: 0 0 auto;
}

.fallback-head h1 {
  margin: 0;
  font-family: "Songti SC", "STSong", "Noto Serif SC", serif;
  font-size: 24px;
  letter-spacing: 0.12em;
  color: #192d26;
}

.fallback-head p {
  margin: 4px 0 0;
  font-size: 13px;
  color: #4f645b;
}

.fallback-note {
  margin: 0 0 14px;
  padding: 8px 12px;
  border-radius: 10px;
  background: rgba(45, 90, 75, 0.08);
  color: #365046;
  font-size: 12.5px;
}

.fallback-primary {
  width: 100%;
  border: 1px solid rgba(226, 186, 102, 0.45);
  border-radius: 14px;
  background: linear-gradient(135deg, #1d4034 0%, #2a5647 100%);
  color: #faf5ea;
  padding: 15px 18px;
  display: flex;
  align-items: center;
  gap: 14px;
  text-align: left;
  cursor: pointer;
  margin-bottom: 14px;
}

.fallback-primary strong {
  display: block;
  font-family: "Songti SC", "STSong", "Noto Serif SC", serif;
  font-size: 17px;
  letter-spacing: 0.06em;
}

.fallback-primary small {
  display: block;
  margin-top: 3px;
  font-size: 12.5px;
  color: rgba(244, 224, 180, 0.88);
}

.fallback-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

.fallback-tile {
  border: 1px solid rgba(45, 90, 75, 0.16);
  border-radius: 12px;
  background: rgba(255, 253, 248, 0.9);
  padding: 13px 14px;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 4px;
  color: #1f332b;
  cursor: pointer;
}

.fallback-tile strong {
  font-size: 14.5px;
}

.fallback-tile small {
  font-size: 12px;
  color: #63756c;
}
</style>
