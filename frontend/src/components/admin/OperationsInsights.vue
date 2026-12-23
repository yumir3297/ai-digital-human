<template>
  <section class="operations" aria-label="运营问答追溯">
    <header class="operations-controls">
      <div>
        <h2>运营问答追溯</h2>
        <p>上海自然日 · 包含今日 · 暂无上期对比</p>
      </div>
      <div class="controls" aria-label="选择统计范围">
        <button v-for="item in ranges" :key="item.key" type="button" :aria-pressed="range === item.key"
          @click="setQuery({ range: item.key, path: undefined, rating: undefined, logId: undefined })">{{ item.label }}</button>
        <button type="button" @click="refresh">刷新</button>
      </div>
    </header>

    <p v-if="loading" role="status">正在加载运营数据…</p>
    <p v-else-if="error" role="alert">{{ error }} <button @click="refresh">重试</button></p>
    <template v-else-if="data">
      <p class="source">
        {{ modeLabel }} · 合成 {{ data.synthetic_count }} 条 · {{ data.data_mode === 'demo' ? '本机实测' : '运营记录' }} {{ data.live_count }} 条
        · {{ dayLabel(data.window_start) }} 至 {{ data.trend.at(-1)?.date }} · 更新于 {{ timeLabel(data.generated_at) }}
      </p>
      <div class="metrics">
        <article v-for="metric in metrics" :key="metric.label">
          <span>{{ metric.label }}</span><strong>{{ metric.value }}</strong><small>{{ metric.note }}</small>
        </article>
      </div>
      <p v-if="!data.interaction_count">当前时间范围没有问答记录。</p>
      <div class="columns">
        <article>
          <h3>问答趋势</h3>
          <div ref="trendRef" class="chart" aria-label="按日分组的问答量趋势图" />
        </article>
        <article>
          <h3>待处理知识盲区</h3>
          <p>当前工单，频次为累计值。可点开检查原问法和补录方式。</p>
          <p v-if="!data.open_issues.length">暂无待处理盲区。</p>
          <button v-for="issue in data.open_issues" :key="issue.id" class="row" @click="openBlind(issue)">
            <span>{{ issue.normalized_query }}</span><b>{{ issue.hit_count }} 次 ›</b>
          </button>
        </article>
        <article>
          <h3>回答路径</h3>
          <p v-if="!data.hit_distribution.length">暂无路径记录。</p>
          <button v-for="item in data.hit_distribution" :key="item.level" class="row" :aria-pressed="path === item.level"
            @click="filterQuestions({ path: item.level, rating: undefined })">{{ item.label }} <b>{{ item.count }} · {{ ratio(item.ratio) }}</b></button>
        </article>
        <article>
          <h3>负反馈原因</h3>
          <p v-if="!data.negative_reasons.length">暂无负反馈。</p>
          <div v-for="item in data.negative_reasons" :key="item.label" class="row">{{ item.label }} <b>{{ item.count }}</b></div>
          <button v-if="data.negative_count" @click="filterQuestions({ rating: 'negative', path: undefined })">追溯全部负反馈</button>
          <p v-if="data.negative_count">规则建议：先核对负反馈对应回答和来源，再决定是否补充资料。</p>
        </article>
      </div>
    </template>

    <article ref="questionsRef" tabindex="-1">
      <h3>问答记录</h3>
      <p>{{ ranges.find(item => item.key === range)?.label }}{{ path ? ` · 路径 ${path}` : '' }}{{ rating ? ` · ${ratingLabel(rating)}` : '' }}
        <button v-if="path || rating" @click="filterQuestions({ path: undefined, rating: undefined })">清除筛选</button>
      </p>
      <p v-if="listLoading" role="status">加载问答中…</p>
      <p v-else-if="listError" role="alert">{{ listError }} <button @click="loadList(failedCursor)">重试</button></p>
      <p v-else-if="!items.length">当前筛选没有问答记录。</p>
      <button v-for="item in items" :key="item.id" class="row" @click="showDetail(item.id)">
        <span>{{ item.raw_query || item.normalized_query }}
          <small>{{ timeLabel(item.created_at) }} · {{ show(item.hit_level) }} · {{ originLabel(item.origin) }} · {{ ratingLabel(item.feedback?.rating) }}</small>
        </span><b>详情 ›</b>
      </button>
      <button v-if="nextId && !listLoading && !listError" @click="loadList(nextId)">加载更多</button>
    </article>

    <article v-if="logId" ref="detailRef" tabindex="-1">
      <div class="operations-controls"><h3>问答详情 #{{ logId }}</h3><button @click="setQuery({ logId: undefined })">关闭</button></div>
      <p v-if="detailLoading" role="status">加载详情中…</p>
      <p v-else-if="detailError" role="alert">{{ detailError }} <button @click="loadDetail">重试</button></p>
      <template v-else-if="detail">
        <p><b>游客原问：</b>{{ show(detail.raw_query) }}</p>
        <p><b>规范问法：</b>{{ show(detail.normalized_query) }}</p>
        <p class="answer"><b>回答：</b>{{ show(detail.answer) }}</p>
        <p><b>路径：</b>{{ show(detail.hit_level) }} · <b>输入：</b>{{ show(detail.input_mode) }} · <b>耗时：</b>{{ detail.latency_ms == null ? '未提供' : `${detail.latency_ms} ms` }} · <b>降级：</b>{{ detail.degraded == null ? '未知' : detail.degraded ? '是' : '否' }}</p>
        <p><b>反馈：</b>{{ ratingLabel(detail.feedback?.rating) }}<template v-if="detail.feedback?.reason_code"> · {{ reasonLabel(detail.feedback.reason_code) }}</template> · <b>记录来源：</b>{{ originLabel(detail.origin) }}</p>
        <p><b>文字 / 语音 / 融合情绪：</b>{{ show(detail.text_emotion) }} / {{ show(detail.audio_emotion) }} / {{ show(detail.fused_emotion) }} · <b>置信度：</b>{{ show(detail.emotion_confidence) }} · <b>响应策略：</b>{{ show(detail.response_strategy) }}</p>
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
    </article>

    <article v-if="data?.top_sources.length">
      <h3>回答中提及的主要来源</h3>
      <p>同一回答内相同标题计一次；占比以全部来源提及为分母。</p>
      <div v-for="item in data.top_sources" :key="item.name" class="row">{{ item.name }} <b>{{ item.count }} · {{ ratio(item.ratio) }}</b></div>
    </article>
  </section>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { BarChart } from 'echarts/charts';
