<template>
  <section class="operations">
    <header><div><h2>运营问答追溯</h2><p>按上海自然日划分时间窗口；近30天包含今日。无上期比较。</p></div><div class="controls"><button v-for="item in ranges" :key="item.key" :class="{ active: range === item.key }" @click="setQuery({ range: item.key, path: undefined, rating: undefined, logId: undefined })">{{ item.label }}</button><button @click="refresh">刷新</button></div></header>
    <p v-if="loading">正在加载运营数据…</p>
    <div v-if="error" role="alert">{{ error }} <button @click="refresh">重试</button></div>
    <template v-if="data">
      <p class="source">{{ modeLabel }} · 真实 {{ data.live_count ?? '—' }} 条 / 合成 {{ data.synthetic_count ?? '—' }} 条 · {{ data.timezone || '时区未提供' }} · {{ data.window_start }} 至 {{ data.window_end }} · 生成于 {{ data.generated_at || '未提供' }}</p>
      <p v-if="data.data_mode === 'empty'">当前时间范围暂无运营数据。</p>
      <div class="metrics">
        <div v-for="metric in metrics" :key="metric.label"><span>{{ metric.label }}</span><strong>{{ metric.value }}</strong><small>{{ metric.note }}</small></div>
      </div>
      <p class="source">环比：{{ data.comparison === null ? '暂无对比数据' : '接口未提供可展示的对比规则' }}。覆盖率和满意度为百分数；路径份额按比例换算。</p>
      <div class="columns">
        <article><h3>问答趋势</h3><div v-if="data.trend?.length" ref="trendRef" class="chart" /><p v-else>暂无趋势数据</p></article>
        <article><h3>问答路径 <small>点击筛选问答</small></h3><p v-if="!data.hit_distribution?.length">暂无路径数据</p><button v-for="item in data.hit_distribution" :key="item.level" class="row" @click="setQuery({ path: item.level, rating: undefined, logId: undefined })">{{ item.label }} <b>{{ item.count }} · {{ ratio(item.ratio) }}</b></button></article>
        <article><h3>主要来源</h3><p v-if="!data.top_sources?.length">暂无来源数据</p><div v-for="item in data.top_sources" :key="item.name" class="row">{{ item.name }} <b>{{ item.count }} · {{ ratio(item.ratio) }}</b></div><small>来源按接口统计口径展示，不代表已核验事实。</small></article>
        <article><h3>负反馈原因</h3><p v-if="!data.negative_reasons?.length">暂无负反馈原因</p><div v-for="item in data.negative_reasons" :key="item.label" class="row">{{ item.label }} <b>{{ item.count }}</b></div><button @click="setQuery({ rating: 'negative', path: undefined, logId: undefined })">追溯全部负反馈</button><p class="source">建议（规则）：优先复核负反馈关联回答及来源，确认后再补充知识；原因无法单独筛选。</p></article>
      </div>
      <article><h3>待处理知识盲区</h3><p v-if="!data.open_issues?.length">当前窗口无待处理问题</p><div v-for="issue in data.open_issues" :key="issue.id" class="row"><span>{{ issue.normalized_query }} · {{ issue.hit_count }} 次 · 最近 {{ issue.last_seen_at || '未提供' }}</span><button @click="openBlind(issue)">处理 / 知识补录</button></div></article>
    </template>
    <article><h3>问答记录</h3><p>筛选：{{ range }}{{ path ? ` · 路径 ${path}` : '' }}{{ rating ? ` · ${rating === 'negative' ? '负反馈' : '正反馈'}` : '' }} <button @click="setQuery({ path: undefined, rating: undefined, logId: undefined })">清除筛选</button></p>
      <p v-if="listLoading">加载问答中…</p><p v-else-if="listError" role="alert">{{ listError }} <button @click="loadList()">重试</button></p><p v-else-if="!items.length">当前筛选没有问答记录</p>
      <button v-for="item in items" :key="item.id" class="row" @click="setQuery({ logId: String(item.id) })"><span>{{ item.raw_query || item.normalized_query || '问题未提供' }} <small> · {{ item.created_at || '时间未提供' }} · {{ item.hit_level ?? '路径未提供' }} · {{ item.origin === 'synthetic' ? '合成样本' : item.origin === 'live' ? '真实记录' : '来源未提供' }} · {{ item.feedback?.rating || '无反馈' }}</small></span><b>详情</b></button>
      <button v-if="nextId && !listLoading" @click="loadList(nextId)">加载更多</button>
    </article>
    <article v-if="logId"><h3>问答详情 <button @click="setQuery({ logId: undefined })">关闭</button></h3><p v-if="detailLoading">加载详情中…</p><p v-else-if="detailError" role="alert">{{ detailError }} <button @click="loadDetail()">重试</button></p><template v-else-if="detail"><p><b>问题：</b>{{ show(detail.raw_query) }}</p><p><b>标准化问题：</b>{{ show(detail.normalized_query) }}</p><p><b>回答：</b>{{ show(detail.answer) }}</p><p><b>路径：</b>{{ show(detail.hit_level) }} · <b>输入：</b>{{ show(detail.input_mode) }} · <b>耗时：</b>{{ detail.latency_ms == null ? '未提供' : `${detail.latency_ms} ms` }} · <b>降级：</b>{{ detail.degraded == null ? '未知（路径无法识别）' : detail.degraded ? '是' : '否' }}</p><p><b>反馈：</b>{{ detail.feedback ? `${show(detail.feedback.rating)} / 原因 ${show(detail.feedback.reason_code)}` : '未提供' }} · <b>记录来源：</b>{{ detail.origin === 'synthetic' ? '合成样本' : detail.origin === 'live' ? '真实记录' : '未提供' }}</p><p><b>文字 / 语音 / 融合情绪：</b>{{ show(detail.text_emotion) }} / {{ show(detail.audio_emotion) }} / {{ show(detail.fused_emotion) }} · <b>置信度：</b>{{ show(detail.emotion_confidence) }} · <b>响应策略：</b>{{ show(detail.response_strategy) }}</p><h4>回答来源</h4><p v-if="!detail.sources?.length">未提供来源，无法核验回答依据。</p><ul v-else><li v-for="(source, index) in detail.sources" :key="index">{{ show(source.title) }} · {{ show(source.source) }}<p>{{ show(source.snippet) }}</p><small v-if="source.evidence_id || source.entry_id || source.revision_id || source.chunk_id">证据 {{ show(source.evidence_id) }} · 条目 {{ show(source.entry_id) }} · 版本 {{ show(source.revision_id) }} · 切块 {{ show(source.chunk_id) }}</small></li></ul><button v-if="detail.blind_spot_id != null" @click="openBlind({ id: detail.blind_spot_id, normalized_query: detail.normalized_query }, detail.id)">查看盲区并补录知识</button><button v-else @click="openKnowledge(detail)">前往知识补录</button></template></article>
  </section>
