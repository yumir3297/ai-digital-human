<template>
  <section class="evolution-page">
    <header class="hero">
      <div>
        <p class="eyebrow">DYNAMIC-EVOLUTION RAG</p>
        <h1>检索研究预览</h1>
        <p>只读查看研究观测与历史策略。历史记录不代表候选策略已通过评测。</p>
      </div>
      <el-tag type="info">只读预览</el-tag>
    </header>

    <el-alert v-if="error" type="warning" :title="error" :closable="false" show-icon />

    <div class="metric-grid" v-loading="loading">
      <article v-for="card in cards" :key="card.label" class="metric-card">
        <span>{{ card.label }}</span>
        <strong>{{ card.value }}</strong>
        <small>{{ card.note }}</small>
      </article>
    </div>

    <section class="panel policy-panel" v-if="overview.policy">
      <div>
        <p class="eyebrow dark">POLICY SNAPSHOT / RUNTIME</p>
        <h2>策略行记录快照 v{{ overview.policy.version }}</h2>
        <p>策略行元数据：candidate {{ overview.policy.candidate_id || "无" }} · epoch {{ overview.policy.knowledge_epoch }} · generation {{ overview.policy.index_generation }}</p>
        <p>运行时规范化规则（来自 runtime_policy）：{{ JSON.stringify(overview.runtime_policy?.rules || {}) }}</p>
        <p>上方策略行数值是存储快照；runtime epoch/generation 来自知识状态，不是受管索引代际。候选 base_* 也只是创建时记录。</p>
      </div>
      <el-tag type="warning">历史运行策略兼容保留；新策略审批、发布与回滚已关闭</el-tag>
    </section>

    <section class="panel">
      <div class="section-heading">
        <div><h2>候选改进</h2><p>仅展示样本统计；候选策略未执行，历史评测不能视为验证。审批与发布由后端拒绝。</p></div>
        <el-button text @click="load">刷新</el-button>
      </div>
      <el-empty v-if="!candidates.length && !loading" description="暂无已记录的研究候选。" />
      <el-table v-else :data="candidates" stripe>
        <el-table-column prop="title" label="候选" min-width="260" />
        <el-table-column prop="kind" label="类型" width="120" />
        <el-table-column label="状态" width="130">
          <template #default="{ row }"><el-tag :type="statusType(row.status)">{{ statusLabel(row.status) }}</el-tag></template>
        </el-table-column>
        <el-table-column prop="reviewer" label="审核人" width="120" />
      </el-table>
    </section>

    <section class="panel">
      <div class="section-heading">
        <div><h2>已有观测样本（非候选回放）</h2><p>这里只展示历史请求的观测统计；不会把旧观测当作新对照或候选执行结果。session_id 已脱敏为不可逆聚合键。</p></div>
      </div>
      <el-table :data="samples" stripe max-height="360">
        <el-table-column prop="normalized_query" label="规范问题" min-width="240" />
        <el-table-column prop="signal_type" label="信号" width="140" />
        <el-table-column label="触发原因" min-width="220">
          <template #default="{ row }">{{ row.trigger_codes?.join("、") || "常规观测" }}</template>
        </el-table-column>
        <el-table-column label="结果" width="160">
          <template #default="{ row }"><el-tag :type="row.feedback_rating === 'negative' ? 'danger' : 'info'">{{ row.feedback_rating || row.hit_level }}</el-tag></template>
        </el-table-column>
        <el-table-column prop="latency_ms" label="延迟 ms" width="100" />
      </el-table>
    </section>

    <section class="panel">
      <div class="section-heading">
        <div><h2>历史策略记录</h2><p>仅供历史报表审阅；不提供策略回滚。已有运行策略保持兼容，不建议用于干净竞赛包。</p></div>
      </div>
      <el-empty v-if="!releases.length && !loading" description="暂无发布记录。" />
      <el-table v-else :data="releases" stripe>
        <el-table-column prop="release_type" label="类型" width="110" />
        <el-table-column label="状态" width="110">
          <template #default="{ row }"><el-tag :type="row.status === 'active' ? 'success' : 'warning'">{{ row.status }}</el-tag></template>
        </el-table-column>
        <el-table-column label="版本" min-width="220">
          <template #default="{ row }">策略 v{{ row.policy_version }} · epoch {{ row.knowledge_epoch }} · index {{ row.index_generation }}</template>
        </el-table-column>
        <el-table-column prop="index_profile" label="分片 profile" width="130" />
      </el-table>
    </section>
  </section>
</template>

<script setup>
import { computed, onMounted, ref } from "vue";
import {
  fetchEvolutionCandidates,
  fetchEvolutionOverview,
  fetchEvolutionReleases,
  fetchEvolutionSamples,
} from "../../api/admin";

