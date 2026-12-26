<template>
  <section class="operations" :aria-label="viewCopy.title">
    <header class="operations-controls admin-report-card">
      <div>
        <h2>{{ viewCopy.title }}</h2>
        <p>{{ viewCopy.scope }}</p>
      </div>
      <div class="controls" role="group" aria-label="选择统计范围">
        <button v-for="item in ranges" :key="item.key" type="button" :aria-pressed="range === item.key"
          @click="setQuery({ range: item.key, logId: undefined })">{{ item.label }}</button>
        <button type="button" :disabled="loading" @click="refresh">刷新</button>
      </div>
      <p v-if="data && !loading" class="report-meta">
        {{ modeLabel }}<template v-if="data.data_mode === 'demo' && data.synthetic_count != null"> · 合成问答 {{ numberFormat.format(data.synthetic_count) }} 条 · 本机实测问答 {{ numberFormat.format(data.live_count) }} 条</template>
        <template v-if="data.window_start && data.window_end"> · {{ dayLabel(data.window_start) }} 至 {{ dayLabel(new Date(Date.parse(data.window_end) - 1)) }}</template>
        · 更新于 {{ timeLabel(data.generated_at) }}
      </p>
    </header>

    <p v-if="loading" class="admin-notice" role="status">正在加载{{ viewCopy.title }}…</p>
    <p v-else-if="error" class="admin-notice admin-notice--error" role="alert">{{ error }} <button type="button" @click="loadSummary">重试</button></p>
    <template v-else-if="data">
      <div v-if="metrics.length" class="metrics">
        <article v-for="metric in metrics" :key="metric.label">
          <span>{{ metric.label }}</span><strong>{{ metric.value }}</strong>
          <RouterLink v-if="metric.target" class="admin-text-link" :to="{ name: metric.target, query: { range } }">{{ metric.note }} <span aria-hidden="true">›</span></RouterLink>
          <small v-else>{{ metric.note }}</small>
        </article>
      </div>
      <div v-if="!overview && !feedback && data.diagnostics" class="columns diagnostic-columns">
        <article v-for="group in diagnosticGroups" :key="group.key">
          <h3>{{ group.title }}</h3>
          <p>{{ group.scope }}</p>
          <p v-if="!data.diagnostics[group.key].length" class="admin-notice">暂无记录。</p>
          <div v-for="item in data.diagnostics[group.key]" :key="item.value" class="row">
            <span>{{ group.label(item.value) }}</span><b>{{ item.count }} 条</b>
          </div>
        </article>
      </div>
      <div v-if="overview" class="columns">
        <article>
          <h3>每日服务量</h3>
          <p>按问答发生日期统计。</p>
          <div v-if="data.interaction_count" ref="trendRef" class="chart" aria-label="按日分组的问答量趋势图" />
          <p v-else class="admin-notice">当前时间范围没有问答记录。</p>
          <RouterLink class="admin-text-link" :to="{ name: 'analytics', query: { range } }">查看问答分析 <span aria-hidden="true">›</span></RouterLink>
        </article>
        <article>
          <h3>待处理知识盲区</h3>
          <p>待处理工单按累计频次排列，不随时间范围变化。</p>
          <p v-if="!data.open_issues?.length" class="admin-notice">暂无待处理盲区。</p>
          <button v-for="issue in data.open_issues?.slice(0, 5)" :key="issue.id" class="row" @click="openBlind(issue)">
            <span>{{ issue.normalized_query }}</span><b>{{ issue.hit_count }} 次 ›</b>
          </button>
          <RouterLink class="admin-text-link" :to="{ name: 'blind-spots' }">查看全部知识盲区 <span aria-hidden="true">›</span></RouterLink>
        </article>
      </div>
      <div v-else-if="feedback" class="columns">
        <article>
          <h3>每日评价</h3>
          <p><span class="chart-key chart-key--positive" />好评 <span class="chart-key chart-key--negative" />差评</p>
          <div v-if="data.feedback_count" ref="trendRef" class="chart" aria-label="按日分组的好评与差评数量" />
          <p v-else class="admin-notice">当前时间范围没有有效评价。</p>
        </article>
        <article>
          <h3>差评原因</h3>
          <p>按游客提交的原因统计。</p>
          <p v-if="!data.negative_reasons.length" class="admin-notice">暂无差评。</p>
          <div v-for="item in data.negative_reasons" :key="item.label" class="row">{{ item.label }} <b>{{ item.count }}</b></div>
          <p v-if="data.negative_count" class="rule-note">{{ reviewSuggestion }}</p>
        </article>
      </div>
      <div v-else class="columns">
        <article>
          <h3>回答路径</h3>
          <p>按路径筛选下方问答记录。</p>
          <p v-if="!data.hit_distribution.length" class="admin-notice">暂无路径记录。</p>
          <button v-for="item in data.hit_distribution" :key="item.level" class="row path-row" :aria-pressed="path === item.level"
            @click="filterQuestions({ path: path === item.level ? undefined : item.level })">
            <span class="path-fill" :style="{ width: `${item.ratio * 100}%` }" aria-hidden="true" />
            <span>{{ item.label }}</span><b>{{ item.count }} · {{ ratio(item.ratio) }}</b>
          </button>
        </article>
        <article>
          <h3>主要引用来源</h3>
          <p>同一回答内相同标题计一次，按提及次数排名。</p>
          <p v-if="!data.top_sources?.length" class="admin-notice">当前时间范围没有已保存的引用。</p>
          <div v-for="item in data.top_sources" :key="item.name" class="row">{{ item.name }} <b>{{ item.count }} · {{ ratio(item.ratio) }}</b></div>
        </article>
      </div>
    </template>

    <article v-if="!overview" ref="questionsRef" tabindex="-1" class="question-list">
      <div class="operations-controls">
        <div>
          <h3>{{ feedback ? '评价记录' : '问答记录' }}</h3>
          <p>{{ ranges.find(item => item.key === range)?.label }}<template v-if="path"> · {{ pathLabel(path) }}</template><template v-if="rating"> · {{ ratingLabel(rating) }}</template></p>
        </div>
        <div class="controls">
          <label v-if="feedback" class="filter-select">
            回答路径
            <select :value="path" @change="setQuery({ path: $event.target.value || undefined, logId: undefined })">
              <option value="">全部路径</option>
              <option v-if="path && !data?.hit_distribution?.some(item => item.level === path)" :value="path">{{ pathLabel(path) }}</option>
              <option v-for="item in data?.hit_distribution" :key="item.level" :value="item.level">{{ item.label }}</option>
            </select>
          </label>
          <div class="controls" role="group" aria-label="评价筛选">
            <button v-if="!feedback" type="button" :aria-pressed="!rating" @click="setQuery({ rating: undefined, logId: undefined })">全部问答</button>
            <button type="button" :aria-pressed="rating === 'negative'" @click="setQuery({ rating: 'negative', logId: undefined })">差评</button>
            <button type="button" :aria-pressed="rating === 'positive'" @click="setQuery({ rating: 'positive', logId: undefined })">好评</button>
          </div>
          <button v-if="!feedback && path" type="button" @click="filterQuestions({ path: undefined })">清除路径</button>
        </div>
      </div>
      <p v-if="listLoading" role="status">加载问答中…</p>
      <p v-else-if="listError" role="alert">{{ listError }} <button @click="loadList(failedCursor)">重试</button></p>
      <p v-else-if="!items.length" class="admin-notice">{{ emptyListMessage }}</p>
      <button v-for="item in items" :key="item.id" class="row" @click="showDetail(item.id, $event)">
        <span>{{ item.raw_query || item.normalized_query }}
          <small>{{ timeLabel(item.created_at) }} · {{ pathLabel(item.hit_level) }} · {{ originLabel(item.origin) }} · {{ ratingLabel(item.feedback?.rating) }}<template v-if="feedback && item.feedback?.reason_code"> · {{ reasonLabel(item.feedback.reason_code) }}</template></small>
        </span><b>详情 ›</b>
      </button>
      <button v-if="nextId && !listLoading && !listError" @click="loadList(nextId)">加载更多</button>
    </article>

    <dialog v-if="logId" ref="detailRef" class="question-detail" aria-labelledby="operation-detail-title" @cancel.prevent="closeDetail">
      <div class="operations-controls"><h3 id="operation-detail-title">问答详情 #{{ logId }}</h3><button type="button" autofocus @click="closeDetail">关闭</button></div>
      <p v-if="detailLoading" role="status">加载详情中…</p>
      <p v-else-if="detailError" role="alert">{{ detailError }} <button @click="loadDetail">重试</button></p>
      <template v-else-if="detail">
        <p><b>游客原问：</b>{{ show(detail.raw_query) }}</p>
        <p><b>规范问法：</b>{{ show(detail.normalized_query) }}</p>
        <p class="answer"><b>回答：</b>{{ show(detail.answer) }}</p>
        <p><b>路径：</b>{{ pathLabel(detail.hit_level) }} · <b>输入：</b>{{ inputLabel(detail.input_mode) }} · <b>耗时：</b>{{ detail.latency_ms == null ? '未提供' : `${detail.latency_ms} ms` }} · <b>降级：</b>{{ detail.degraded == null ? '未知' : detail.degraded ? '是' : '否' }}</p>
        <p><b>反馈：</b>{{ ratingLabel(detail.feedback?.rating) }}<template v-if="detail.feedback?.reason_code"> · {{ reasonLabel(detail.feedback.reason_code) }}</template> · <b>记录来源：</b>{{ originLabel(detail.origin) }}</p>
        <p><b>文字 / 语音 / 融合情绪：</b>{{ emotionLabel(detail.text_emotion) }} / {{ emotionLabel(detail.audio_emotion) }} / {{ emotionLabel(detail.fused_emotion) }} · <b>置信度：</b>{{ ratio(detail.emotion_confidence) }} · <b>响应策略：</b>{{ strategyLabel(detail.response_strategy) }}</p>
        <h4>回答来源</h4>
        <p v-if="!detail.sources.length">该问答记录未保存引用。</p>
        <ul v-else class="citations">
          <li v-for="(source, index) in detail.sources" :key="index">
            <strong>{{ source.title }}</strong><span v-if="source.source"> · {{ source.source }}</span>
            <p v-if="source.snippet">{{ source.snippet }}</p>
            <small v-if="source.evidence_id || source.entry_id || source.revision_id || source.chunk_id">证据 {{ show(source.evidence_id) }} · 条目 {{ show(source.entry_id) }} · 版本 {{ show(source.revision_id) }} · 切块 {{ show(source.chunk_id) }}</small>
          </li>
        </ul>
        <button v-if="detail.blind_spot_id != null" @click="openBlind({ id: detail.blind_spot_id, normalized_query: detail.normalized_query }, detail.id)">查看盲区并补录知识</button>
        <button v-else @click="openKnowledge(detail)">前往知识补录</button>
      </template>
    </dialog>
  </section>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { fetchExperienceReport, fetchOperations, fetchOperationQuestions, fetchOperationQuestion } from '../../api/adminInsights.js';

