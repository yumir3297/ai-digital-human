<template>
  <section class="panel-card admin-panel">
    <h2 class="section-title">知识盲区处理</h2>
    <p class="section-subtitle">FAQ 保存或文档审核发布后，请到游客端按原问法复问，再在这里核对实际回答及当前出处。</p>
    <div v-if="handoffNotice" class="handoff-actions">
      <span>{{ handoffNotice }}</span>
      <el-button v-if="backLocation" text @click="router.push(backLocation)">返回原筛选</el-button>
      <el-button text @click="clearHandoff">查看全部盲区</el-button>
    </div>
    <el-button v-if="guideLoopEnabled" @click="showGuideLoop = !showGuideLoop">{{ showGuideLoop ? "返回盲区列表" : "GuideLoop 试验" }}</el-button>
    <GuideLoopPilotPanel v-if="guideLoopEnabled && showGuideLoop" />
    <div v-else>
    <el-button text @click="loadSpots">刷新盲区状态</el-button>

    <el-tabs v-model="activeTab">
      <el-tab-pane label="待处理" name="open">
        <el-skeleton v-if="loading" :rows="5" animated />
        <el-alert v-else-if="error" type="warning" :title="error" show-icon />
        <template v-else>
          <el-empty v-if="!spots.length" description="暂无符合条件的盲区" />
          <el-table v-else :data="pagedSpots" stripe>
            <el-table-column prop="normalized_query" label="规范问题" min-width="200" />
            <el-table-column label="游客原始问法" min-width="250">
              <template #default="{ row }">
                <el-tag v-for="(q, idx) in row.raw_query_samples" :key="idx" size="small" style="margin: 2px">
                  {{ q }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="被问次数" width="100">
              <template #default="{ row }">
                <el-tag type="warning">{{ row.hit_count }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="出现时间（北京）" width="164">
              <template #default="{ row }">
                <div>首次 {{ formatSeen(row.first_seen_at) }}</div>
                <div>最近 {{ formatSeen(row.last_seen_at) }}</div>
              </template>
            </el-table-column>
            <el-table-column label="游客复验" min-width="155">
              <template #default="{ row }"><BlindSpotVerification :spot="row" @verify="runVerification" /></template>
            </el-table-column>
            <el-table-column label="操作" width="200" fixed="right">
              <template #default="{ row }">
                <el-button type="primary" size="small" @click="openResolveDialog(row)">补充 FAQ</el-button>
                <el-button size="small" @click="openKnowledge(row)">补录知识</el-button>
              </template>
            </el-table-column>
          </el-table>
        </template>
      </el-tab-pane>

      <el-tab-pane label="已处理" name="resolved">
        <el-skeleton v-if="loading" :rows="5" animated />
        <el-alert v-else-if="error" type="warning" :title="error" show-icon />
        <el-empty v-else-if="!spots.length" description="暂无已登记补录的盲区" />
        <el-table v-else :data="pagedSpots" stripe>
          <el-table-column prop="normalized_query" label="规范问题" min-width="200" />
          <el-table-column prop="resolution_type" label="解决方式" width="100" />
          <el-table-column prop="resolved_faq_id" label="FAQ ID" width="200" />
          <el-table-column label="复验时间（北京）" width="164">
            <template #default="{ row }">{{ formatSeen(row.resolved_at) }}</template>
          </el-table-column>
          <el-table-column label="游客复验" min-width="155">
            <template #default="{ row }"><BlindSpotVerification :spot="row" @verify="runVerification" /></template>
          </el-table-column>
        </el-table>
      </el-tab-pane>
    </el-tabs>

    <div v-if="spots.length > pageSize" class="pagination-wrap">
      <el-pagination
        v-model:current-page="currentPage"
        :page-size="pageSize"
        :total="spots.length"
        layout="total, prev, pager, next"
        background
      />
    </div>

    <el-dialog v-model="dialogVisible" title="补充 FAQ" width="600px">
      <el-form :model="form" :rules="rules" ref="formRef" label-width="100px">
        <el-form-item label="FAQ ID" prop="faq_id">
          <el-input v-model="form.faq_id" placeholder="例如: faq_admin_卫生间位置_a3f2b1" />
        </el-form-item>
        <el-form-item label="分类" prop="category">
          <el-select v-model="form.category" placeholder="请选择分类">
            <el-option label="实用信息" value="实用信息" />
            <el-option label="景点信息" value="景点信息" />
            <el-option label="历史文化" value="历史文化" />
            <el-option label="游览路线" value="游览路线" />
            <el-option label="建筑艺术" value="建筑艺术" />
            <el-option label="景区概况" value="景区概况" />
          </el-select>
        </el-form-item>
        <el-form-item label="别名" prop="aliases">
          <el-input v-model="aliasInput" placeholder="输入别名后回车添加" @keyup.enter="addAlias" />
          <div style="margin-top: 8px">
            <el-tag v-for="(alias, idx) in form.aliases" :key="idx" closable @close="form.aliases.splice(idx, 1)" style="margin: 4px">
              {{ alias }}
            </el-tag>
          </div>
          <div style="color: #64748b; font-size: 12px; margin-top: 4px">游客原始问法会自动合并。请核对规范问法与补录内容一致。</div>
        </el-form-item>
        <el-form-item label="标准答案" prop="answer">
          <el-input v-model="form.answer" type="textarea" :rows="5" placeholder="请输入标准答案" />
        </el-form-item>
        <el-form-item label="信息来源" prop="sources">
          <el-input v-model="sourceInput" placeholder="输入来源后回车添加" @keyup.enter="addSource" />
          <div style="margin-top: 8px">
            <el-tag v-for="(src, idx) in form.sources" :key="idx" closable @close="form.sources.splice(idx, 1)" style="margin: 4px">
              {{ src }}
            </el-tag>
          </div>
          <div style="color: #64748b; font-size: 12px; margin-top: 4px">提示: 必须注明信息来源，至少一个非空</div>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" @click="submitResolve" :loading="submitting">核对后保存 FAQ</el-button>
      </template>
    </el-dialog>
    <el-dialog v-model="verificationVisible" title="游客复验结果" width="min(620px, 94vw)">
      <p v-if="verification">{{ verificationMessage(verification) }}</p>
      <template v-if="verification?.answer">
        <p>问答 #{{ verification.log_id }} · {{ verification.hit_level }}</p>
        <p class="verification-answer">{{ verification.answer }}</p>
        <ul v-if="verification.cited_sources.length" aria-label="回答实际采用的当前出处">
          <li v-for="source in verification.cited_sources" :key="source">{{ source }}</li>
        </ul>
      </template>
      <template #footer>
        <el-button @click="verificationVisible = false">关闭</el-button>
        <el-button v-if="canConfirmVerification" type="primary" :loading="verifying" @click="confirmVerification">确认回答准确并通过复验</el-button>
      </template>
    </el-dialog>
    </div>
  </section>
</template>

<script setup>
import { ref, computed, onUnmounted, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import { fetchBlindSpots, resolveBlindSpotWithFAQ, verifyBlindSpot } from "../../api/admin";
import GuideLoopPilotPanel from "../../components/GuideLoopPilotPanel.vue";
import BlindSpotVerification from "../../components/knowledge/BlindSpotVerification.vue";

const guideLoopEnabled = import.meta.env.DEV && import.meta.env.VITE_GUIDE_LOOP_PILOT === "1";
const route = useRoute();
const router = useRouter();
const showGuideLoop = ref(false);
const activeTab = ref("open");
const loading = ref(false);
const error = ref("");
const spots = ref([]);
const verification = ref(null);
const verificationVisible = ref(false);
const verifying = ref(false);
const canConfirmVerification = computed(() => verification.value?.result === "passed"
  && verification.value.blind_spot.verification_log_id !== verification.value.log_id);
let verificationGeneration = 0;

const currentPage = ref(1);
const handoffNotice = ref("");
const pageSize = 15;
const seenFormat = new Intl.DateTimeFormat("zh-CN", {
  timeZone: "Asia/Shanghai", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
});
const formatSeen = value => Number.isNaN(Date.parse(value)) ? "—" : seenFormat.format(new Date(value));
let loadGeneration = 0;
const backLocation = computed(() => {
  const source = allowedSource(route.query.from);
  if (!source) return null;
  const { range, path, rating, logId } = route.query;
  return { path: source.path, query: { range, path, rating, logId } };
});

function clearHandoff() {
  router.replace({ name: "blind-spots", query: {} });
}

const pagedSpots = computed(() => {
  const start = (currentPage.value - 1) * pageSize;
  return spots.value.slice(start, start + pageSize);
});

const dialogVisible = ref(false);
const submitting = ref(false);
const currentSpot = ref(null);
const formRef = ref(null);
const aliasInput = ref("");
const sourceInput = ref("");

const form = ref({
  faq_id: "",
  category: "",
  aliases: [],
  answer: "",
  sources: [],
});

const rules = {
  faq_id: [{ required: true, message: "请输入 FAQ ID", trigger: "blur" }],
  category: [{ required: true, message: "请选择分类", trigger: "change" }],
  answer: [{ required: true, message: "请输入标准答案", trigger: "blur" }],
};

async function loadSpots() {
  const generation = ++loadGeneration;
  loading.value = true;
  error.value = "";
  currentPage.value = 1;
  try {
    const parsedId = Number(route.query.spotId);
    const spotId = Number.isSafeInteger(parsedId) && parsedId > 0 ? parsedId : undefined;
    const query = String(route.query.q || "").trim();
    const source = allowedSource(route.query.from);
    const exact = Boolean(spotId || query);
    const loaded = await fetchBlindSpots(activeTab.value, 50, exact ? { spotId: spotId || undefined, normalizedQuery: query || undefined } : {});
    if (generation !== loadGeneration) return;
    if (exact && loaded.length && loaded[0].status !== activeTab.value) {
      activeTab.value = loaded[0].status;
    }
    spots.value = loaded;
    handoffNotice.value = exact ? `${source ? `已从${source.label}定位` : "定位盲区"}：${query || loaded[0]?.normalized_query || "所选盲区"}${route.query.logId ? `（记录 ${route.query.logId}）` : ""}` : "";
  } catch (e) {
    if (generation === loadGeneration) error.value = `加载失败: ${e?.response?.data?.detail || e.message}`;
  } finally {
    if (generation === loadGeneration) loading.value = false;
  }
}

function allowedSource(value) {
  const sources = { dashboard: { label: "管理总览", path: "/admin/dashboard" }, analytics: { label: "问答分析", path: "/admin/analytics" }, "experience-report": { label: "游客反馈", path: "/admin/experience-report" } };
  return typeof value === "string" && Object.hasOwn(sources, value) ? sources[value] : null;
}

function openKnowledge(spot) {
  const source = allowedSource(route.query.from);
  router.push({ path: "/admin/knowledge", query: { q: spot.normalized_query, spotId: String(spot.id), from: "blind-spots", returnTo: source?.path || undefined, range: source ? String(route.query.range || "") : undefined, path: source ? String(route.query.path || "") : undefined, rating: source ? String(route.query.rating || "") : undefined, logId: source ? String(route.query.logId || "") : undefined } });
}

function openResolveDialog(spot) {
  currentSpot.value = spot;
  const timestamp = Date.now().toString().slice(-6);
  const normalized = spot.normalized_query
    .replace(/[^a-zA-Z0-9\u4e00-\u9fa5_-]/g, "_")
    .replace(/_+/g, "_")
    .slice(0, 20)
    .replace(/^_|_$/g, "");
  form.value = {
    faq_id: spot.resolved_faq_id || `faq_admin_${normalized}_${timestamp}`,
    category: "实用信息",
    aliases: [spot.normalized_query],
    answer: "",
    sources: [],
  };
  aliasInput.value = "";
  sourceInput.value = "";
  dialogVisible.value = true;
}

function verificationMessage({ result, log_id, blind_spot }) {
  if (result === "passed") return blind_spot.verification_log_id === log_id
    ? "复验通过：已确认游客回答及当前出处。"
    : "出处核验通过。请阅读实际回答，确认准确后完成复验。";
  const messages = {
    incomplete: "复验未通过：游客回答未完整结束。",
    answer_failed: "复验未通过：游客回答没有走可核验的知识回答路径。",
    missing_evidence: "复验未通过：回答没有采用当前补录内容的出处。",
    version_changed: "复验未通过：补录版本已变化，请重新发布并复问。",
  };
  return messages[result] || "尚无发布后的非缓存游客复问。请按原问法在游客端复问后再核对。";
}

async function runVerification(spot) {
  const generation = ++verificationGeneration;
  try {
    const result = await verifyBlindSpot(spot.id);
    if (generation !== verificationGeneration) return;
    verification.value = result;
    verificationVisible.value = true;
    await loadSpots();
  } catch (e) {
    if (generation !== verificationGeneration) return;
    ElMessage.warning(e?.response?.data?.message || e.message);
    await loadSpots();
  }
}

async function confirmVerification() {
  if (!canConfirmVerification.value || verifying.value) return;
  const { blind_spot, log_id } = verification.value;
  const generation = ++verificationGeneration;
  verifying.value = true;
  try {
    const result = await verifyBlindSpot(blind_spot.id, { log_id, version: blind_spot.verification_version });
    if (generation !== verificationGeneration) return;
    verification.value = result;
    if (activeTab.value !== "resolved") activeTab.value = "resolved";
    else await loadSpots();
  } catch (e) {
    if (generation !== verificationGeneration) return;
    ElMessage.warning(e?.response?.data?.message || e.message);
    verificationVisible.value = false;
    await loadSpots();
  } finally {
    verifying.value = false;
  }
}

function addAlias() {
  const val = aliasInput.value.trim();
  if (val && !form.value.aliases.includes(val)) {
    form.value.aliases.push(val);
    aliasInput.value = "";
  }
}

function addSource() {
  const val = sourceInput.value.trim();
  if (val && !form.value.sources.includes(val)) {
    form.value.sources.push(val);
    sourceInput.value = "";
  }
}

async function submitResolve() {
  if (!formRef.value) return;
  await formRef.value.validate(async (valid) => {
    if (!valid) return;
    if (form.value.sources.length === 0) {
      ElMessage.warning("至少添加一个信息来源");
      return;
    }
    submitting.value = true;
    try {
      const res = await resolveBlindSpotWithFAQ(currentSpot.value.id, form.value);
      ElMessage.success(`FAQ 已保存并刷新（${res.faq_index_count} 条）。请到游客端复问核对回答和出处。`);
      dialogVisible.value = false;
      loadSpots();
    } catch (e) {
      const detail = e?.response?.data?.detail;
      if (detail?.code === "faq_saved_reload_failed") {
        ElMessage.warning(detail.message);
        dialogVisible.value = false;
        await loadSpots();
      } else {
        ElMessage.error(`提交失败: ${detail || e.message}`);
      }
    } finally {
      submitting.value = false;
    }
  });
}

watch(() => [route.query.spotId, route.query.q, route.query.from, route.query.range, route.query.path, route.query.rating, route.query.logId, activeTab.value], loadSpots, { immediate: true });
onUnmounted(() => { loadGeneration += 1; verificationGeneration += 1; });
</script>

<style scoped>
.admin-panel {
  padding: 24px;
}

.pagination-wrap {
  display: flex;
  justify-content: center;
  margin-top: 16px;
}

.handoff-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 12px;
  background: var(--admin-selected, #efeae0);
  border: 1px solid #ddd5c3;
  padding: 8px 12px;
  border-radius: 4px;
  margin: 12px 0;
}

.verification-answer {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
</style>