import { AriaComponent, GridComponent, TooltipComponent } from 'echarts/components';
import { init, use } from 'echarts/core';
import { CanvasRenderer } from 'echarts/renderers';
import { fetchOperations, fetchOperationQuestions, fetchOperationQuestion } from '../../api/adminInsights.js';

use([AriaComponent, BarChart, CanvasRenderer, GridComponent, TooltipComponent]);

const route = useRoute();
const router = useRouter();
const ranges = [{ key: 'today', label: '今日' }, { key: 'week', label: '近 7 日' }, { key: 'month', label: '近 30 日' }];
const range = computed(() => ranges.some(item => item.key === route.query.range) ? route.query.range : 'week');
const path = computed(() => typeof route.query.path === 'string' ? route.query.path : '');
const rating = computed(() => ['positive', 'negative'].includes(route.query.rating) ? route.query.rating : '');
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
let summarySeq = 0;
let listSeq = 0;
let detailSeq = 0;

const timeFormat = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai', month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit',
});
const numberFormat = new Intl.NumberFormat('zh-CN');
const modeLabel = computed(() => ({ real: '运营数据', demo: '演示数据', empty: '无数据' })[data.value?.data_mode]);
const percent = value => value == null ? '—' : `${value}%`;
const ratio = value => value == null ? '—' : `${(value * 100).toFixed(1)}%`;
const show = value => value == null || value === '' ? '未提供' : value;
const timeLabel = value => value && !Number.isNaN(Date.parse(value)) ? timeFormat.format(new Date(value)) : '未提供';
const dayLabel = value => value?.slice(0, 10) || '未提供';
const ratingLabel = value => ({ positive: '好评', negative: '差评' })[value] || '未评价';
const reasonLabel = value => ({ accuracy: '回答不准确', detail: '内容不够详细', recommendation: '推荐不符合需求', latency: '回复等待较久', other: '其他建议' })[value] || value;
function originLabel(value) {
  if (value === 'synthetic') return '合成样本';
  if (value === 'live') return data.value?.data_mode === 'demo' ? '本机实测' : '运营记录';
  return '未识别';
}
const metrics = computed(() => {
  const report = data.value;
  const rated = report.feedback_count;
  return [
    { label: '问答交互', value: numberFormat.format(report.interaction_count), note: '当前窗口的保存记录' },
    { label: '服务会话', value: numberFormat.format(report.service_sessions), note: '按会话编号去重' },
    { label: '满意度', value: percent(report.satisfaction_rate), note: rated ? `好评 ${report.positive_count} / 差评 ${report.negative_count}` : '无有效评价' },
    { label: '反馈覆盖率', value: percent(report.feedback_coverage), note: `${rated} 条有效评价` },
  ];
});

