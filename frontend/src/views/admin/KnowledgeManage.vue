<template>
  <section class="knowledge-layout">
    <header class="panel-card knowledge-hero">
      <div class="hero-copy">
        <h2>知识资产管理</h2>
        <p>
          统一维护景区讲解资料、游客高频问题与运营补录内容，让导览回答可检索、可追溯，也更适合现场答辩展示。
        </p>
        <div class="hero-pills">
          <span class="hero-pill">
            <el-icon><Collection /></el-icon>
            知识池共 {{ formatNumber(entries.length) }} 条
          </span>
          <span class="hero-pill muted">覆盖 {{ formatNumber(categoryCount) }} 个知识分类</span>
          <span v-if="lastUpdatedAt" class="hero-pill muted">更新于 {{ lastUpdatedAt }}</span>
        </div>
      </div>

      <div class="hero-side">
        <div class="hero-status">
          <span class="hero-status-label">当前状态</span>
          <strong>{{ statusSummary }}</strong>
          <p>{{ statusDescription }}</p>
        </div>
        <div class="hero-actions">
          <el-button v-if="returnLocation" @click="returnToSource">返回来源</el-button>
          <el-button :icon="RefreshRight" :loading="loading" @click="loadEntries">刷新快照</el-button>
          <el-button type="primary" :icon="Plus" @click="openDialog()">新增知识</el-button>
        </div>
      </div>
    </header>

    <el-alert
      v-if="error"
      type="warning"
      :title="error"
      :closable="false"
      show-icon
    >
      <template #default>
        <el-button link type="primary" @click="loadEntries">重新加载</el-button>
      </template>
    </el-alert>

    <ImportBatchPanel :entries="entries" @changed="loadEntries" />
    <PublicationStatus :job="publicationJob" :retrying="retryingPublication" @retry="retryPublication" @recover="recoverPublication" />

    <div class="stat-grid" v-loading="loading && !entries.length">
      <article
        v-for="card in summaryCards"
        :key="card.key"
        class="stat-card"
        :style="{ '--accent': card.accent, '--accent-soft': card.soft }"
      >
        <div class="stat-card-top">
          <span class="stat-icon">
            <el-icon><component :is="card.icon" /></el-icon>
          </span>
        </div>
        <div class="stat-body">
          <span class="stat-label">{{ card.label }}</span>
          <strong class="stat-value">{{ formatNumber(card.value) }}</strong>
          <p class="stat-note">{{ card.note }}</p>
        </div>
      </article>
    </div>

    <div class="knowledge-main">
      <article class="panel-card knowledge-table-card">
        <div class="card-heading">
          <div>
            <h3>知识资产快照</h3>
            <p>围绕景区知识池进行检视、筛选与编辑，支撑讲解内容、游客问答与后续盲区补录。</p>
          </div>
          <div class="heading-meta">
            <span v-if="error">{{ lastUpdatedAt ? '上次加载的快照，可能已过期' : '知识数据不可用' }}</span>
            <span v-else>{{ formatNumber(filteredEntries.length) }} / {{ formatNumber(entries.length) }} 条</span>
            <el-tag
              v-if="activeFilterCount"
              size="small"
              type="warning"
              effect="plain"
            >
              已启用 {{ activeFilterCount }} 项筛选
            </el-tag>
          </div>
        </div>

        <div class="filter-toolbar">
          <el-input
            v-model="searchQuery"
            clearable
            class="search-input"
            placeholder="搜索标题、来源、别名"
          />
          <el-select
            v-model="selectedCategory"
            clearable
            class="category-select"
            placeholder="全部分类"
          >
            <el-option
              v-for="category in categoryOptions"
              :key="category"
              :label="category"
              :value="category"
            />
          </el-select>
        </div>

        <el-alert v-if="handoffNotice" :title="handoffNotice" type="info" :closable="false" />
        <el-button v-if="blindSpotId" text @click="router.push({ path: '/admin/blind-spots', query: { spotId: blindSpotId } })">返回盲区复验</el-button>
        <div class="workspace-toolbar">
          <span>{{ selectedRows.length }} 条草稿已选</span>
          <el-button type="primary" :disabled="!!error || !selectedRows.length" :loading="publishing" @click="publishSelected">发布选中草稿</el-button>
        </div>

        <el-skeleton v-if="loading" :rows="6" animated />
        <el-empty v-else-if="error && !lastUpdatedAt" description="知识列表暂不可用，请重新加载" />
        <el-empty v-else-if="!entries.length" description="暂无知识条目，可先导入资料或手动新增" />
        <el-empty v-else-if="!filteredEntries.length" description="当前筛选条件下暂无符合条目" />
        <div v-else class="table-shell">
          <el-table :data="pagedEntries" stripe class="knowledge-table" row-key="id" @selection-change="selectedRows = $event">
            <el-table-column type="selection" width="44" :selectable="(row) => Boolean(row.draft_revision_id) && !row.withdrawn_at" />
            <el-table-column label="状态" width="104">
              <template #default="{ row }">
                <el-tag v-if="row.withdrawn_at" size="small" type="danger">已下架</el-tag>
                <el-tag v-else-if="row.draft_revision_id" size="small" type="warning">待发布</el-tag>
                <el-tag v-else size="small" type="success">已发布</el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="title" label="标题" min-width="240">
              <template #default="{ row }">
                <div class="title-cell">
                  <strong>{{ row.title }}</strong>
                  <p>{{ summarizeContent(row.content) }}</p>
                  <small v-if="row.source_document_version_id">来源文档版本 {{ row.source_document_version_id }}<template v-if="row.section_path"> · {{ row.section_path }}</template>；内容可能经人工修改，需核对来源。</small>
                  <small v-if="isOcrDerived(row)">含 OCR 识别内容，可能有错漏，请对照原文件核对。</small>
                </div>
              </template>
            </el-table-column>

            <el-table-column prop="category" label="分类" width="132">
              <template #default="{ row }">
                <el-tag class="category-tag" effect="plain">{{ row.category || "未分类" }}</el-tag>
              </template>
            </el-table-column>

            <el-table-column prop="source" label="来源" width="160" show-overflow-tooltip>
              <template #default="{ row }">
                <span class="source-text">{{ sourceLabel(row.source) }}</span>
              </template>
            </el-table-column>

            <el-table-column label="别名" width="160">
              <template #default="{ row }">
                <div v-if="row.aliases?.length" class="alias-list">
                  <el-tag
                    v-for="alias in row.aliases.slice(0, 2)"
                    :key="alias"
                    size="small"
                    effect="plain"
                  >
                    {{ alias }}
                  </el-tag>
                  <span v-if="row.aliases.length > 2" class="alias-more">+{{ row.aliases.length - 2 }}</span>
                </div>
                <span v-else class="muted-text">暂无别名</span>
              </template>
            </el-table-column>

            <el-table-column label="操作" width="260" fixed="right">
              <template #default="{ row }">
                <div class="table-actions">
                  <el-button type="primary" size="small" @click="openDialog(row)">编辑</el-button>
                  <el-button v-if="row.source_document_version_id" size="small" @click="downloadSource(row)">下载原件</el-button>
                  <el-button v-if="row.draft_revision_id && row.source_document_version_id" size="small" :loading="previewBusy === row.id" @click="previewUnderstanding(row)">理解预览</el-button>
                  <el-button v-if="row.draft_revision_id" size="small" type="success" plain @click="publishRows([row])">发布</el-button>
                  <el-button v-if="row.draft_revision_id" size="small" plain @click="discardDraft(row)">丢弃草稿</el-button>
                  <el-button v-if="!row.withdrawn_at" type="danger" size="small" plain @click="handleDelete(row)">下架</el-button>
                </div>
              </template>
            </el-table-column>
          </el-table>
        </div>

        <div v-if="filteredEntries.length > pageSize" class="pagination-wrap">
          <div class="pagination-note">
            当前显示第 {{ formatNumber(visibleStart) }} - {{ formatNumber(visibleEnd) }} 条
          </div>
          <el-pagination
            v-model:current-page="currentPage"
            :page-size="pageSize"
            :total="filteredEntries.length"
            layout="total, prev, pager, next"
            background
          />
        </div>
      </article>

      <aside class="knowledge-side">
        <article class="panel-card side-card">
          <div class="side-heading">
            <div>
              <h3>运营动作区</h3>
            </div>
            <el-tag size="small" type="success" effect="plain">核心操作</el-tag>
          </div>

          <div class="action-list">
            <div class="action-item">
              <div class="action-copy">
                <strong>资料导入草稿</strong>
                <p>将资料更新写入草稿区，逐条检查并确认后再发布给游客。</p>
              </div>
              <el-button :icon="UploadFilled" :loading="syncing" @click="handleSync">导入至草稿</el-button>
            </div>

            <div class="action-item">
              <div><strong>刷新 FAQ</strong><p>重新读取当前进程的 FAQ，不重新导入资料；其他进程及语义索引需另行检查。</p></div>
              <el-button :loading="refreshingFaq" @click="handleRefreshFaq">刷新 FAQ</el-button>
            </div>

            <div class="action-item">
              <div class="action-copy">
                <strong>重建向量索引</strong>
                <p>知识内容更新后重建检索索引，保证讲解问答命中率与资料可追溯性。</p>
              </div>
              <el-button :icon="Operation" :loading="rebuilding" @click="handleRebuildIndex">开始重建</el-button>
            </div>

            <div class="action-item compact">
              <div class="action-copy">
                <strong>人工补录知识</strong>
                <p>补充现场讲解口径、文化细节与游客常见追问，体现运营闭环能力。</p>
              </div>
              <el-button type="primary" plain :icon="EditPen" @click="openDialog()">新增条目</el-button>
            </div>
          </div>
        </article>

        <article class="panel-card side-card">
          <div class="side-heading">
            <div>
              <h3>当前工作面</h3>
            </div>
          </div>

          <div class="status-list">
            <div class="status-row">
              <span>页面状态</span>
              <strong :class="statusToneClass">{{ statusSummary }}</strong>
            </div>
            <div class="status-row">
              <span>当前筛选</span>
              <strong>{{ filterSummary }}</strong>
            </div>
            <div class="status-row">
              <span>当前分页</span>
              <strong>第 {{ currentPage }} / {{ totalPages }} 页</strong>
            </div>
            <div class="status-row">
              <span>最近刷新</span>
              <strong>{{ lastUpdatedAt || "尚未加载" }}</strong>
            </div>
          </div>
        </article>

        <article class="panel-card side-card guidance-card">
          <div class="side-heading">
            <div>
              <h3>录入规范提示</h3>
            </div>
          </div>
          <ul>
            <li>标题尽量贴近游客提问口径，便于讲解与检索统一。</li>
            <li>来源字段优先填写官方资料、运营补录或专题整理渠道。</li>
            <li>别名建议补充口语表达和景点俗称，提升问答命中率。</li>
          </ul>
        </article>
      </aside>
    </div>

    <el-dialog v-model="previewVisible" title="知识理解候选（待人工核对）" width="680px">
      <el-alert type="warning" :closable="false" title="引用存在不代表候选事实正确；请逐项对照原文。此预览不会自动保存或发布。" />
      <el-alert v-if="previewResult?.source_extraction_method === 'ocr_mixed'" type="warning" :closable="false" title="来源文字包含 OCR 识别结果，请对照原始文件核对错漏。" />
      <p v-if="previewResult?.mode === 'synthetic_stub'">本地演示模式：仅摘录原文，未调用 AI 模型。</p>
      <h4>候选内容</h4><p>{{ previewResult?.candidate?.content }}</p>
      <h4>引用原文</h4><p>{{ previewResult?.candidate?.quote }}</p>
      <h4>来源全文（{{ previewResult?.section_path }}）</h4><pre style="white-space: pre-wrap; max-height: 240px; overflow: auto">{{ previewResult?.source_text }}</pre>
      <template #footer><el-button @click="previewVisible = false">关闭</el-button><el-button type="primary" @click="editPreview">带入编辑草稿</el-button></template>
    </el-dialog>

    <el-dialog
      v-model="dialogVisible"
      :title="isEdit ? '编辑知识条目' : '新增知识条目'"
      width="640px"
      class="knowledge-dialog"
    >
      <div class="dialog-intro">
        <p>维护可展示、可检索、可回答的景区知识内容，建议同步补齐来源与别名。</p>
      </div>

      <el-form ref="formRef" :model="form" :rules="rules" label-width="88px">
        <el-form-item label="标题" prop="title">
          <el-input v-model="form.title" placeholder="请输入知识标题" />
        </el-form-item>

        <el-form-item label="分类" prop="category">
          <el-select v-model="form.category" placeholder="请选择分类">
            <el-option label="景点信息" value="景点信息" />
            <el-option label="历史文化" value="历史文化" />
            <el-option label="建筑艺术" value="建筑艺术" />
            <el-option label="游览路线" value="游览路线" />
            <el-option label="实用贴士" value="实用贴士" />
            <el-option label="景区概况" value="景区概况" />
          </el-select>
        </el-form-item>

        <el-form-item v-if="form.category === '景点信息'" label="景点编号">
          <el-input v-model="attractionCode" maxlength="100" placeholder="填写稳定的景点编号（可选）" />
          <small>用于行程和情境导览；发布后应保持稳定，并确保与其他景点不同。</small>
        </el-form-item>

        <el-form-item label="内容" prop="content">
          <el-input
            v-model="form.content"
            type="textarea"
            :rows="6"
            placeholder="请输入知识内容"
          />
        </el-form-item>

        <el-form-item label="来源">
          <el-input v-model="form.source" placeholder="默认：管理员手动录入" />
        </el-form-item>

        <el-form-item label="别名">
          <el-input
            v-model="aliasInput"
            placeholder="输入别名后回车添加"
            @keyup.enter="addAlias"
          />
          <div class="dialog-aliases">
            <el-tag
              v-for="(alias, idx) in form.aliases"
              :key="`${alias}-${idx}`"
              closable
              effect="plain"
              @close="form.aliases.splice(idx, 1)"
            >
              {{ alias }}
            </el-tag>
          </div>
        </el-form-item>
      </el-form>

      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submitForm">提交</el-button>
      </template>
    </el-dialog>
  </section>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import {
  Collection,
  EditPen,
  Files,
  Operation,
  Plus,
  RefreshRight,
  Tickets,
  UploadFilled,
} from "@element-plus/icons-vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { downloadKnowledgeSource, previewKnowledgeUnderstanding } from "../../api/knowledge";
import ImportBatchPanel from "../../components/knowledge/ImportBatchPanel.vue";
import PublicationStatus from "../../components/knowledge/PublicationStatus.vue";
import { changedAttractionMetadata } from "../../utils/knowledgeMetadata.js";

