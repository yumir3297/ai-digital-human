<template>
  <div class="admin-layout" :class="{ 'login-layout': isLogin }">
    <aside v-if="!isLogin" class="admin-sidebar">
      <div class="sidebar-brand">
        <div class="sidebar-title">灵山胜境</div>
        <div class="sidebar-subtitle">景区运营工作台</div>
      </div>
      <nav class="sidebar-nav" aria-label="管理端导航">
        <div v-for="group in adminLinkGroups" :key="group.label" class="sidebar-nav-group">
          <div class="sidebar-section-label">{{ group.label }}</div>
          <RouterLink v-for="item in group.items" :key="item.path" :to="item.path"
            class="sidebar-nav-link" :class="{ active: route.path === item.path }"
            :aria-current="route.path === item.path ? 'page' : undefined">
            <span class="sidebar-nav-icon"><el-icon><component :is="item.icon" /></el-icon></span>
            <span>{{ item.label }}</span>
          </RouterLink>
        </div>
      </nav>
      <footer class="sidebar-footer">
        <a v-if="touristAppUrl" class="sidebar-back-link" :href="touristAppUrl" target="_blank" rel="noopener noreferrer">
          <el-icon><ArrowLeft /></el-icon><span>打开游客端</span>
        </a>
        <button type="button" class="sidebar-back-link sidebar-logout" @click="logout">退出登录</button>
      </footer>
    </aside>
    <main ref="main" class="admin-main" id="admin-main">
      <div v-if="!isLogin" class="operations-context" :data-status="environmentStatus">
        <strong>{{ environmentLabel }}</strong>
        <span v-if="environmentStatus === 'demo'">历史合成样本与本机实测分开标记；资料以景区正式公告为准。</span>
        <span v-else-if="environmentStatus === 'real'">当前运营数据库 · 业务日期按北京时间</span>
        <button v-else-if="environmentStatus === 'unavailable'" type="button" @click="loadEnvironment">重新检查</button>
      </div>
      <RouterView />
    </main>
  </div>
</template>

<script setup>
import { computed, ref, watch } from "vue";
import { RouterLink, RouterView, useRoute, useRouter } from "vue-router";
import { DataLine, Document, Warning, Monitor, UserFilled, PictureFilled, ArrowLeft, TrendCharts, Search } from "@element-plus/icons-vue";
import { touristAppUrl } from "../../src/utils/appLinks.js";
import { fetchOperationsHealth } from "../../src/api/adminInsights.js";
import { useAuthStore } from "../../src/stores/auth.js";

const route = useRoute();
const router = useRouter();
const auth = useAuthStore();
const main = ref(null);
const isLogin = computed(() => route.path === "/admin/login");
const environmentStatus = ref("loading");
const environmentLabel = computed(() => ({
  loading: "正在检查运营数据来源…",
  demo: "独立演示环境",
  real: "运营环境",
  unavailable: "运营数据来源暂不可用",
})[environmentStatus.value]);
let environmentRequest = 0;

function logout() {
  auth.logout();
  return router.replace("/admin/login");
}

async function loadEnvironment() {
  const request = ++environmentRequest;
  environmentStatus.value = "loading";
  if (isLogin.value) return;
  try {
    const result = await fetchOperationsHealth();
    if (request !== environmentRequest) return;
    if (result.status === "ok" && typeof result.demo_mode === "boolean") {
      environmentStatus.value = result.demo_mode ? "demo" : "real";
    } else {
      environmentStatus.value = "unavailable";
    }
  } catch {
    if (request === environmentRequest) environmentStatus.value = "unavailable";
  }
}

watch(isLogin, loadEnvironment, { immediate: true });
watch(() => route.path, () => { if (main.value) main.value.scrollTop = 0; });
const adminLinkGroups = [
  { label: "工作台", items: [{ path: "/admin/dashboard", label: "总览", icon: DataLine }] },
  { label: "内容运营", items: [
    { path: "/admin/knowledge", label: "知识管理", icon: Document },
    { path: "/admin/blind-spots", label: "知识盲区", icon: Warning },
  ] },
  { label: "游客体验", items: [
    { path: "/admin/avatar", label: "数字人配置", icon: UserFilled },
    { path: "/admin/assets", label: "页面与素材", icon: PictureFilled },
  ] },
  { label: "运营分析", items: [
    { path: "/admin/analytics", label: "问答分析", icon: Monitor },
    { path: "/admin/experience-report", label: "游客反馈", icon: TrendCharts },
    { path: "/admin/evolution", label: "检索研究预览", icon: Search },
  ] },
];
</script>

<style scoped>
.admin-layout { display: flex; min-height: 100dvh; }
.admin-sidebar { flex: 0 0 224px; display: flex; flex-direction: column; height: 100dvh; box-sizing: border-box; }
.sidebar-nav { display: flex; flex-direction: column; }
.sidebar-nav-link, .sidebar-back-link { align-items: center; text-decoration: none; }
.sidebar-nav-icon { display: inline-flex; align-items: center; justify-content: center; flex: none; }
.sidebar-back-link { display: flex; gap: 4px; padding: 8px 12px; }
.sidebar-logout { width: 100%; background: transparent; cursor: pointer; }
.admin-main { flex: 1; min-width: 0; overflow: auto; }
.login-layout .admin-main { padding: 0; }
.operations-context {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 4px 12px;
  max-width: 1440px;
  margin: 0 auto 16px;
  padding: 12px 16px;
  border: 1px solid var(--admin-line);
  border-radius: 4px;
  background: var(--admin-surface);
  color: var(--admin-muted);
  font-size: 12px;
}
.operations-context[data-status="demo"] { background: #f2f5ee; border-color: rgba(22, 51, 41, 0.22); }
.operations-context[data-status="unavailable"] { color: #852e23; border-color: rgba(166, 64, 50, 0.34); background: #fbf3f1; }
.operations-context button { color: inherit; background: transparent; border: 0; text-decoration: underline; cursor: pointer; }
@media (max-width: 900px) {
  .admin-layout { flex-direction: column; }
  .admin-sidebar { flex: 0 0 auto; height: auto; }
  .sidebar-nav { flex-direction: row; overflow-x: auto; }
  .sidebar-nav-group { display: contents; }
  .sidebar-footer { flex: none; margin: 0; }
  .sidebar-footer a { display: none; }
  .admin-main { overflow-x: hidden; }
}
</style>
