<template>
  <div class="guide-tool-content explore-accordion-view">
    <p class="tool-description">轻触任意景名展开画卷细赏，再点「请导游讲解」即可听讲。</p>
    <div class="tool-filters">
      <input v-model="search" class="tool-search" type="search" placeholder="搜索景点或风物关键词" aria-label="搜索景点" />
      <select v-model="zone" aria-label="按区域筛选"><option value="">全部区域</option><option v-for="area in areaSubNav" :key="area.key" :value="area.key">{{ area.label }}</option></select>
      <select v-model="type" aria-label="按类型筛选"><option value="">全部类型</option><option v-for="item in typeSubNav" :key="item.key" :value="item.key">{{ item.label }}</option></select>
    </div>

    <div class="spot-grid spot-accordion-list">
      <article
        v-for="(spot, idx) in filteredSpots"
        :key="spot.name"
        class="spot-card spot-accordion-item"
        :class="[
          `spot-variant-${idx % 3}`,
          { expanded: expandedName === spot.name }
        ]"
        data-pointer-card
        data-tilt-max="2.4"
      >
        <button
          type="button"
          class="spot-accordion-trigger"
          :aria-expanded="expandedName === spot.name"
          @click="toggleExpand(spot.name)"
        >
          <div class="spot-image">
            <img v-if="spot.image && !failedImages.has(spot.name)" :src="spot.image" :alt="spot.name" loading="lazy" @error="failedImages.add(spot.name)" />
            <GuideIcon v-else name="landmark" />
          </div>
          <div class="spot-head-copy">
            <strong>{{ spot.name }}</strong>
            <span class="spot-brief">{{ spot.desc }}</span>
          </div>
          <span class="spot-fold-mark" aria-hidden="true">{{ expandedName === spot.name ? "收" : "展" }}</span>
        </button>

        <div class="spot-accordion-drawer">
          <div class="spot-accordion-inner">
            <div v-if="spot.image && !failedImages.has(spot.name)" class="spot-stage-photo">
              <img :src="spot.image" :alt="spot.name" loading="lazy" @error="failedImages.add(spot.name)" />
            </div>
            <p class="spot-full-desc">{{ spot.desc }}</p>
            <div class="spot-drawer-actions">
              <button
                type="button"
                class="spot-ask-btn"
                :disabled="busy"
                @click="$emit('ask', { query: '请介绍' + spot.name + '的特色和游览建议', attraction: spot.name })"
              >
                <span>请导游讲讲此处</span>
                <span aria-hidden="true">↗</span>
              </button>
            </div>
          </div>
        </div>
      </article>
    </div>

    <p v-if="!filteredSpots.length" class="tool-empty">没有找到相关景点，试试其他关键词或分类。</p>
  </div>
</template>

<script setup>
import { computed, ref, watch } from "vue";
import GuideIcon from "../../components/GuideIcon.vue";
import { scenicSpots, areaSubNav, typeSubNav } from "../../constants/touristCatalog";

defineProps({ busy: { type: Boolean, default: false } });
defineEmits(["ask"]);

const search = ref("");
const zone = ref("");
const type = ref("");
const failedImages = ref(new Set());

const filteredSpots = computed(() => scenicSpots.filter(spot =>
  (!zone.value || spot.zone === zone.value)
  && (!type.value || spot.type === type.value)
  && (!search.value.trim() || (spot.name + spot.desc).includes(search.value.trim()))
));

const expandedName = ref(scenicSpots[0]?.name || "");

watch(filteredSpots, (list) => {
  if (!list.length) {
    expandedName.value = "";
  } else if (!list.some((s) => s.name === expandedName.value)) {
    expandedName.value = list[0].name;
  }
});

function toggleExpand(name) {
  expandedName.value = expandedName.value === name ? "" : name;
}
</script>