function setQuery(patch) {
  return router.replace({ query: { ...route.query, range: range.value, ...patch } });
}

async function filterQuestions(filters) {
  await setQuery({ ...filters, logId: undefined });
  questionsRef.value?.focus();
}

async function showDetail(id) {
  await setQuery({ logId: String(id) });
  detailRef.value?.focus();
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
  chart?.dispose();
  chart = null;
  loading.value = true;
  data.value = null;
  error.value = '';
  try {
    const result = await fetchOperations(range.value);
    if (seq !== summarySeq) return;
    data.value = result;
    loading.value = false;
    await nextTick();
    if (seq !== summarySeq || !trendRef.value) return;
    chart = init(trendRef.value);
    chart.setOption({
      color: ['#37705a'], aria: { enabled: true }, tooltip: { trigger: 'axis' },
      grid: { top: 14, bottom: 36, left: 42, right: 15 },
      xAxis: { type: 'category', data: result.trend.map(item => item.date.slice(5)) },
      yAxis: { type: 'value', minInterval: 1 },
      series: [{ name: '问答量', type: 'bar', data: result.trend.map(item => item.count), barMaxWidth: 36 }],
    });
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
  loadList();
  if (logId.value) loadDetail();
}

watch(range, loadSummary, { immediate: true });
watch([range, path, rating], () => loadList(), { immediate: true });
watch(logId, loadDetail, { immediate: true });
function resize() { chart?.resize(); }
window.addEventListener('resize', resize);
onBeforeUnmount(() => {
  summarySeq++;
  listSeq++;
  detailSeq++;
  chart?.dispose();
  window.removeEventListener('resize', resize);
});
</script>

<style scoped>
.operations { display: grid; gap: 12px; color: var(--admin-ink); }
.operations-controls, .controls, .row { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.operations-controls { flex-wrap: wrap; }
.controls { flex-wrap: wrap; justify-content: flex-start; }
.operations h2, .operations h3 { margin: 0 0 6px; }
.operations h2 { font-size: 19px; }
.operations h3 { font-size: 16px; }
.operations p { margin: 4px 0; color: var(--admin-muted); font-size: 13px; line-height: 1.6; }
.operations .answer { color: var(--admin-ink); white-space: pre-wrap; overflow-wrap: anywhere; }
.metrics, .columns { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; }
.columns { grid-template-columns: repeat(2, minmax(0, 1fr)); }
.operations article { padding: 14px 16px; background: var(--admin-surface); border: 1px solid var(--admin-line); border-radius: 8px; min-width: 0; }
.metrics article { display: grid; gap: 4px; font-size: 13px; }
.metrics strong { font-size: 28px; color: var(--admin-accent); }
.operations small { color: var(--admin-muted); display: block; line-height: 1.6; overflow-wrap: anywhere; }
.operations button { border: 1px solid var(--admin-line); background: var(--admin-surface); color: var(--admin-accent); border-radius: 6px; padding: 6px 10px; cursor: pointer; }
.operations button:hover, .operations button[aria-pressed='true'] { background: var(--admin-selected); }
.row { width: 100%; text-align: left; min-height: 36px; overflow-wrap: anywhere; }
.operations .row { padding: 7px 0; border: 0; border-top: 1px solid var(--admin-line); border-radius: 0; }
.row b { white-space: nowrap; }
.chart { height: 180px; }
.citations { display: grid; gap: 8px; padding: 0 18px; overflow-wrap: anywhere; }
@media (max-width: 760px) {
  .metrics { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .columns { grid-template-columns: minmax(0, 1fr); }
}
</style>