import {
  createKnowledge,
  discardKnowledgeDraft,
  deleteKnowledge,
  fetchKnowledgeList,
  updateKnowledge,
} from "../../api/knowledge";
import { rebuildVectorIndex, syncOfficialData, refreshFaq } from "../../api/admin";
import { createKnowledgePublication, fetchKnowledgePublication, findKnowledgePublication, retryKnowledgePublication } from "../../api/knowledgePublications";
import { createIdempotencyKey } from "../../utils/idempotencyKey.js";
import { createPublicationWorkflow } from "../../utils/publicationRecovery.js";

const entries = ref([]);
const route = useRoute();
const router = useRouter();
const handoffNotice = ref("");
const blindSpotId = computed(() => route.query.from === "blind-spots" && /^[1-9]\d*$/.test(String(route.query.spotId))
  ? String(route.query.spotId) : undefined);
const handoffQuery = computed(() => {
  const source = route.query.from;
  if (!["blind-spots", "dashboard", "analytics", "experience-report"].includes(source)) return "";
  return typeof route.query.q === "string" ? route.query.q.trim().slice(0, 500) : "";
});
const returnLocation = computed(() => {
  const routes = { dashboard: "/admin/dashboard", analytics: "/admin/analytics", "experience-report": "/admin/experience-report" };
  const direct = Object.hasOwn(routes, route.query.from) ? routes[route.query.from] : "";
  const path = String(route.query.returnTo || "");
  if (direct || Object.values(routes).includes(path)) return direct || path;
  return route.query.from === "blind-spots" ? "/admin/blind-spots" : "";
});
const loading = ref(false);
const error = ref("");
const syncing = ref(false);
const refreshingFaq = ref(false);
const rebuilding = ref(false);
const lastUpdatedAt = ref("");
const selectedRows = ref([]);
const publicationJob = ref(null);
const publishing = ref(false);
const retryingPublication = ref(false);

