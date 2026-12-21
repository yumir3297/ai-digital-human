<template>
  <section class="evolution-page">
    <header class="hero">
      <div>
        <p class="eyebrow">DYNAMIC-EVOLUTION RAG</p>
        <h1>检索研究预览</h1>
        <p>只读查看已记录的问答信号和历史策略；历史运行策略仅为兼容保留，不代表经过验证或适用于干净竞赛包。</p>
      </div>
      <el-button type="primary" :loading="generating" @click="generate">生成候选改进</el-button>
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
      <el-empty v-if="!candidates.length && !loading" description="暂无候选改进；先生成一次候选。" />
      <el-table v-else :data="candidates" stripe>
        <el-table-column prop="title" label="候选" min-width="260" />
        <el-table-column prop="kind" label="类型" width="120" />
        <el-table-column label="状态" width="130">
          <template #default="{ row }"><el-tag :type="statusType(row.status)">{{ statusLabel(row.status) }}</el-tag></template>
        </el-table-column>
        <el-table-column prop="reviewer" label="审核人" width="120" />
        <el-table-column label="操作" min-width="300">
          <template #default="{ row }">
            <el-button size="small" :loading="busyId === row.id" @click="evaluate(row)" :disabled="['published', 'withdrawn'].includes(row.status) || row.published_at || row.published_epoch != null || row.withdrawn_at">汇总已有样本</el-button>
          </template>
        </el-table-column>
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
  evaluateEvolutionCandidate,
  fetchEvolutionCandidates,
  fetchEvolutionOverview,
  fetchEvolutionReleases,
  fetchEvolutionSamples,
  generateEvolutionCandidates,
} from "../../api/admin";

const loading = ref(false);
const generating = ref(false);
const busyId = ref("");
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

async function generate() {
  generating.value = true;
  error.value = "";
  try {
    await generateEvolutionCandidates(20);
    await load();
  } catch (generateError) {
    error.value = `候选生成失败：${messageFrom(generateError)}`;
  } finally {
    generating.value = false;
  }
}

async function evaluate(candidate) {
  busyId.value = candidate.id;
  try {
    await evaluateEvolutionCandidate(candidate.id);
    await load();
  } catch (evaluateError) {
    error.value = `回放评测失败：${messageFrom(evaluateError)}`;
  } finally {
    busyId.value = "";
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
.evolution-page { display: grid; gap: 14px; max-width: 1360px; margin: 0 auto; color: #241d16; }
.hero, .panel, .metric-card { border: 1px solid #d4c8b8; border-radius: 2px; background: #fffaf2; box-shadow: 0 1px 3px rgba(23, 18, 14, .07); }
.hero { display: flex; justify-content: space-between; align-items: center; gap: 24px; padding: 22px; background: linear-gradient(130deg, #241d16, #3a3028); color: #fff7eb; }
.hero h1 { margin: 6px 0; font: 700 32px "STKaiti", "KaiTi", serif; }
.hero p { margin: 0; color: rgba(255, 247, 235, .72); font-size: 13px; line-height: 1.6; }
.eyebrow { margin: 0; color: #d9a441 !important; font-size: 10px !important; letter-spacing: .2em; }
.eyebrow.dark { color: #a16b24 !important; }
.metric-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; }
.metric-card { padding: 16px; display: grid; gap: 7px; }
.metric-card span, .metric-card small, .policy-panel p, .section-heading p { color: #675a4e; font-size: 12px; }
.metric-card strong { font-size: 30px; }
.panel { padding: 18px; }
.policy-panel, .section-heading { display: flex; justify-content: space-between; align-items: center; gap: 18px; }
.policy-panel h2, .section-heading h2 { margin: 4px 0; font-size: 20px; }
.policy-panel p, .section-heading p { margin: 6px 0 0; line-height: 1.5; }
.section-heading { margin-bottom: 14px; }
@media (max-width: 900px) { .metric-grid { grid-template-columns: repeat(2, 1fr); } .hero { align-items: flex-start; flex-direction: column; } }
@media (max-width: 600px) { .metric-grid { grid-template-columns: 1fr; } .policy-panel, .section-heading { align-items: flex-start; flex-direction: column; } }
</style>
