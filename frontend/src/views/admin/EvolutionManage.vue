<template>
  <section class="evolution-page">
    <header class="hero">
      <div>
        <p class="eyebrow">DYNAMIC-EVOLUTION RAG</p>
        <h1>检索演化工作台</h1>
        <p>把失败、盲点、GuideMatch 决策和游客反馈沉淀为可审核、可回放、可撤回的检索策略。</p>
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
        <p class="eyebrow dark">ACTIVE POLICY</p>
        <h2>当前策略 v{{ overview.policy.version }}</h2>
        <p>知识 epoch {{ overview.policy.knowledge_epoch }} · 索引 generation {{ overview.policy.index_generation }}</p>
      </div>
      <el-tag type="success">仅已审核策略生效</el-tag>
    </section>

    <section class="panel">
      <div class="section-heading">
        <div><h2>候选改进</h2><p>必须经过离线 baseline/optimized 回放与人工审核后才能发布。</p></div>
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
            <el-button size="small" :loading="busyId === row.id" @click="evaluate(row)" :disabled="row.status === 'published'">回放评测</el-button>
            <el-button size="small" type="success" :loading="busyId === row.id" @click="review(row, 'approved')" :disabled="!row.evaluation_id || row.status === 'published'">通过审核</el-button>
            <el-button size="small" type="danger" plain @click="review(row, 'rejected')" :disabled="row.status === 'published'">拒绝</el-button>
            <el-button v-if="row.kind === 'chunking'" size="small" type="warning" plain :loading="busyId === row.id" @click="rebuildIndex(row)">重建索引</el-button>
            <el-button size="small" type="primary" @click="publish(row)" :disabled="row.status !== 'approved'">发布</el-button>
          </template>
        </el-table-column>
      </el-table>
    </section>

    <section class="panel">
      <div class="section-heading">
        <div><h2>演化样本</h2><p>样本中的 session_id 已脱敏为不可逆聚合键，问答证据保留用于审核与回放。</p></div>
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
        <div><h2>发布记录</h2><p>发布会推进知识 epoch、索引 generation 并清空问答缓存；回滚同样留下审计记录。</p></div>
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
        <el-table-column label="操作" width="110">
          <template #default="{ row }">
            <el-button size="small" type="warning" plain :loading="busyId === row.id" :disabled="row.status !== 'active' || row.release_type === 'rollback'" @click="rollback(row)">回滚</el-button>
          </template>
        </el-table-column>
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
  publishEvolutionCandidate,
  rebuildEvolutionIndex,
  rollbackEvolutionRelease,
  reviewEvolutionCandidate,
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
  { label: "已发布策略", value: overview.value.published_count || 0, note: "可通过 epoch 回滚" },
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

async function review(candidate, decision) {
  busyId.value = candidate.id;
  try {
    await reviewEvolutionCandidate(candidate.id, { decision, reviewer: "admin" });
    await load();
  } catch (reviewError) {
    error.value = `审核失败：${messageFrom(reviewError)}`;
  } finally {
    busyId.value = "";
  }
}

async function publish(candidate) {
  busyId.value = candidate.id;
  try {
    await publishEvolutionCandidate(candidate.id);
    await load();
  } catch (publishError) {
    error.value = `发布失败：${messageFrom(publishError)}`;
  } finally {
    busyId.value = "";
  }
}

async function rebuildIndex(candidate) {
  const profile = candidate.proposal?.runtime_rules?.chunk_profile || "current";
  busyId.value = candidate.id;
  try {
    await rebuildEvolutionIndex(profile);
    await load();
  } catch (rebuildError) {
    error.value = `索引重建失败：${messageFrom(rebuildError)}`;
  } finally {
    busyId.value = "";
  }
}

async function rollback(release) {
  busyId.value = release.id;
  try {
    await rollbackEvolutionRelease(release.id);
    await load();
  } catch (rollbackError) {
    error.value = `回滚失败：${messageFrom(rollbackError)}`;
  } finally {
    busyId.value = "";
  }
}

function statusLabel(status) {
  return { draft: "待评测", evaluated: "评测通过", evaluation_failed: "评测失败", approved: "已审核", rejected: "已拒绝", published: "已发布", withdrawn: "已撤回" }[status] || status;
}

function statusType(status) {
  return { evaluated: "success", approved: "success", published: "success", rejected: "danger", evaluation_failed: "danger", withdrawn: "warning" }[status] || "info";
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