const route = useRoute();
const router = useRouter();
const props = defineProps({ view: { type: String, required: true } });
const overview = computed(() => props.view === 'overview');
const feedback = computed(() => props.view === 'feedback');
const viewCopy = computed(() => ({
  overview: { title: '服务概况', scope: '上海自然日 · 包含今日' },
  questions: { title: '回答与引用', scope: '上海自然日 · 统计保存的问答记录' },
  feedback: { title: '评价概况', scope: '上海自然日 · 按被评价问答的发生日期归属' },
})[props.view]);
const ranges = [{ key: 'today', label: '今日' }, { key: 'week', label: '近 7 日' }, { key: 'month', label: '近 30 日' }];
const range = computed(() => ranges.some(item => item.key === route.query.range) ? route.query.range : 'week');
const path = computed(() => typeof route.query.path === 'string' && route.query.path.length <= 50 ? route.query.path : '');
const rating = computed(() => ['positive', 'negative'].includes(route.query.rating) ? route.query.rating : feedback.value ? 'negative' : '');
const logId = computed(() => typeof route.query.logId === 'string' && /^\d+$/.test(route.query.logId) ? route.query.logId : '');

const data = ref(null);
const loading = ref(false);
const error = ref('');
const items = ref([]);
const nextId = ref(null);
const listLoading = ref(false);
const listError = ref('');
const failedCursor = ref(null);
const detail = ref(null);
const detailLoading = ref(false);
const detailError = ref('');
const trendRef = ref(null);
const questionsRef = ref(null);
const detailRef = ref(null);
let chart;
let chartObserver;
let detailOpener;
let summarySeq = 0;
let listSeq = 0;
let detailSeq = 0;