const loading = ref(false);
const error = ref("");
const candidates = ref([]);
const samples = ref([]);
const releases = ref([]);
const overview = ref({ policy: null });

const cards = computed(() => [
  { label: "演化样本", value: overview.value.sample_count || 0, note: `待处理 ${overview.value.pending_sample_count || 0}` },
  { label: "负反馈", value: overview.value.negative_feedback_count || 0, note: "纳入候选生成" },
  { label: "知识盲点", value: overview.value.blind_spot_count || 0, note: "无证据或降级" },
  { label: "历史策略记录", value: overview.value.published_count || 0, note: "只读；效果未验证" },
]);

function messageFrom(errorValue) {
  return errorValue?.response?.data?.message || errorValue?.response?.data?.detail || errorValue?.message || "请求失败，请稍后重试";
}

async function load() {
  if (loading.value) return;
  loading.value = true;
  error.value = "";
  try {
    const [nextOverview, nextCandidates, nextSamples, nextReleases] = await Promise.all([
      fetchEvolutionOverview(),
      fetchEvolutionCandidates({ limit: 100 }),
      fetchEvolutionSamples({ limit: 100 }),
      fetchEvolutionReleases({ limit: 30 }),
    ]);
    overview.value = nextOverview;
    candidates.value = nextCandidates;
    samples.value = nextSamples;
    releases.value = nextReleases;
  } catch (loadError) {
    error.value = `演化数据加载失败：${messageFrom(loadError)}`;
  } finally {
    loading.value = false;
  }
}


function statusLabel(status) {
  return { draft: "待观测汇总", evaluated: "历史通过状态（未验证）", evaluation_failed: "未验证", approved: "历史已审核（不代表有效）", rejected: "历史拒绝", published: "历史发布（仅报表）", withdrawn: "历史撤回" }[status] || status;
}

function statusType(status) {
  return { evaluated: "warning", approved: "warning", published: "warning", rejected: "danger", evaluation_failed: "warning", withdrawn: "info" }[status] || "info";
}

onMounted(load);
</script>

<style scoped>
.evolution-page {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 16px;
  max-width: 1360px;
  margin: 0 auto;
  color: var(--admin-ink, #17231e);
}

.hero,
.panel,
.metric-card {
  border: 1px solid #ddd5c3;
  border-radius: 4px;
  background: #fcfaf4;
  box-shadow: 0 2px 8px rgba(22, 51, 41, 0.04);
}

.hero {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 24px;
  padding: 24px;
  background: linear-gradient(145deg, #132a22 0%, #1c3d31 58%, #254f40 100%);
  border-color: #2b5546;
  border-top: 2px solid #cfa562;
  color: #f8f4ea;
}

.hero > div {
  display: grid;
  gap: 8px;
}

.hero h1 {
  margin: 0;
  font-family: "Folio XiaoWei", "Songti SC", "STSong", serif;
  font-size: 28px;
  font-weight: 400;
  line-height: 1.2;
  letter-spacing: 0.06em;
}

.hero p {
  margin: 0;
  color: rgba(248, 244, 234, 0.78);
  font-size: 13px;
  line-height: 1.6;
}

.eyebrow {
  margin: 0;
  color: #e4bf7c !important;
  font-size: 11px !important;
  letter-spacing: 0.16em;
}

.eyebrow.dark {
  color: #9e7638 !important;
}

.metric-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 16px;
}

.metric-card {
  padding: 16px;
  display: grid;
  gap: 8px;
}

.metric-card span,
.metric-card small,
.policy-panel p,
.section-heading p {
  color: #5d6c64;
  font-size: 12px;
  line-height: 1.5;
}

.metric-card strong {
  color: #163329;
  font-size: 28px;
  line-height: 1.1;
  font-variant-numeric: tabular-nums;
}

.panel {
  min-width: 0;
  padding: 24px;
  overflow-wrap: anywhere;
}

.policy-panel,
.section-heading {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 16px;
}

.policy-panel > div,
.section-heading > div {
  display: grid;
  gap: 8px;
}

.policy-panel h2,
.section-heading h2 {
  margin: 0;
  color: #163329;
  font-family: "Folio XiaoWei", "Songti SC", "STSong", serif;
  font-size: 20px;
  font-weight: 400;
  line-height: 1.25;
}

.policy-panel p,
.section-heading p {
  margin: 0;
}

.section-heading {
  margin-bottom: 16px;
}

@media (max-width: 900px) {
  .metric-grid {
    grid-template-columns: repeat(2, 1fr);
  }

  .hero {
    align-items: flex-start;
    flex-direction: column;
  }
}

@media (max-width: 600px) {
  .metric-grid {
    grid-template-columns: 1fr;
  }

  .policy-panel,
  .section-heading {
    align-items: flex-start;
    flex-direction: column;
  }
}
</style>