let publicationStorage = null;
try {
  if (typeof window !== "undefined") publicationStorage = window.sessionStorage;
} catch {
  // Private browsing/storage restrictions must fail closed before a POST.
}

const publicationWorkflow = createPublicationWorkflow({
  storage: publicationStorage,
  createKey: createIdempotencyKey,
  submit: createKnowledgePublication,
  fetch: fetchKnowledgePublication,
  findByRequest: findKnowledgePublication,
  retry: retryKnowledgePublication,
  onJob: (job) => { publicationJob.value = job; },
  onSuccess: async () => {
    ElMessage.success("所选草稿已发布");
    selectedRows.value = [];
    await loadEntries();
  },
});

const searchQuery = ref("");
const selectedCategory = ref("");
const currentPage = ref(1);
const pageSize = 15;

const dialogVisible = ref(false);
const previewVisible = ref(false), previewBusy = ref(null), previewResult = ref(null), previewRow = ref(null);
const isEdit = ref(false);
const submitting = ref(false);
const formRef = ref(null);
const attractionCode = ref("");
const originalMetadata = ref(null);
const originalAttractionCode = ref("");
const aliasInput = ref("");
const currentId = ref(null);

const form = ref({
  title: "",
  category: "",
  content: "",
  source: "管理员手动录入",
  aliases: [],
  expected_version: null,
});