const timeFormat = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai', month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit',
});
const numberFormat = new Intl.NumberFormat('zh-CN');
const dayFormat = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai', dateStyle: 'short' });
const modeLabel = computed(() => ({ real: '运营数据', demo: '演示数据', empty: '当前范围无记录' })[data.value?.data_mode]);
const percent = value => value == null ? '—' : `${value}%`;
const ratio = value => value == null ? '—' : `${(value * 100).toFixed(1)}%`;
const show = value => value == null || value === '' ? '未提供' : value;
const timeLabel = value => value && !Number.isNaN(Date.parse(value)) ? timeFormat.format(new Date(value)) : '未提供';
const dayLabel = value => dayFormat.format(new Date(value));
const emptyListMessage = computed(() => {
  if (feedback.value && data.value?.feedback_count === 0) return '当前时间范围没有有效评价，可切换统计范围查看。';
  if (path.value || rating.value) return '当前筛选没有匹配记录，可调整筛选条件。';
  return '当前时间范围没有问答记录。';
});
const ratingLabel = value => ({ positive: '好评', negative: '差评' })[value] || '未评价';
const reasonLabel = value => ({ accuracy: '回答不准确', detail: '内容不够详细', recommendation: '推荐不符合需求', latency: '回复等待较久', other: '其他建议' })[value] || value;
const inputLabel = value => ({ text: '文字', voice: '语音', audio: '语音' })[value] || show(value);
const emotionLabel = value => ({ positive: '积极', neutral: '中性', confused: '困惑', dissatisfied: '不满', anxious: '焦虑', urgent: '紧急' })[value] || show(value);
const strategyLabel = value => ({ positive: '积极回应', neutral: '自然讲解', confused: '澄清引导', dissatisfied: '安抚与补救', anxious: '安抚说明', urgent: '安全优先', clarify: '澄清引导', service_recovery: '安抚与补救', reassure: '安抚说明', safety_first: '安全优先' })[value] || show(value);
const diagnosticGroups = [
  { key: 'input_modes', title: '输入模态', scope: '按全部问答统计。', label: inputLabel },
  { key: 'emotions', title: '融合情绪', scope: '仅统计有情绪识别结果的问答。', label: emotionLabel },
  { key: 'strategies', title: '响应策略', scope: '仅统计有情绪识别结果的问答。', label: strategyLabel },
];
const pathLabels = {
  faq_exact: 'FAQ 精确匹配', faq_fuzzy: 'FAQ 模糊匹配', faq_semantic: 'FAQ 语义匹配',
  cache: '缓存命中', rag: 'RAG 检索回答', rag_insufficient: 'RAG 证据不足',
  rag_llm_fallback: 'RAG 大模型补全', blind: '知识盲区',
};
function pathLabel(value) {
  return data.value?.hit_distribution?.find(item => item.level === value)?.label ?? pathLabels[value] ?? (value || '未分类');
}