</template>
<script setup>
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import * as echarts from 'echarts';
import { fetchOperations, fetchOperationQuestions, fetchOperationQuestion } from '../../api/adminInsights.js';

const route = useRoute(); const router = useRouter();
const ranges = [{ key: 'today', label: '今日' }, { key: 'week', label: '本周' }, { key: 'month', label: '近30天' }];
const range = computed(() => ranges.some(x => x.key === route.query.range) ? route.query.range : 'week');
const path = computed(() => typeof route.query.path === 'string' ? route.query.path : '');
const rating = computed(() => ['positive', 'negative'].includes(route.query.rating) ? route.query.rating : '');
const logId = computed(() => typeof route.query.logId === 'string' ? route.query.logId : '');
const data = ref(null); const loading = ref(false); const error = ref('');
const items = ref([]); const nextId = ref(null); const listLoading = ref(false); const listError = ref('');
const detail = ref(null); const detailLoading = ref(false); const detailError = ref('');
const trendRef = ref(null); let chart; let summarySeq = 0; let listSeq = 0; let detailSeq = 0;
const modeLabel = computed(() => ({ real: '真实数据', demo: '演示数据', empty: '无数据' }[data.value?.data_mode] || '数据模式未提供'));
const show = value => value == null || value === '' ? '未提供' : value;
const percent = value => value == null ? '—' : `${value}%`;
const ratio = value => value == null ? '—' : `${(Number(value) * 100).toFixed(1)}%`;
const metrics = computed(() => [{ label: '问答交互', value: show(data.value.interaction_count), note: '当前窗口' }, { label: '服务会话', value: show(data.value.service_sessions), note: '按接口口径' }, { label: '满意度', value: percent(data.value.satisfaction_rate), note: `正向 ${show(data.value.positive_count)} / 负向 ${show(data.value.negative_count)}` }, { label: '反馈覆盖率', value: percent(data.value.feedback_coverage), note: `反馈 ${show(data.value.feedback_count)} 条` }]);
function setQuery(patch) { const query = { ...route.query, range: range.value, ...patch }; Object.keys(query).forEach(key => { if (query[key] === undefined || query[key] === '') delete query[key]; }); return router.replace({ query }); }
function openBlind(issue, id) { router.push({ name: 'blind-spots', query: { spotId: String(issue.id), q: issue.normalized_query || '', from: route.name, range: range.value, ...(id != null ? { logId: String(id) } : {}) } }); }
function openKnowledge(item) { router.push({ name: 'knowledge', query: { q: item.normalized_query || item.raw_query || '', from: route.name, range: range.value, logId: String(item.id) } }); }
function message(e) { return e?.response?.data?.detail || e?.message || '请检查服务'; }
async function loadSummary() { const seq = ++summarySeq; loading.value = true; data.value = null; error.value = ''; chart?.dispose(); chart = null; try { const result = await fetchOperations(range.value); if (seq !== summarySeq) return; data.value = result; await nextTick(); if (seq !== summarySeq || !trendRef.value || !result.trend?.length) return; chart = echarts.init(trendRef.value); chart.setOption({ tooltip: { trigger: 'axis' }, grid: { top: 20, bottom: 35, left: 40, right: 15 }, xAxis: { type: 'category', data: result.trend.map(x => x.date) }, yAxis: { type: 'value', minInterval: 1 }, series: [{ name: '问答量', type: 'line', data: result.trend.map(x => x.count) }] }); } catch (e) { if (seq === summarySeq) error.value = `运营数据加载失败：${message(e)}`; } finally { if (seq === summarySeq) loading.value = false; } }
async function loadList(before) { const seq = ++listSeq; listLoading.value = true; listError.value = ''; if (!before) { items.value = []; nextId.value = null; } try { const result = await fetchOperationQuestions({ range: range.value, ...(path.value ? { path: path.value } : {}), ...(rating.value ? { rating: rating.value } : {}), limit: 25, ...(before ? { before_id: before } : {}) }); if (seq !== listSeq) return; items.value = before ? [...items.value, ...result.items] : result.items; nextId.value = result.next_before_id; } catch (e) { if (seq === listSeq) listError.value = `问答列表加载失败：${message(e)}`; } finally { if (seq === listSeq) listLoading.value = false; } }
async function loadDetail() { const seq = ++detailSeq; detail.value = null; detailError.value = ''; detailLoading.value = !!logId.value; if (!logId.value) return; try { const result = await fetchOperationQuestion(logId.value); if (seq === detailSeq) detail.value = result; } catch (e) { if (seq === detailSeq) detailError.value = `详情加载失败：${message(e)}`; } finally { if (seq === detailSeq) detailLoading.value = false; } }
function refresh() { loadSummary(); loadList(); if (logId.value) loadDetail(); }
watch(range, loadSummary, { immediate: true }); watch([range, path, rating], () => loadList(), { immediate: true }); watch(logId, loadDetail, { immediate: true });
function resize() { chart?.resize(); } window.addEventListener('resize', resize);
onBeforeUnmount(() => { summarySeq++; listSeq++; detailSeq++; chart?.dispose(); window.removeEventListener('resize', resize); });
</script>
<style scoped>
.operations{display:grid;gap:12px;color:#241d16}.operations>header,.operations>article,.columns article{padding:16px;background:#fffaf2;border:1px solid #d4c8b8}.operations header,.controls,.row{display:flex;align-items:center;justify-content:space-between;gap:10px}.operations h2,.operations h3{margin:0 0 8px}.operations p,.source,small{color:#675a4e;font-size:12px;line-height:1.6}.controls{flex-wrap:wrap}button{border:1px solid #c9bba8;background:#fffaf2;color:#315e49;padding:7px;cursor:pointer}.active{background:#315e49;color:white}.metrics,.columns{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px}.metrics>div{display:grid;gap:5px;padding:14px;border:1px solid #d4c8b8;background:#fffaf2}.metrics strong{font-size:25px}.metrics span{font-size:12px}.columns{grid-template-columns:repeat(2,minmax(0,1fr))}.row{width:100%;text-align:left;padding:10px 0;border:0;border-top:1px solid #e3d9cc;background:transparent}.chart{height:220px}@media(max-width:720px){.metrics,.columns{grid-template-columns:1fr}.operations header{align-items:flex-start;flex-direction:column}}
</style>