const rules = {
  title: [{ required: true, message: "请输入标题", trigger: "blur" }],
  category: [{ required: true, message: "请选择分类", trigger: "change" }],
  content: [{ required: true, message: "请输入内容", trigger: "blur" }],
};

const numberFormatter = new Intl.NumberFormat("zh-CN");

const categoryOptions = computed(() =>
  [...new Set(entries.value.map((entry) => entry.category).filter(Boolean))].sort((a, b) =>
    a.localeCompare(b, "zh-CN"),
  ),
);

const categoryCount = computed(() => categoryOptions.value.length);

const filteredEntries = computed(() => {
  const keyword = searchQuery.value.trim().toLowerCase();

  return entries.value.filter((entry) => {
    const categoryMatch = !selectedCategory.value || entry.category === selectedCategory.value;
    if (!categoryMatch) {
      return false;
    }

    if (!keyword) {
      return true;
    }

    const haystacks = [
      entry.title,
      entry.category,
      entry.source,
      ...(Array.isArray(entry.aliases) ? entry.aliases : []),
    ];

    return haystacks.some((item) => String(item || "").toLowerCase().includes(keyword));
  });
});

const totalPages = computed(() => Math.max(1, Math.ceil(filteredEntries.value.length / pageSize)));

const pagedEntries = computed(() => {
  const start = (currentPage.value - 1) * pageSize;
  return filteredEntries.value.slice(start, start + pageSize);
});

const visibleStart = computed(() =>
  filteredEntries.value.length ? (currentPage.value - 1) * pageSize + 1 : 0,
);
const visibleEnd = computed(() =>
  filteredEntries.value.length
    ? Math.min(currentPage.value * pageSize, filteredEntries.value.length)
    : 0,
);

const aliasConfiguredCount = computed(() =>
  entries.value.filter((entry) => Array.isArray(entry.aliases) && entry.aliases.length > 0).length,
);

const manualEntryCount = computed(() =>
  entries.value.filter((entry) => isManualSource(entry.source)).length,
);

const activeFilterCount = computed(
  () => Number(Boolean(searchQuery.value.trim())) + Number(Boolean(selectedCategory.value)),
);

const filterSummary = computed(() => {
  if (!activeFilterCount.value) {
    return "未启用筛选";
  }

  const fragments = [];
  if (selectedCategory.value) {
    fragments.push(selectedCategory.value);
  }
  if (searchQuery.value.trim()) {
    fragments.push(`关键词：${searchQuery.value.trim()}`);
  }
  return fragments.join(" / ");
});

const statusSummary = computed(() => {
  if (loading.value) {
    return "加载中";
  }
  if (error.value) return "知识数据不可用";
  if (syncing.value) {
    return "资料同步中";
  }
  if (rebuilding.value) {
    return "索引重建中";
  }
  if (entries.value.length) {
    return "知识池可用";
  }
  return "等待录入";
});

const statusDescription = computed(() => {
  if (loading.value) {
    return "正在读取当前知识资产快照，请稍候。";
  }
  if (error.value) return lastUpdatedAt.value ? "显示上次加载的快照，可能已过期；请重新加载。" : "无法读取知识列表，请重新加载。";
  if (syncing.value) {
    return "资料正在导入知识池，完成后会自动刷新当前快照。";
  }
  if (rebuilding.value) {
    return "检索索引正在更新，完成后可提升问答与引用定位效果。";
  }
  if (entries.value.length) {
    return "当前页面可直接进行筛选、补录、同步与索引维护。";
  }
  return "当前尚无知识条目，建议先导入资料或手动新增。";
});

const statusToneClass = computed(() => {
  if (loading.value || syncing.value || rebuilding.value) {
    return "tone-busy";
  }
  if (entries.value.length) {
    return "tone-ready";
  }
  return "tone-waiting";
});

const summaryCards = computed(() => [
  {
    key: "knowledge-total",
    kicker: "",
    value: entries.value.length,
    label: "知识资产总量",
    note: "支撑景区讲解、问答与资料追溯的底层内容。",
    icon: Collection,
    accent: "#0f766e",
    soft: "#dcf7f1",
  },
  {
    key: "category-coverage",
    kicker: "",
    value: categoryCount.value,
    label: "分类覆盖",
    note: "反映当前景区知识维度是否完整、清晰。",
    icon: Files,
    accent: "#b8894f",
    soft: "#f8ecd8",
  },
  {
    key: "aliases",
    kicker: "",
    value: aliasConfiguredCount.value,
    label: "已配置别名",
    note: "便于识别游客口语化问法与景点俗称。",
    icon: Tickets,
    accent: "#2563eb",
    soft: "#e1ebff",
  },
  {
    key: "manual-entry",
    kicker: "",
    value: manualEntryCount.value,
    label: "人工补录条目",
    note: "体现后台持续维护与运营补充能力。",
    icon: EditPen,
    accent: "#c2410c",
    soft: "#ffeadc",
  },
]);