function originLabel(value) {
  if (value === 'synthetic') return '合成样本';
  if (value === 'live') return data.value ? (data.value.data_mode === 'demo' ? '本机实测' : '运营记录') : '现场问答';
  return '未识别';
}
const reviewSuggestion = computed(() => data.value.suggestions?.find(item => item.level === 'attention')?.detail
  || '规则建议：核对差评对应的回答和引用，再决定是否补充资料。');
const metrics = computed(() => {
  const report = data.value;
  const rated = report.feedback_count;
  if (feedback.value) return [
    { label: '有效评价', value: numberFormat.format(rated), note: `好评 ${report.positive_count} · 差评 ${report.negative_count}` },
    { label: '满意度', value: percent(report.satisfaction_rate), note: '好评 ÷ 有效评价' },
    { label: '反馈覆盖率', value: percent(report.interaction_count ? report.feedback_coverage : null), note: '有效评价 ÷ 问答记录' },
  ];
  if (overview.value) return [
    { label: '问答交互', value: numberFormat.format(report.interaction_count), note: '当前窗口的保存记录' },
    { label: '服务会话', value: numberFormat.format(report.service_sessions), note: '按会话编号去重' },
    { label: '收到评价', value: numberFormat.format(rated), note: '查看游客反馈', target: 'experience-report' },
  ];
  return [];
});

