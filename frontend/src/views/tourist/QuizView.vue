<template>
  <div class="guide-tool-content quiz-editorial-view">
    <p class="tool-description">点选一则典故或工艺专题，宁灵为您即时细讲。</p>
    <p class="tool-section-label">浏览内容分类</p>
    <div class="tool-chips" aria-label="问题分类">
      <button v-for="(item, key) in QUESTION_DATA" :key="key" type="button" :class="{ active: category === key }" :aria-pressed="category === key" @click="category = key; subCategory = ''">{{ item.label }}</button>
    </div>
    <p class="tool-section-label tool-section-label--secondary">筛选主题 · {{ selectedCategory.label }}</p>
    <div class="tool-chips tool-chips--secondary" aria-label="问题主题">
      <button type="button" :class="{ active: !subCategory }" :aria-pressed="!subCategory" @click="subCategory = ''">全部主题</button>
      <button v-for="(sub, key) in selectedCategory.subs" :key="key" type="button" :class="{ active: subCategory === key }" :aria-pressed="subCategory === key" @click="subCategory = key">{{ sub.label }}</button>
    </div>
    <!-- 处处不统一非对称游标签卡流：每 3 张形成一次跨列主签 + 左右错落双签 -->
    <div class="question-grid question-asymmetric-grid">
      <button
        v-for="(card, idx) in cards"
        :key="card.title"
        type="button"
        class="question-card"
        :class="`q-rhythm-${idx % 3}`"
        data-pointer-card
        data-tilt-max="4"
        :disabled="busy"
        @click="$emit('ask', { query: card.query })"
      >
        <span class="q-card-copy">
          <strong>{{ card.title }}</strong>
          <small>{{ card.desc }}</small>
        </span>
        <span class="question-arrow" aria-hidden="true">↗</span>
      </button>
    </div>
  </div>
</template>

<script setup>
import { computed, ref } from "vue";
import { QUESTION_DATA } from "../../constants/touristCatalog";

defineProps({ busy: { type: Boolean, default: false } });
defineEmits(["ask"]);

const category = ref("photo");
const subCategory = ref("");
const selectedCategory = computed(() => QUESTION_DATA[category.value]);
const cards = computed(() =>
  Object.entries(selectedCategory.value.subs)
    .filter(([key]) => !subCategory.value || key === subCategory.value)
    .flatMap(([, sub]) => sub.cards)
);
</script>