watch([searchQuery, selectedCategory], () => {
  currentPage.value = 1;
});

watch(filteredEntries, () => {
  if (currentPage.value > totalPages.value) {
    currentPage.value = totalPages.value;
  }
});

function formatNumber(value) {
  return numberFormatter.format(Number(value) || 0);
}

function returnToSource() {
  const { range, path, rating, logId, spotId, q } = route.query;
  const query = returnLocation.value === "/admin/blind-spots" ? { spotId, q } : { range, path, rating, logId };
  router.push({ path: returnLocation.value, query });
}

function formatUpdatedAt() {
  return new Intl.DateTimeFormat("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date());
}

function isManualSource(source) {
  return !source || /管理员|手动|录入/.test(String(source));
}

function isOcrDerived(row) {
  try { return JSON.parse(row.metadata_json || "{}").extraction_method === "ocr_mixed"; }
  catch { return false; }
}

function sourceLabel(source) {
  return source || "管理员手动录入";
}

function sourceNote(source) {
  return isManualSource(source) ? "运营补录" : "资料来源";
}

function summarizeContent(content) {
  const text = String(content || "").replace(/\s+/g, " ").trim();
  if (!text) {
    return "暂无内容摘要";
  }
  return text.length > 46 ? `${text.slice(0, 46)}...` : text;
}

async function loadEntries() {
  loading.value = true;
  error.value = "";
  currentPage.value = 1;

  try {
    const data = await fetchKnowledgeList();
    entries.value = Array.isArray(data) ? data : [];
    lastUpdatedAt.value = formatUpdatedAt();
  } catch (e) {
    error.value = `加载失败: ${e?.response?.data?.detail || e.message}`;
  } finally {
    loading.value = false;
  }
}

async function downloadSource(row) {
  try {
    const blob = await downloadKnowledgeSource(row.id, row.draft_revision_id || row.published_revision_id);
    const extension = ({ "application/pdf": "pdf", "application/json": "json", "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "xlsx" })[blob.type] || "bin";
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `知识来源-${row.id}.${extension}`;
    anchor.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch { ElMessage.error("无法下载来源文件，请刷新后重试。"); }
}

async function previewUnderstanding(row) {
  if (previewBusy.value !== null) return;
  try {
    await ElMessageBox.confirm("将使用配置的模型服务处理该来源原文；若配置外部服务，原文会发送给该服务。继续生成待审核预览？", "确认生成候选", { type: "warning" });
    previewBusy.value = row.id;
    previewResult.value = await previewKnowledgeUnderstanding(row.id, { expected_version: row.lock_version, draft_revision_id: row.draft_revision_id });
    previewRow.value = { ...row, aliases: [...(row.aliases || [])] };
    previewVisible.value = true;
  } catch (error) {
    if (error !== "cancel" && error !== "close") ElMessage.error(error?.response?.data?.message || "理解预览不可用，请检查功能开关或稍后重试。");
  } finally { previewBusy.value = null; }
}
function editPreview() {
  if (!previewRow.value || !previewResult.value) return;
  openDialog(previewRow.value);
  form.value.content = previewResult.value.candidate.content;
  previewVisible.value = false;
}

function openDialog(row = null) {
  isEdit.value = !!row;
  originalMetadata.value = row?.metadata_json || null;
  try {
    const value = JSON.parse(originalMetadata.value || "{}").attraction_id;
    attractionCode.value = typeof value === "string" ? value : "";
  }
  catch { attractionCode.value = ""; }
  originalAttractionCode.value = attractionCode.value;

  if (row) {
    currentId.value = row.id;
    form.value = {
      title: row.title,
      category: row.category,
      content: row.content,
      source: row.source || "管理员手动录入",
      aliases: [...(row.aliases || [])],
      expected_version: row.lock_version,
    };
  } else {
    currentId.value = null;
    form.value = {
      title: handoffQuery.value.slice(0, 200),
      category: "",
      content: "",
      source: "管理员手动录入",
      aliases: handoffQuery.value ? [handoffQuery.value] : [],
      expected_version: null,
    };
  }

  aliasInput.value = "";
  dialogVisible.value = true;
}

function addAlias() {
  const value = aliasInput.value.trim();
  if (value && !form.value.aliases.includes(value)) {
    form.value.aliases.push(value);
    aliasInput.value = "";
  }
}

async function submitForm() {
  if (!formRef.value) {
    return;
  }

  await formRef.value.validate(async (valid) => {
    if (!valid) {
      return;
    }

    submitting.value = true;
    try {
      const payload = { ...form.value };
      if (form.value.category === "景点信息") {
        const metadata = changedAttractionMetadata(originalMetadata.value, originalAttractionCode.value, attractionCode.value);
        if (metadata !== undefined) payload.metadata_json = metadata;
      }
      if (!isEdit.value) delete payload.expected_version;
      if (isEdit.value) {
        await updateKnowledge(currentId.value, payload);
        ElMessage.success("已保存为草稿，发布前游客仍使用当前已发布版本");
      } else {
        await createKnowledge(payload, blindSpotId.value);
        ElMessage.success("已创建草稿，可单独发布");
      }

      dialogVisible.value = false;
      await loadEntries();
    } catch (e) {
      ElMessage.error(`提交失败: ${e?.response?.data?.message || e?.response?.data?.detail || e.message}`);
    } finally {
      submitting.value = false;
    }
  });
}

async function handleDelete(row) {
  try {
    await ElMessageBox.confirm(`立即下架“${row.title}”？游客将无法再检索此条目。`, "确认下架", { type: "warning" });
    await deleteKnowledge(row.id);
    ElMessage.success("已立即下架");
    await loadEntries();
  } catch (e) {
    if (e !== "cancel") {
      ElMessage.error(`删除失败: ${e?.response?.data?.detail || e.message}`);
    }
  }
}

async function discardDraft(row) {
  try {
    await ElMessageBox.confirm(`丢弃“${row.title}”当前草稿？`, "丢弃草稿", { type: "warning" });
    await discardKnowledgeDraft(row.id);
    ElMessage.success("草稿已丢弃");
    await loadEntries();
  } catch (error) {
    if (error !== "cancel") ElMessage.error(`丢弃失败：${error?.response?.data?.detail || error.message}`);
  }
}

async function publishSelected() {
  await publishRows(selectedRows.value);
}

async function publishRows(rows) {
  const items = rows
    .filter((row) => row.draft_revision_id && !row.withdrawn_at)
    .map((row) => ({ entry_id: row.id, revision_id: row.draft_revision_id, expected_version: row.lock_version }));
  if (!items.length) return;
  publishing.value = true;
  try {
    await ElMessageBox.confirm(`确认已人工核对 ${items.length} 条草稿的内容和来源？发布成功后，游客可检索对应版本。`, "审核后发布", { type: "warning" });
    await publicationWorkflow.publish(items);
  } catch (error) {
    if (error === "cancel" || error === "close") return;
    if (publicationJob.value?.state === "unknown") {
      ElMessage.warning("发布结果尚未确认。请使用“恢复查询原任务”，不要重新创建发布任务。");
    } else {
      ElMessage.error(`创建发布任务失败：${error?.response?.data?.detail || error.message}`);
    }
  } finally {
    publishing.value = false;
  }
}

async function recoverPublication() {
  retryingPublication.value = true;
  try {
    await publicationWorkflow.recover();
  } catch (error) {
    ElMessage.warning(`恢复查询失败：${error?.response?.data?.detail || error.message}`);
  } finally {
    retryingPublication.value = false;
  }
}

async function retryPublication() {
  retryingPublication.value = true;
  try {
    await publicationWorkflow.retry();
  } catch (error) {
    if (publicationJob.value?.state === "unknown") {
      ElMessage.warning("重试结果尚未确认，请恢复查询原任务后再决定下一步。");
    } else {
      ElMessage.error(`重试失败：${error?.response?.data?.detail || error.message}`);
    }
  } finally {
    retryingPublication.value = false;
  }
}

async function handleSync() {
  syncing.value = true;
  try {
    const res = await syncOfficialData();
    ElMessage.success(`资料已写入工作区，新增和变更内容需检查后发布；耗时约 ${(res.report.duration_ms / 1000).toFixed(1)}s`);
    await loadEntries();
  } catch (e) {
    const detail = e?.response?.data?.detail;
    if (detail?.code === "faq_saved_reload_failed") {
      ElMessage.warning(detail.message);
      await loadEntries();
    } else {
      ElMessage.error(`同步失败: ${detail || e.message}`);
    }
  } finally {
    syncing.value = false;
  }
}

async function handleRefreshFaq() {
  refreshingFaq.value = true;
  try {
    const result = await refreshFaq();
    ElMessage.warning(result.semantic_failure
      ? "当前进程 FAQ 已重载，语义索引仍有故障；请检查服务健康状态及其他进程。"
      : "当前进程 FAQ 已重载；请另行检查语义索引和其他进程的健康状态。");
  } catch (error) {
    ElMessage.error(`FAQ 刷新失败：${error?.response?.data?.detail || error.message}`);
  } finally {
    refreshingFaq.value = false;
  }
}

async function handleRebuildIndex() {
  try {
    await ElMessageBox.confirm("重建向量索引是重量级操作，约需 10-30 秒，确定继续？", "提示", {
      type: "warning",
    });
    rebuilding.value = true;
    const res = await rebuildVectorIndex();
    lastUpdatedAt.value = formatUpdatedAt();
    ElMessage.success(
      `索引重建完成，耗时约 ${(res.report.duration_ms / 1000).toFixed(1)}s，共 ${res.report.indexed_chunks} 条`,
    );
  } catch (e) {
    if (e !== "cancel") {
      ElMessage.error(`重建失败: ${e?.response?.data?.detail || e.message}`);
    }
  } finally {
    rebuilding.value = false;
  }
}

onMounted(async () => {
  await loadEntries();
  try {
    await publicationWorkflow.restore();
  } catch (error) {
    ElMessage.warning(`发现未确认的发布任务：${error.message}`);
  }
});

onUnmounted(() => publicationWorkflow.stop());

watch(handoffQuery, (query) => {
  handoffNotice.value = query ? `补录问题：${query}。编辑事实和来源，保存草稿，人工审核后发布。发布不等于复验，请在游客端复问并核对出处。` : "";
  if (query) {
    searchQuery.value = query;
    openDialog();
  }
}, { immediate: true });
</script>

<style scoped>
.knowledge-layout {
  display: grid;
  gap: 16px;
}

.knowledge-hero {
  position: relative;
  display: flex;
  justify-content: space-between;
  gap: 24px;
  overflow: hidden;
  padding: 24px;
  background: linear-gradient(145deg, #132a22 0%, #1c3d31 58%, #254f40 100%);
  border: 1px solid #2b5546;
  border-top: 2px solid #cfa562;
  border-radius: 4px;
  color: #f8f4ea;
}

.knowledge-hero > * {
  position: relative;
  z-index: 1;
}

.hero-copy h2 {
  margin: 8px 0;
  font-family: "Folio XiaoWei", "Songti SC", "STSong", serif;
  font-size: clamp(22px, 3vw, 28px);
  font-weight: 400;
  line-height: 1.2;
  letter-spacing: 0.06em;
}

.hero-copy p {
  max-width: 720px;
  margin: 0;
  color: rgba(248, 244, 234, 0.76);
  line-height: 1.65;
}

.hero-pills {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 16px;
}

.hero-pill {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 8px 12px;
  border: 1px solid rgba(255, 255, 255, 0.18);
  border-radius: 4px;
  background: rgba(255, 255, 255, 0.08);
  font-size: 13px;
  white-space: nowrap;
}

.hero-pill.muted {
  color: rgba(248, 244, 234, 0.8);
}

.hero-side {
  display: grid;
  align-content: end;
  gap: 12px;
  min-width: 320px;
}

.hero-status {
  padding: 16px;
  border: 1px solid rgba(255, 255, 255, 0.16);
  border-radius: 4px;
  background: rgba(255, 255, 255, 0.08);
  backdrop-filter: blur(8px);
}

.hero-status-label {
  display: inline-block;
  margin-bottom: 8px;
  color: rgba(248, 244, 234, 0.72);
  font-size: 12px;
}

.hero-status strong {
  display: block;
  margin-bottom: 8px;
  font-size: 22px;
  line-height: 1.2;
}

.hero-status p {
  margin: 0;
  color: rgba(248, 244, 234, 0.72);
  font-size: 13px;
  line-height: 1.6;
}

.hero-actions {
  display: flex;
  justify-content: flex-end;
  gap: 12px;
}

.stat-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 16px;
}

.stat-card {
  position: relative;
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 16px;
  border: 1px solid #ddd5c3;
  border-radius: 4px;
  background: #fcfaf4;
  box-shadow: none;
  overflow: hidden;
}

.stat-card-top {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}

.stat-icon {
  display: grid;
  width: 36px;
  height: 36px;
  place-items: center;
  border-radius: 4px;
  background: var(--accent-soft);
  color: var(--accent);
  font-size: 17px;
  flex-shrink: 0;
}

.stat-body {
  flex: 1;
  min-width: 0;
  display: grid;
  gap: 4px;
}

.stat-value {
  color: #163329;
  font-size: 18px;
  font-weight: 700;
  line-height: 1.1;
  font-variant-numeric: tabular-nums;
}

.stat-label {
  color: #5d6c64;
  font-size: 12px;
}

.stat-note {
  margin: 0;
  color: #5d6c64;
  font-size: 12px;
  line-height: 1.5;
}

.knowledge-main {
  display: grid;
  grid-template-columns: minmax(0, 1.35fr) minmax(320px, 0.65fr);
  gap: 16px;
  align-items: start;
}

.knowledge-table-card,
.side-card {
  padding: 24px;
  border: 1px solid #ddd5c3;
  border-radius: 4px;
  background: #fcfaf4;
}

.card-heading,
.side-heading {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
}

.card-heading h3,
.side-heading h3 {
  margin: 4px 0 8px;
  color: #163329;
  font-family: "Folio XiaoWei", "Songti SC", "STSong", serif;
  font-size: 18px;
  font-weight: 400;
}

.card-heading p,
.side-heading p {
  margin: 0;
  color: #5d6c64;
  font-size: 12px;
  line-height: 1.55;
}

.heading-meta {
  display: flex;
  align-items: center;
  gap: 8px;
  color: #5d6c64;
  font-size: 12px;
  white-space: nowrap;
}

.filter-toolbar {
  display: flex;
  gap: 12px;
  margin: 16px 0;
  padding: 16px;
  border: 1px solid #ddd5c3;
  border-radius: 4px;
  background: #f4f0e6;
}

.workspace-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin: 0 0 16px;
  padding: 12px 16px;
  border: 1px solid #ddd5c3;
  border-radius: 4px;
  background: #f4f0e6;
  color: #4f6158;
  font-size: 13px;
}

.search-input {
  flex: 1;
}

.category-select {
  width: 220px;
  flex: none;
}

.table-shell {
  overflow: hidden;
  border: 1px solid #ddd5c3;
  border-radius: 4px;
  background: #ffffff;
}

.source-text {
  color: #17231e;
  font-size: 13px;
}

.title-cell strong {
  display: block;
  color: #163329;
}

.title-cell p {
  display: block;
  margin: 4px 0 0;
  color: #5d6c64;
  font-size: 12px;
  line-height: 1.55;
}

.category-tag {
  border-color: rgba(181, 141, 77, 0.28);
  color: #8c6529;
  background: rgba(246, 236, 214, 0.72);
}

.alias-list {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  align-items: center;
}

.alias-more,
.muted-text {
  color: #5d6c64;
  font-size: 12px;
}

.table-actions {
  display: flex;
  gap: 8px;
}

.pagination-wrap {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  margin-top: 16px;
}

.pagination-note {
  color: #5d6c64;
  font-size: 12px;
}

.action-list {
  display: grid;
  gap: 16px;
  margin-top: 16px;
}

.action-item {
  display: grid;
  gap: 12px;
  padding: 16px;
  border: 1px solid #ddd5c3;
  border-radius: 4px;
  background: #fcfaf4;
}

.action-copy strong {
  display: block;
  color: #163329;
  font-size: 14px;
}

.action-copy p {
  margin: 8px 0 0;
  color: #5d6c64;
  font-size: 12px;
  line-height: 1.6;
}

.action-item.compact {
  background: #f4f0e6;
}

.status-list {
  display: grid;
  gap: 12px;
  margin-top: 16px;
}

.status-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 12px 16px;
  border-radius: 4px;
  background: #f4f0e6;
  color: #4f6158;
  font-size: 13px;
}

.status-row strong {
  text-align: right;
  color: #163329;
}

.tone-ready {
  color: #1e6b43;
}

.tone-busy {
  color: #b46a2c;
}

.tone-waiting {
  color: #5d6c64;
}

.guidance-card ul {
  margin: 16px 0 0;
  padding-left: 16px;
  color: #5d6c64;
}

.guidance-card li {
  margin-bottom: 8px;
  line-height: 1.6;
}

.guidance-card li:last-child {
  margin-bottom: 0;
}

.dialog-intro {
  margin-bottom: 16px;
  padding: 16px;
  border: 1px solid #ddd5c3;
  border-radius: 4px;
  background: #f4f0e6;
}

.dialog-intro p {
  margin: 8px 0 0;
  color: #5d6c64;
  font-size: 12px;
  line-height: 1.6;
}

.dialog-aliases {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 12px;
}

:deep(.knowledge-table .el-table__header th) {
  background: #f4f0e6;
  color: #163329;
  font-weight: 700;
}

:deep(.knowledge-table .el-table__row td) {
  background: transparent;
}

:deep(.knowledge-table .el-table__row:hover td) {
  background: #faf6ec !important;
}

:deep(.knowledge-table .el-table--striped .el-table__body tr.el-table__row--striped td) {
  background: #f6f2e8;
}

:deep(.knowledge-dialog .el-dialog__header) {
  padding-bottom: 12px;
  border-bottom: 1px solid #ddd5c3;
}

:deep(.knowledge-dialog .el-dialog__title) {
  color: #163329;
  font-family: "Folio XiaoWei", "Songti SC", "STSong", serif;
  font-size: 20px;
}

:deep(.knowledge-hero .el-button) {
  --el-button-bg-color: rgba(248, 244, 234, 0.08);
  --el-button-border-color: rgba(248, 244, 234, 0.2);
  --el-button-text-color: #f8f4ea;
  --el-button-hover-bg-color: rgba(248, 244, 234, 0.16);
  --el-button-hover-border-color: rgba(248, 244, 234, 0.3);
  --el-button-hover-text-color: #f8f4ea;
}

:deep(.knowledge-table-card .el-pagination.is-background .el-pager li:not(.is-disabled).is-active) {
  --el-pagination-bg-color: #163329;
  --el-pagination-text-color: #f8f4ea;
}

:deep(.table-actions .el-button--primary) {
  --el-button-bg-color: #163329;
  --el-button-border-color: #163329;
  --el-button-text-color: #f8f4ea;
  --el-button-hover-bg-color: #214739;
  --el-button-hover-border-color: #214739;
  --el-button-hover-text-color: #f8f4ea;
}

:deep(.table-actions .el-button--danger) {
  --el-button-text-color: #b43c32;
}

:deep(.knowledge-hero .el-button--primary) {
  --el-button-bg-color: #b58d4d;
  --el-button-border-color: #b58d4d;
  --el-button-text-color: #132a22;
  --el-button-hover-bg-color: #c89f5d;
  --el-button-hover-border-color: #c89f5d;
  --el-button-hover-text-color: #132a22;
}

:deep(.side-card .el-tag--success) {
  --el-tag-bg-color: rgba(22, 51, 41, 0.08);
  --el-tag-border-color: rgba(22, 51, 41, 0.18);
  --el-tag-text-color: #163329;
}

:deep(.action-item .el-button) {
  --el-button-bg-color: #fcfaf4;
  --el-button-border-color: #d4cab6;
  --el-button-text-color: #163329;
  --el-button-hover-bg-color: #f4f0e6;
  --el-button-hover-border-color: #b58d4d;
  --el-button-hover-text-color: #163329;
  --el-button-active-bg-color: #ece6d8;
  --el-button-active-border-color: #b58d4d;
  --el-button-active-text-color: #163329;
  box-shadow: none;
  outline: none;
}

:deep(.action-item .el-button .el-icon) {
  color: var(--el-button-text-color);
}

:deep(.action-item .el-button.is-loading .el-icon) {
  color: #5d6c64;
}

:deep(.action-item .el-button:focus-visible) {
  outline: 2px solid #163329;
  outline-offset: 2px;
}

:deep(.action-item .el-button--primary) {
  --el-button-bg-color: #163329;
  --el-button-border-color: #163329;
  --el-button-text-color: #f8f4ea;
  --el-button-hover-bg-color: #214739;
  --el-button-hover-border-color: #214739;
  --el-button-hover-text-color: #f8f4ea;
  --el-button-active-bg-color: #10241d;
  --el-button-active-border-color: #10241d;
  --el-button-active-text-color: #f8f4ea;
  box-shadow: none;
  outline: none;
}

:deep(.action-item .el-button--primary.is-plain) {
  --el-button-bg-color: rgba(22, 51, 41, 0.06);
  --el-button-border-color: #163329;
  --el-button-text-color: #163329;
  --el-button-hover-bg-color: #163329;
  --el-button-hover-border-color: #163329;
  --el-button-hover-text-color: #f8f4ea;
  --el-button-active-bg-color: #10241d;
  --el-button-active-border-color: #10241d;
  --el-button-active-text-color: #f8f4ea;
  box-shadow: none;
  outline: none;
}

@media (max-width: 1320px) {
  .stat-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .knowledge-main {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 900px) {
  .knowledge-hero,
  .card-heading,
  .side-heading,
  .pagination-wrap {
    flex-direction: column;
    align-items: flex-start;
  }

  .hero-side {
    min-width: 0;
    width: 100%;
  }

  .hero-actions {
    justify-content: flex-start;
    flex-wrap: wrap;
  }

  .filter-toolbar {
    flex-direction: column;
  }

  .category-select {
    width: 100%;
  }

  .stat-grid {
    grid-template-columns: 1fr;
  }

  .table-shell {
    overflow-x: auto;
  }

  .knowledge-table {
    min-width: 1100px;
  }
}
</style>