function setQuery(patch) {
  return router.replace({ query: { ...route.query, range: range.value, ...patch } });
}

async function filterQuestions(filters) {
  await setQuery({ ...filters, logId: undefined });
  questionsRef.value?.focus();
}

function showDetail(id, event) {
  detailOpener = event.currentTarget;
  return router.push({ query: { ...route.query, range: range.value, logId: String(id) } });
}

async function closeDetail() {
  detailRef.value?.close();
  await setQuery({ logId: undefined });
  (detailOpener?.isConnected ? detailOpener : questionsRef.value)?.focus();
  detailOpener = null;
}

function returnQuery(id) {
  return {
    from: route.name, range: range.value, path: path.value || undefined, rating: rating.value || undefined,
    logId: id != null ? String(id) : undefined,
  };
}

function openBlind(issue, id) {
  router.push({ name: 'blind-spots', query: { ...returnQuery(id), spotId: String(issue.id), q: issue.normalized_query } });
}

function openKnowledge(item) {
  router.push({ name: 'knowledge', query: { ...returnQuery(item.id), q: item.normalized_query || item.raw_query } });
}

function message(error) {
  const detail = error?.response?.data?.detail;
  return typeof detail === 'string' ? detail : error?.message || '请检查服务';
}

async function loadSummary() {
  const seq = ++summarySeq;
  chartObserver?.disconnect();
  chart?.dispose();
  chart = null;
  loading.value = true;
  data.value = null;
  error.value = '';
  try {
    const result = feedback.value
      ? await fetchExperienceReport(range.value)
      : await fetchOperations(range.value, overview.value ? 'overview' : 'analysis');
    if (seq !== summarySeq) return;
    data.value = result;
    loading.value = false;
    await nextTick();
    if (seq !== summarySeq || !trendRef.value) return;
    const { mountOperationsTrend } = await import('./operationsTrend.js');
    if (seq !== summarySeq || !trendRef.value) return;
    chart = mountOperationsTrend(trendRef.value, result.trend, feedback.value);
    chartObserver = new ResizeObserver(() => chart?.resize());
    chartObserver.observe(trendRef.value);
  } catch (cause) {
    if (seq === summarySeq) error.value = `运营数据加载失败：${message(cause)}`;
  } finally {
    if (seq === summarySeq) loading.value = false;
  }
}

async function loadList(before) {
  const seq = ++listSeq;
  listLoading.value = true;
  listError.value = '';
  if (!before) {
    items.value = [];
    nextId.value = null;
  }
  try {
    const result = await fetchOperationQuestions({
      range: range.value, path: path.value || undefined, rating: rating.value || undefined, limit: 25, before_id: before || undefined,
    });
    if (seq !== listSeq) return;
    items.value = before ? [...items.value, ...result.items] : result.items;
    nextId.value = result.next_before_id;
  } catch (cause) {
    if (seq !== listSeq) return;
    failedCursor.value = before;
    listError.value = `问答列表加载失败：${message(cause)}`;
  } finally {
    if (seq === listSeq) listLoading.value = false;
  }
}

async function loadDetail() {
  const seq = ++detailSeq;
  detail.value = null;
  detailError.value = '';
  detailLoading.value = Boolean(logId.value);
  if (!logId.value) return;
  try {
    const result = await fetchOperationQuestion(logId.value);
    if (seq === detailSeq) detail.value = result;
  } catch (cause) {
    if (seq === detailSeq) detailError.value = `详情加载失败：${message(cause)}`;
  } finally {
    if (seq === detailSeq) detailLoading.value = false;
  }
}

function refresh() {
  loadSummary();
  if (!overview.value) loadList();
  if (logId.value) loadDetail();
}

watch(range, loadSummary, { immediate: true });
watch([range, path, rating], () => { if (!overview.value) loadList(); }, { immediate: true });
watch(logId, loadDetail, { immediate: true });
watch(detailRef, dialog => { if (dialog && !dialog.open) dialog.showModal(); });
onBeforeUnmount(() => {
  summarySeq++;
  listSeq++;
  detailSeq++;
  chartObserver?.disconnect();
  chart?.dispose();
});
</script>

