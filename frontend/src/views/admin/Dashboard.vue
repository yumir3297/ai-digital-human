<template>
  <section class="admin-report-page">
    <header class="admin-page-header">
      <div>
        <h1>管理总览</h1>
        <p>查看服务量、待处理知识盲区和索引状态，再前往对应页面处理。</p>
      </div>
    </header>

    <OperationsInsights view="overview" />

    <article class="admin-report-card">
      <div class="admin-report-heading">
        <div><h2>知识索引</h2><p>索引状态独立于上方问答时间范围。</p></div>
        <button class="admin-action" type="button" :disabled="indexLoading" @click="loadIndex">检查索引</button>
      </div>
      <p v-if="indexLoading" role="status">正在检查索引…</p>
      <p v-else-if="!index" role="alert" class="admin-notice admin-notice--error">索引状态暂不可用，请重新检查。</p>
      <template v-else>
        <p class="index-status" :class="{ 'index-status--current': index.current }">{{ indexLabel }}</p>
        <p>知识代次 {{ index.knowledge_generation }} · 索引代次 {{ index.indexed_generation }}</p>
      </template>
      <RouterLink class="admin-text-link" :to="{ name: 'knowledge' }">前往知识维护 <span aria-hidden="true">›</span></RouterLink>
    </article>
  </section>
</template>

<script setup>
import { computed, onMounted, ref } from "vue";
import OperationsInsights from "../../components/admin/OperationsInsights.vue";
import { fetchKnowledgeIndexStatus } from "../../api/adminInsights.js";

const index = ref(null);
const indexLoading = ref(true);
const indexLabel = computed(() => {
  if (index.value.current) return "索引正常";
  return index.value.indexed_generation !== index.value.knowledge_generation ? "索引待更新" : "索引未通过校验";
});

async function loadIndex() {
  indexLoading.value = true;
  try {
    index.value = await fetchKnowledgeIndexStatus();
  } catch {
    index.value = null;
  } finally {
    indexLoading.value = false;
  }
}

onMounted(loadIndex);
</script>

<style scoped>
.index-status { color: var(--admin-warning); font-weight: 600; }
.index-status--current { color: var(--admin-accent); }
</style>