<style scoped>
/* 4px 基准间距体系：卡片间 16px / 标题与说明 8px / 图文 4px */
.operations { display: grid; gap: 16px; color: var(--admin-ink); }
.operations-controls, .controls, .row { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.operations-controls { flex-wrap: wrap; gap: 12px; }
.controls { flex-wrap: wrap; justify-content: flex-start; gap: 8px; }
.filter-select { display: inline-flex; align-items: center; gap: 8px; font-size: 13px; color: var(--admin-muted); }
.filter-select select { max-width: 12rem; min-height: 36px; color: var(--admin-ink); font: inherit; border: 1px solid var(--admin-line); border-radius: 4px; background: var(--admin-surface); padding: 4px 8px; }
.operations h2, .operations h3 { margin: 0; font-family: var(--admin-editorial, inherit); font-weight: 400; font-synthesis: none; color: var(--admin-accent); }
.operations h2 { font-size: 18px; }
.operations h3 { font-size: 16px; }
.operations p { margin: 8px 0 0; color: var(--admin-muted); font-size: 13px; line-height: 1.55; }
.operations .answer { color: var(--admin-ink); white-space: pre-wrap; overflow-wrap: anywhere; }
.metrics, .columns { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 16px; }
.columns { grid-template-columns: repeat(2, minmax(0, 1fr)); }
.diagnostic-columns { grid-template-columns: repeat(3, minmax(0, 1fr)); }
.operations article { padding: var(--admin-card-inset); background: var(--admin-surface); border: 1px solid var(--admin-line); border-radius: var(--admin-card-radius); min-width: 0; }
.operations .report-meta { flex-basis: 100%; margin: 0; }
.metrics article { display: grid; gap: 8px; font-size: 13px; }
.metrics strong { font-size: 28px; line-height: 1.1; color: var(--admin-accent); }
.operations small { color: var(--admin-muted); display: block; line-height: 1.55; overflow-wrap: anywhere; }
.operations button { min-height: 36px; border: 1px solid var(--admin-line); background: var(--admin-surface); color: var(--admin-accent); border-radius: 2px; padding: 8px 12px; cursor: pointer; }
.operations button:hover:not(:disabled), .operations button[aria-pressed='true'] { background: var(--admin-selected); }
.operations button[aria-pressed='true'] { border-color: var(--admin-accent); font-weight: 600; }
.operations button:disabled { opacity: .6; cursor: wait; }
.row { width: 100%; text-align: left; min-height: 40px; overflow-wrap: anywhere; }
.operations .row { position: relative; padding: 8px; border: 0; border-top: 1px solid var(--admin-line); border-radius: 0; }
.operations .row:first-of-type { margin-top: 12px; }
.row b { white-space: nowrap; }
.path-row > :not(.path-fill) { position: relative; }
.path-fill { position: absolute; inset: 4px auto 4px 0; background: var(--admin-selected); border-radius: 2px; pointer-events: none; }
.chart { height: 184px; margin-top: 12px; }
.chart-key { display: inline-block; width: 8px; height: 8px; margin: 0 4px 0 0; border-radius: 2px; }
.chart-key--positive { background: #224b3d; }
.chart-key--negative { background: #a64032; margin-left: 8px; }
.operations .rule-note { margin-top: 12px; padding: 8px 12px; background: var(--admin-paper); border-radius: 2px; }
.question-list > button:last-child:not(.row) { margin-top: 12px; }
.question-list:focus { outline: 2px solid var(--admin-accent); outline-offset: 2px; }
.question-detail { width: min(720px, calc(100vw - 48px)); max-height: min(84dvh, 780px); padding: 24px; overflow: auto; color: var(--admin-ink); background: var(--admin-surface); border: 1px solid var(--admin-line); border-radius: var(--admin-card-radius); }
.question-detail::backdrop { background: rgb(16 30 24 / 46%); }
.question-detail p { margin: 8px 0 0; overflow-wrap: anywhere; }
.question-detail h4 { margin: 16px 0 8px; }
.citations { display: grid; gap: 8px; padding: 0 16px; overflow-wrap: anywhere; }
@media (max-width: 760px) {
  .columns { grid-template-columns: minmax(0, 1fr); }
}
@media (max-width: 560px) {
  .metrics { gap: 12px; }
  .metrics article { padding: 12px; align-content: start; }
  .metrics strong { font-size: 24px; }
}
</style>
