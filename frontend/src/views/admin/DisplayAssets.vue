<template>
  <section class="display-assets-layout">
    <header class="assets-hero">
      <div>
        <h2>{{ licensedBuild ? "页面与素材" : "页面资源替换" }}</h2>
        <p>{{ licensedBuild ? "只读查看游客端已保存设置；分发版使用内置原创背景。" : "统一管理游客端视觉资源，支持风景背景与轮播配图的上传替换。" }}</p>
      </div>
      <div class="hero-actions">
        <span v-if="lastUpdatedAt" class="hero-updated">更新于 {{ lastUpdatedAt }}</span>
        <el-button :loading="pageLoading" @click="loadPageData" size="small" class="hero-refresh-btn">刷新配置</el-button>
      </div>
    </header>

    <div class="stat-row" v-loading="pageLoading && !initialized">
      <article class="stat-item">
        <div class="stat-icon stat-icon-blue">
          <el-icon :size="16"><PictureFilled /></el-icon>
        </div>
        <div class="stat-body">
          <div class="stat-title">游客端风景背景</div>
          <div class="stat-desc">
            {{ licensedBuild ? "分发版固定使用内置原创 SVG 背景" : backgroundAsset.asset_url ? "已接入自定义景区背景图" : "当前使用内置默认背景" }}
          </div>
        </div>
        <span :class="['stat-badge', { 'stat-badge-set': backgroundAsset.asset_url }]">
          {{ licensedBuild ? "固定" : backgroundAsset.asset_url ? "已设置" : "未设置" }}
        </span>
      </article>
      <article class="stat-item">
        <div class="stat-icon stat-icon-gold">
          <el-icon :size="16"><Collection /></el-icon>
        </div>
        <div class="stat-body">
          <div class="stat-title">本机背景草稿</div>
          <div class="stat-desc">
            {{ licensedBuild ? "分发版不提供本机背景草稿" : landingImages.length ? `当前浏览器保存 ${landingImages.length} 张图片` : "未保存本机图片草稿" }}
          </div>
        </div>
        <span :class="['stat-badge', { 'stat-badge-set': landingImages.length }]">
          {{ licensedBuild ? "不可用" : landingImages.length ? `${landingImages.length} 张` : "未设置" }}
        </span>
      </article>
    </div>

    <article class="panel-card">
      <div class="section-heading">
        <div>
          <h3>游客端欢迎语</h3>
          <p>首页及导览入口页的欢迎文案，用于建立第一印象。</p>
        </div>
        <el-button v-if="!welcomeTextEditing && !licensedBuild" size="small" @click="welcomeTextEditing = true">编辑</el-button>
      </div>
      <div v-if="!welcomeTextEditing" class="welcome-display">
        <p>{{ welcomeTextValue || DEFAULT_WELCOME }}</p>
      </div>
      <div v-else-if="!licensedBuild" class="welcome-edit-area">
        <textarea v-model="welcomeTextValue" rows="3" placeholder="请输入游客端欢迎语" class="welcome-textarea"></textarea>
        <div class="welcome-edit-actions">
          <el-button size="small" type="primary" :loading="welcomeTextSaving" @click="handleSaveWelcomeText">保存</el-button>
          <el-button size="small" :disabled="welcomeTextSaving" @click="handleCancelWelcomeText">取消</el-button>
        </div>
      </div>
    </article>

    <article class="panel-card customization-card">
      <div class="section-heading">
        <div>
          <h3>游客端品牌与主题</h3>
          <p>{{ licensedBuild ? "查看游客页品牌、数字人称呼、字体及主题设置。" : "集中配置游客页品牌、数字人称呼、字体、强调色和风景照片的边缘渐隐效果。" }}</p>
        </div>
        <el-tag size="small" :type="licensedBuild ? 'info' : 'success'" effect="plain">{{ licensedBuild ? "只读：沿用已配置内容" : "游客页即时生效" }}</el-tag>
      </div>
      <div v-if="licensedBuild" class="card-body asset-readonly" v-loading="!initialized">
        <dl class="asset-facts">
          <div><dt>品牌名称</dt><dd>{{ touristSettings.brand_name }}</dd></div>
          <div><dt>首页导览文案</dt><dd>{{ touristSettings.landing_tagline }}</dd></div>
          <div><dt>数字人姓名（留空使用小灵）</dt><dd>{{ touristSettings.guide_name || '小灵（默认）' }}</dd></div>
          <div><dt>游客端字体</dt><dd>{{ touristSettings.font_style === 'serif' ? '文化衬线字体' : '清晰无衬线字体' }}</dd></div>
          <div v-if="touristSettings.guide_subtitle"><dt>数字人副标题</dt><dd>{{ touristSettings.guide_subtitle }}</dd></div>
          <div v-if="touristSettings.footer_text"><dt>页脚说明</dt><dd>{{ touristSettings.footer_text }}</dd></div>
          <div><dt>主题强调色</dt><dd>{{ touristSettings.primary_color }}</dd></div>
          <div><dt>背景渐隐</dt><dd>{{ touristSettings.background_tint }} · 宽 {{ touristSettings.edge_fade_width }}% · 深 {{ Math.round(touristSettings.background_tint_opacity * 100) }}% · 模糊 {{ touristSettings.edge_blur }}px</dd></div>
        </dl>
        <div class="asset-facts">
          <section>
            <h4>游客端功能模块</h4>
            <ul><li v-for="module in touristSettings.modules" :key="module.id">{{ module.title }} · {{ module.enabled ? '已启用' : '未启用' }}</li></ul>
          </section>
          <section>
            <h4>服务热线</h4>
            <ul><li v-for="hotline in touristSettings.hotlines" :key="hotline.id">{{ hotline.label }} · {{ hotline.number || '未录入号码' }} · {{ hotline.enabled ? '已启用' : '未启用' }}</li></ul>
          </section>
          <section>
            <h4>常用提问</h4>
            <ul v-if="touristSettings.quick_questions.length"><li v-for="(question, index) in touristSettings.quick_questions" :key="index">{{ question }}</li></ul>
            <p v-else>暂无已保存的常用提问。</p>
          </section>
        </div>
      </div>
      <div v-else class="card-body" v-loading="!initialized">
        <div class="settings-grid">
          <label class="settings-field"><span>品牌名称</span><el-input v-model="touristSettings.brand_name" maxlength="40" show-word-limit :disabled="licensedBuild" /></label>
          <label class="settings-field"><span>首页导览文案</span><el-input v-model="touristSettings.landing_tagline" maxlength="80" :disabled="licensedBuild" /></label>
          <label class="settings-field"><span>页脚说明（可留空）</span><el-input v-model="touristSettings.footer_text" maxlength="120" :disabled="licensedBuild" /></label>
          <label class="settings-field"><span>{{ licensedBuild ? "数字人姓名（留空使用小灵）" : "数字人姓名（留空沿用形象配置）" }}</span><el-input v-model="touristSettings.guide_name" maxlength="24" :disabled="licensedBuild" /></label>
          <label class="settings-field"><span>数字人副标题</span><el-input v-model="touristSettings.guide_subtitle" maxlength="40" :disabled="licensedBuild" /></label>
          <label class="settings-field"><span>游客端字体</span>
            <el-select v-model="touristSettings.font_style" :disabled="licensedBuild">
              <el-option label="文化衬线字体" value="serif" />
              <el-option label="清晰无衬线字体" value="system" />
            </el-select>
          </label>
          <label class="settings-field settings-color"><span>主题强调色</span><input v-model="touristSettings.primary_color" type="color" :disabled="licensedBuild" /><code>{{ touristSettings.primary_color }}</code></label>
          <label class="settings-field settings-color"><span>背景渐隐色</span><input v-model="touristSettings.background_tint" type="color" :disabled="licensedBuild" /><code>{{ touristSettings.background_tint }}</code></label>
          <label class="settings-field settings-range"><span>两侧渐隐宽度 <b>{{ touristSettings.edge_fade_width }}%</b></span><el-slider v-model="touristSettings.edge_fade_width" :min="20" :max="48" :disabled="licensedBuild" /></label>
          <label class="settings-field settings-range"><span>渐隐深度 <b>{{ Math.round(touristSettings.background_tint_opacity * 100) }}%</b></span><el-slider v-model="touristSettings.background_tint_opacity" :min="0" :max="0.92" :step="0.02" :disabled="licensedBuild" /></label>
          <label class="settings-field settings-range"><span>边缘模糊 <b>{{ touristSettings.edge_blur }}px</b></span><el-slider v-model="touristSettings.edge_blur" :min="0" :max="36" :disabled="licensedBuild" /></label>
        </div>

        <div class="module-settings">
        <div class="module-settings-heading"><strong>游客端功能模块</strong><span>{{ licensedBuild ? "分发包只读展示现有配置" : "可改名称、启停和显示顺序" }}</span></div>
          <div v-for="(module, index) in touristSettings.modules" :key="module.id" class="module-setting-row">
            <el-switch v-model="module.enabled" :disabled="licensedBuild" :aria-label="`启用${module.title}`" />
            <el-input v-model="module.title" maxlength="24" :disabled="licensedBuild" :aria-label="`${module.title}显示名称`" />
            <div class="module-order-actions" v-if="!licensedBuild">
              <el-button text :disabled="index === 0" aria-label="上移" @click="moveModule(index, -1)">↑</el-button>
              <el-button text :disabled="index === touristSettings.modules.length - 1" aria-label="下移" @click="moveModule(index, 1)">↓</el-button>
            </div>
          </div>
        </div>
        <div class="module-settings">
        <div class="module-settings-heading"><strong>服务热线</strong><span>{{ licensedBuild ? "只读展示；号码及启用状态沿用服务端已保存配置" : "启用前请向景区核实号码；已保存的号码也需定期复核。启用后将显示在游客端。" }}</span></div>
          <div v-for="hotline in touristSettings.hotlines" :key="hotline.id" class="hotline-setting-row">
            <el-switch v-model="hotline.enabled" :disabled="licensedBuild" :aria-label="`启用${hotline.label}`" />
            <el-input v-model="hotline.label" maxlength="24" :disabled="licensedBuild" aria-label="服务名称" />
            <el-input v-model="hotline.number" maxlength="32" :disabled="licensedBuild" aria-label="联系电话" />
          </div>
        </div>
        <div class="module-settings">
        <div class="module-settings-heading"><strong>常用提问</strong><span>{{ licensedBuild ? "只读展示服务端已保存配置" : "最多 8 条，会显示在游客端导览区" }}</span></div>
          <div v-for="(question, index) in touristSettings.quick_questions" :key="index" class="quick-question-setting-row">
            <el-input v-model="touristSettings.quick_questions[index]" maxlength="80" :disabled="licensedBuild" :aria-label="`常用提问 ${index + 1}`" />
            <el-button text type="danger" :disabled="licensedBuild" aria-label="删除提问" @click="touristSettings.quick_questions.splice(index, 1)">删除</el-button>
          </div>
          <el-button v-if="touristSettings.quick_questions.length < 8" text type="primary" :disabled="licensedBuild" @click="touristSettings.quick_questions.push('')">添加常用提问</el-button>
        </div>
        <div v-if="!licensedBuild" class="asset-actions settings-actions">
          <el-button type="primary" :loading="settingsSaving" @click="handleSaveTouristSettings">保存游客端设置</el-button>
          <el-button :disabled="settingsSaving" @click="resetTouristSettings">恢复默认并保存</el-button>
        </div>
      </div>
    </article>

    <article class="panel-card">
      <div class="section-heading">
        <div>
          <h3>游客端风景背景</h3>
          <p>{{ licensedBuild ? "分发展示版本使用内置原创 SVG 背景；后台自定义背景不发送、不预览。" : "替换游客页面的整页风景图。按钮使用固定底色，明暗照片都不会改变按钮颜色。" }}</p>
        </div>
        <el-tag size="small" :type="licensedBuild ? 'info' : 'success'" effect="plain">{{ licensedBuild ? "内置背景" : "已接入" }}</el-tag>
      </div>

      <div v-if="!licensedBuild" class="card-body">
        <div class="field-hint">支持 JPG / PNG / WEBP，建议横向景区实景图</div>

        <div class="asset-preview" @click="openBackgroundPicker">
          <img
            v-if="backgroundPreviewUrl && !licensedBuild"
            :src="backgroundPreviewUrl"
            alt="游客端背景预览"
          />
          <div v-else class="asset-placeholder">
            <el-icon :size="30"><UploadFilled /></el-icon>
            <strong>点击上传游客端背景图</strong>
            <span>支持 JPG / PNG / WEBP，建议横向实景照片</span>
          </div>
        </div>

        <input v-if="!licensedBuild"
          ref="backgroundInputRef"
          class="hidden-input"
          type="file"
          accept="image/png,image/jpeg,image/webp"
          @change="handleBackgroundFileChange"
        />

        <div v-if="!licensedBuild" class="asset-file-meta">
          <strong>{{ selectedBackgroundFile?.name || backgroundAsset.file_name || "尚未选择图片" }}</strong>
          <span>{{ backgroundAsset.updated_at ? `最近更新：${formatUpdatedAt(backgroundAsset.updated_at)}` : "上传后会自动记录更新时间" }}</span>
        </div>

        <div class="asset-actions">
          <el-button v-if="!licensedBuild" @click="openBackgroundPicker" size="small">选择图片</el-button>
          <el-button
            v-if="!licensedBuild"
            type="primary"
            size="small"
            :loading="backgroundUploading"
            :disabled="!selectedBackgroundFile"
            @click="handleUploadBackground"
          >
            应用背景
          </el-button>
          <el-button v-if="!licensedBuild"
            size="small"
            :disabled="!backgroundAsset.asset_url || backgroundUploading"
            @click="handleClearBackground"
          >
            清除
          </el-button>
        </div>
      </div>
    </article>

    <article v-if="!licensedBuild" class="panel-card">
      <div class="section-heading">
        <div>
          <h3>本机背景图片草稿</h3>
          <p>图片仅保存在当前浏览器，不会发布到游客端；游客端线上背景请使用上方“游客背景图”设置。</p>
        </div>
        <el-tag size="small" :type="landingImages.length ? 'success' : 'info'" effect="plain">
          {{ landingImages.length ? `${landingImages.length} 张` : "0 张" }}
        </el-tag>
      </div>

      <div class="card-body">
        <div
          class="landing-upload-zone"
          @click="openLandingPicker"
        >
          <el-icon :size="32"><UploadFilled /></el-icon>
          <strong>选择本机背景图片</strong>
          <span>只用于当前浏览器预览，支持 JPG / PNG / WEBP，可批量选择</span>
        </div>

        <input
          ref="landingInputRef"
          class="hidden-input"
          type="file"
          accept="image/png,image/jpeg,image/webp"
          multiple
          @change="handleLandingFileSelect"
        />

        <div v-if="landingImages.length && !licensedBuild" class="landing-gallery">
          <div
            v-for="(img, idx) in landingImages"
            :key="img.id"
            class="landing-gallery-item"
          >
            <img :src="img.src" :alt="img.name" />
            <div class="landing-item-overlay">
              <span class="landing-item-name">{{ img.name }}</span>
              <button
                type="button"
                class="landing-item-remove"
                @click.stop="removeLandingImage(idx)"
                title="删除"
              >&times;</button>
            </div>
          </div>
        </div>

        <div class="asset-actions">
          <el-button @click="openLandingPicker" size="small">选择图片</el-button>
          <el-button
            type="primary"
            size="small"
            :disabled="!landingImages.length"
            @click="handleApplyLanding"
          >
            保存本机草稿
          </el-button>
          <el-button
            size="small"
            :disabled="!landingImages.length"
            @click="handleClearLanding"
          >
            清空本机草稿
          </el-button>
        </div>
      </div>
    </article>
  </section>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { Collection, PictureFilled, UploadFilled } from "@element-plus/icons-vue";

import {
  clearTouristBackground,
  fetchDisplayAssets,
  uploadTouristBackground,
  updateTouristDisplaySettings,
  updateWelcomeText,
} from "../../api/admin";
import { resolveDisplayAssetUrl as resolveAssetUrl } from "../../api/display";

const LANDING_STORAGE_KEY = "a5-landing-images-v1";
const licensedBuild = import.meta.env.VITE_PUBLIC_BUILD_MODE !== "internal";

const initialized = ref(false);
const settingsLoaded = ref(false);
const pageLoading = ref(false);
const lastUpdatedAt = ref("");
const backgroundInputRef = ref(null);
const landingInputRef = ref(null);
const selectedBackgroundFile = ref(null);
const selectedBackgroundPreviewUrl = ref("");
const backgroundUploading = ref(false);
const backgroundAsset = ref({
  asset_url: "",
  file_name: "",
  updated_at: "",
});

const DEFAULT_WELCOME = "欢迎来到这里，我会陪您探索景点、规划路线并了解景区服务。";
const welcomeTextValue = ref(DEFAULT_WELCOME);
const welcomeTextEditing = ref(false);
const welcomeTextSaving = ref(false);

const DEFAULT_TOURIST_SETTINGS = {
  brand_name: "数字人导览", landing_tagline: "走进风景，听见这里的故事。", footer_text: "",
  guide_name: "", guide_subtitle: "数字人导游",
  primary_color: "#dce7d7", background_tint: "#18352b", background_tint_opacity: 0.72,
  edge_fade_width: 36, edge_blur: 20, font_style: "serif",
  modules: [
    { id: "explore", title: "景点探索", enabled: true, order: 10 },
    { id: "map", title: "实时地图", enabled: true, order: 20 },
    { id: "route", title: "智能路线", enabled: true, order: 30 },
    { id: "quiz", title: "文化故事", enabled: true, order: 40 },
  ],
  quick_questions: [
    "有哪些值得看的景点？", "推荐一条游览路线", "这里有什么代表性的故事？", "附近适合拍照的景点有哪些？",
  ],
  hotlines: [
    { id: "broadcast", label: "广播找人", description: "寻人广播·游客中心", number: "0510-85688631", enabled: false },
    { id: "complaint", label: "景区投诉", description: "服务投诉建议", number: "400-168-0303转5", enabled: false },
    { id: "emergency", label: "医疗急救", description: "紧急医疗救助", number: "0510-85688120", enabled: false },
  ],
};
const touristSettings = ref(structuredClone(DEFAULT_TOURIST_SETTINGS));
const settingsSaving = ref(false);

const landingImages = ref([]);

const backgroundPreviewUrl = computed(() =>
  licensedBuild ? "" : selectedBackgroundPreviewUrl.value || resolveAssetUrl(backgroundAsset.value.asset_url),
);

function formatNow() {
  return new Intl.DateTimeFormat("zh-CN", {
    month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit",
  }).format(new Date());
}

function formatUpdatedAt(value) {
  if (!value) return "";
  try {
    return new Intl.DateTimeFormat("zh-CN", {
      month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit",
    }).format(new Date(value));
  } catch {
    return value;
  }
}

function revokeBackgroundPreview() {
  if (selectedBackgroundPreviewUrl.value) {
    URL.revokeObjectURL(selectedBackgroundPreviewUrl.value);
    selectedBackgroundPreviewUrl.value = "";
  }
}

function openBackgroundPicker() { backgroundInputRef.value?.click(); }

function handleBackgroundFileChange(event) {
  const file = event.target?.files?.[0] || null;
  selectedBackgroundFile.value = file;
  revokeBackgroundPreview();
  if (file) selectedBackgroundPreviewUrl.value = URL.createObjectURL(file);
}

function loadLandingImages() {
  if (licensedBuild) { landingImages.value = []; return; }
  try { const raw = localStorage.getItem(LANDING_STORAGE_KEY); if (raw) landingImages.value = JSON.parse(raw); }
  catch { landingImages.value = []; }
}

function saveLandingImages() {
  try {
    const payload = JSON.stringify(landingImages.value);
    localStorage.setItem(LANDING_STORAGE_KEY, payload);
    return true;
  } catch (e) {
    const sizeMB = (new Blob([JSON.stringify(landingImages.value)]).size / 1024 / 1024).toFixed(1);
    ElMessage.error(`图片存储失败（约 ${sizeMB}MB），超出浏览器 localStorage 容量限制。请减少图片数量或使用更小的文件。`);
    return false;
  }
}

function openLandingPicker() { landingInputRef.value?.click(); }

function handleLandingFileSelect(event) {
  const files = event.target?.files;
  if (!files || !files.length) return;
  let loaded = 0;
  const total = files.length;
  for (const file of files) {
    const reader = new FileReader();
    reader.onload = (e) => {
      landingImages.value.push({
        id: Date.now() + Math.random().toString(36).slice(2),
        name: file.name,
        src: e.target.result,
      });
      loaded++;
      if (loaded === total) {
        const saved = saveLandingImages();
        lastUpdatedAt.value = formatNow();
        if (saved) {
          ElMessage.success(`已添加 ${total} 张背景图`);
        }
      }
    };
    reader.onerror = () => {
      loaded++;
      ElMessage.error(`"${file.name}" 读取失败`);
    };
    reader.readAsDataURL(file);
  }
  if (landingInputRef.value) landingInputRef.value.value = "";
}

function removeLandingImage(idx) {
  landingImages.value.splice(idx, 1);
  const saved = saveLandingImages();
  if (saved) {
    lastUpdatedAt.value = formatNow();
    ElMessage.success("已移除背景图");
  }
}

function handleApplyLanding() {
  const saved = saveLandingImages();
  lastUpdatedAt.value = formatNow();
  if (saved) ElMessage.success("本机背景图片草稿已保存");
}

function handleClearLanding() {
  ElMessageBox.confirm("确定清空当前浏览器保存的背景图片草稿吗？", "提示", { type: "warning" })
    .then(() => { landingImages.value = []; saveLandingImages(); lastUpdatedAt.value = formatNow(); ElMessage.success("已清空本机草稿背景图"); })
    .catch(() => {});
}

async function loadDisplayAssetState() {
  const assets = await fetchDisplayAssets();
  backgroundAsset.value = {
    asset_url: licensedBuild ? "" : assets?.tourist_background?.asset_url || "",
    file_name: assets?.tourist_background?.file_name || "",
    updated_at: assets?.tourist_background?.updated_at || "",
  };
  welcomeTextValue.value = assets?.welcome_text || DEFAULT_WELCOME;
  touristSettings.value = {
    ...structuredClone(DEFAULT_TOURIST_SETTINGS),
    ...(assets?.tourist_settings || {}),
    modules: structuredClone(assets?.tourist_settings?.modules || DEFAULT_TOURIST_SETTINGS.modules),
    quick_questions: [...(assets?.tourist_settings?.quick_questions || DEFAULT_TOURIST_SETTINGS.quick_questions)],
    hotlines: structuredClone(assets?.tourist_settings?.hotlines || DEFAULT_TOURIST_SETTINGS.hotlines),
  };
  settingsLoaded.value = true;
}

function moveModule(index, direction) {
  const target = index + direction;
  if (target < 0 || target >= touristSettings.value.modules.length) return;
  const modules = [...touristSettings.value.modules];
  [modules[index], modules[target]] = [modules[target], modules[index]];
  modules.forEach((module, order) => { module.order = (order + 1) * 10; });
  touristSettings.value.modules = modules;
}

function resetTouristSettings() {
  touristSettings.value = structuredClone(DEFAULT_TOURIST_SETTINGS);
  handleSaveTouristSettings();
}

async function handleSaveTouristSettings() {
  if (!settingsLoaded.value) { ElMessage.warning("尚未成功读取现有设置，不能保存"); return; }
  if (settingsSaving.value) return;
  settingsSaving.value = true;
  try {
    touristSettings.value = await updateTouristDisplaySettings(touristSettings.value);
    lastUpdatedAt.value = formatNow();
    ElMessage.success("游客端品牌与主题设置已保存");
  } catch (error) {
    ElMessage.error(`游客端设置保存失败：${error?.response?.data?.detail || error.message}`);
  } finally {
    settingsSaving.value = false;
  }
}

async function loadPageData() {
  pageLoading.value = true;
  try {
    settingsLoaded.value = false;
    await loadDisplayAssetState();
    if (licensedBuild) backgroundAsset.value = { asset_url: "", file_name: "", updated_at: "" };
    else loadLandingImages();
    initialized.value = true;
    lastUpdatedAt.value = formatNow();
  } catch (error) {
    settingsLoaded.value = false;
    ElMessage.error(`配置读取失败：${error?.response?.data?.detail || error.message || "请检查后端服务"}`);
  } finally {
    pageLoading.value = false;
  }
}

async function handleUploadBackground() {
  if (licensedBuild) return;
  if (!selectedBackgroundFile.value) return;
  backgroundUploading.value = true;
  try {
    const response = await uploadTouristBackground(selectedBackgroundFile.value);
    backgroundAsset.value = {
      asset_url: response.asset?.asset_url || "",
      file_name: response.asset?.file_name || "",
      updated_at: response.asset?.updated_at || "",
    };
    if (backgroundInputRef.value) backgroundInputRef.value.value = "";
    selectedBackgroundFile.value = null;
    revokeBackgroundPreview();
    lastUpdatedAt.value = formatNow();
    ElMessage.success("游客端背景已更新");
  } catch (error) {
    ElMessage.error(`背景上传失败：${error?.response?.data?.detail || error.message}`);
  } finally {
    backgroundUploading.value = false;
  }
}

async function handleClearBackground() {
  if (licensedBuild) return;
  try {
    await ElMessageBox.confirm("确定清除当前游客端自定义背景吗？", "提示", { type: "warning" });
    backgroundUploading.value = true;
    const response = await clearTouristBackground();
    backgroundAsset.value = {
      asset_url: response.asset?.asset_url || "",
      file_name: response.asset?.file_name || "",
      updated_at: response.asset?.updated_at || "",
    };
    if (backgroundInputRef.value) backgroundInputRef.value.value = "";
    selectedBackgroundFile.value = null;
    revokeBackgroundPreview();
    lastUpdatedAt.value = formatNow();
    ElMessage.success("自定义背景已清除");
  } catch (error) {
    if (error !== "cancel") ElMessage.error(`清除失败：${error?.response?.data?.detail || error.message}`);
  } finally {
    backgroundUploading.value = false;
  }
}

async function handleSaveWelcomeText() {
  if (welcomeTextSaving.value) return;
  welcomeTextSaving.value = true;
  try {
    const response = await updateWelcomeText(welcomeTextValue.value);
    welcomeTextValue.value = response.welcome_text;
    welcomeTextEditing.value = false;
    lastUpdatedAt.value = formatNow();
    ElMessage.success("欢迎语已更新");
  } catch (error) {
    ElMessage.error(`欢迎语保存失败：${error?.response?.data?.detail || error.message}`);
    await loadDisplayAssetState();
  } finally {
    welcomeTextSaving.value = false;
  }
}

function handleCancelWelcomeText() {
  welcomeTextEditing.value = false;
  loadDisplayAssetState();
}

onMounted(() => { loadPageData(); });
onBeforeUnmount(() => { revokeBackgroundPreview(); });
</script>

<style scoped>
.asset-readonly { color: #30463c; }
.asset-facts {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(220px, 100%), 1fr));
  gap: 16px;
  margin: 0 0 16px;
}
.asset-facts > * {
  min-width: 0;
  padding: 16px;
  border: 1px solid #ddd5c3;
  border-radius: 4px;
  background: #f4f0e6;
  overflow-wrap: anywhere;
}
.asset-facts dt { color: #5d6c64; font-size: 12px; }
.asset-facts dd { margin: 4px 0 0; color: #163329; font-weight: 600; }
.asset-facts h4 { margin: 0 0 8px; color: #163329; }
.asset-facts ul { margin: 0; padding-left: 16px; }
.asset-facts li + li { margin-top: 4px; }

.display-assets-layout {
  display: grid;
  gap: 16px;
}

.assets-hero {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 24px;
  padding: 24px;
  background: linear-gradient(145deg, #132a22 0%, #1c3d31 58%, #254f40 100%);
  border: 1px solid #2b5546;
  border-top: 2px solid #cfa562;
  border-radius: 4px;
  color: #f8f4ea;
}

.assets-hero h2 {
  margin: 0 0 8px;
  font-family: "Folio XiaoWei", "Songti SC", "STSong", serif;
  font-size: clamp(22px, 3vw, 28px);
  font-weight: 400;
  line-height: 1.2;
  letter-spacing: 0.06em;
}

.assets-hero p {
  max-width: 640px;
  margin: 0;
  color: rgba(248, 244, 234, 0.76);
  font-size: 13px;
  line-height: 1.6;
}

.hero-actions {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-shrink: 0;
}

.hero-updated {
  color: rgba(248, 244, 234, 0.65);
  font-size: 12px;
}

.hero-refresh-btn {
  --el-button-bg-color: rgba(255, 255, 255, 0.08);
  --el-button-border-color: rgba(255, 255, 255, 0.18);
  --el-button-text-color: #f8f4ea;
}

.stat-row {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}

.stat-item {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 16px;
  border: 1px solid #ddd5c3;
  border-radius: 4px;
  background: #fcfaf4;
}

.stat-icon {
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  width: 36px;
  height: 36px;
  border-radius: 4px;
}

.stat-icon-blue {
  background: rgba(22, 51, 41, 0.1);
  color: #163329;
}

.stat-icon-gold {
  background: rgba(181, 141, 77, 0.14);
  color: #8c6529;
}

.stat-body {
  flex: 1;
  min-width: 0;
}

.stat-title {
  font-size: 12px;
  color: #5d6c64;
}

.stat-desc {
  font-size: 13px;
  color: #163329;
  margin-top: 4px;
  font-weight: 600;
}

.stat-badge {
  display: inline-flex;
  align-items: center;
  flex-shrink: 0;
  min-height: 24px;
  padding: 0 8px;
  border-radius: 4px;
  font-size: 12px;
  color: #5d6c64;
  background: rgba(93, 108, 100, 0.08);
}

.stat-badge-set {
  color: #163329;
  background: rgba(22, 51, 41, 0.1);
}

.panel-card {
  border: 1px solid #ddd5c3;
  border-radius: 4px;
  background: #fcfaf4;
  overflow: hidden;
}

.section-heading {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  padding: 24px 24px 0;
}

.section-heading h3 {
  margin: 0 0 8px;
  color: #163329;
  font-family: "Folio XiaoWei", "Songti SC", "STSong", serif;
  font-size: 18px;
  font-weight: 400;
}

.section-heading p {
  margin: 0;
  color: #5d6c64;
  font-size: 12px;
  line-height: 1.5;
}

.card-body {
  padding: 16px 24px 24px;
}

.settings-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px 24px;
}

.settings-field {
  display: grid;
  gap: 8px;
  min-width: 0;
  color: #3d4f46;
  font-size: 13px;
}

.settings-field :deep(.el-select) { width: 100%; }
.settings-field b { color: #163329; font-variant-numeric: tabular-nums; font-weight: 600; }
.settings-color { grid-template-columns: 1fr auto auto; align-items: center; }
.settings-color span { grid-column: 1 / -1; }
.settings-color input { width: 48px; height: 36px; padding: 2px; border: 1px solid #d4cab6; border-radius: 4px; background: white; }
.settings-color code { color: #5d6c64; font-size: 12px; }
.settings-range { align-content: start; }
.settings-range > span { display: flex; justify-content: space-between; gap: 8px; }
.module-settings { margin-top: 24px; padding-top: 16px; border-top: 1px solid #e3d9cc; }
.module-settings-heading { display: flex; justify-content: space-between; gap: 12px; margin-bottom: 8px; color: #163329; font-size: 13px; font-weight: 600; }
.module-settings-heading span { color: #6c7a72; font-size: 12px; font-weight: 400; }
.module-setting-row { display: grid; grid-template-columns: 44px minmax(0, 1fr) 76px; align-items: center; gap: 12px; min-height: 48px; border-bottom: 1px solid #eae2d3; }
.hotline-setting-row { display: grid; grid-template-columns: 44px minmax(140px, .8fr) minmax(180px, 1.2fr); align-items: center; gap: 12px; min-height: 48px; border-bottom: 1px solid #eae2d3; }
.quick-question-setting-row { display: grid; grid-template-columns: minmax(0, 1fr) 64px; align-items: center; gap: 8px; margin-bottom: 8px; }
.module-order-actions { display: flex; justify-content: flex-end; }
.settings-actions { margin-top: 16px; }

.field-hint {
  color: #5d6c64;
  font-size: 12px;
  margin-bottom: 8px;
}

.asset-preview {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 144px;
  border: 1px dashed #c8beaa;
  border-radius: 4px;
  overflow: hidden;
  background: #f4f0e6;
  cursor: pointer;
  transition: border-color 0.15s ease;
}

.asset-preview:hover {
  border-color: #163329;
}

.asset-preview img {
  width: 100%;
  height: 144px;
  object-fit: cover;
  display: block;
}

.asset-placeholder {
  display: grid;
  gap: 8px;
  text-align: center;
  color: #5d6c64;
}

.asset-placeholder .el-icon {
  margin: 0 auto;
  color: #5d6c64;
  opacity: 0.55;
}

.asset-file-meta {
  display: grid;
  gap: 4px;
  margin-top: 12px;
}

.asset-file-meta strong {
  color: #163329;
  font-size: 13px;
}

.asset-file-meta span {
  color: #5d6c64;
  font-size: 12px;
}

.asset-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 12px;
}

.hidden-input {
  display: none;
}

.welcome-display {
  padding: 16px 24px 24px;
}

.welcome-display p {
  margin: 0;
  padding: 12px 16px;
  border: 1px solid #e3d9cc;
  border-radius: 4px;
  background: #f4f0e6;
  color: #17231e;
  font-size: 13px;
  line-height: 1.65;
}

.welcome-edit-area {
  padding: 16px 24px 24px;
}

.welcome-textarea {
  width: 100%;
  min-height: 88px;
  padding: 12px;
  border: 1px solid #cfc6b2;
  border-radius: 4px;
  background: #ffffff;
  color: #17231e;
  font-family: inherit;
  font-size: 13px;
  line-height: 1.6;
  outline: none;
  resize: vertical;
  box-sizing: border-box;
}

.welcome-textarea:focus {
  border-color: #163329;
  box-shadow: 0 0 0 3px rgba(22, 51, 41, 0.12);
}

.welcome-edit-actions {
  display: flex;
  gap: 8px;
  margin-top: 12px;
}

.landing-upload-zone {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  min-height: 120px;
  border: 1px dashed #c8beaa;
  border-radius: 4px;
  background: #f4f0e6;
  cursor: pointer;
  transition: border-color 0.15s ease, background 0.15s ease;
  padding: 24px;
}

.landing-upload-zone:hover {
  border-color: #163329;
  background: rgba(22, 51, 41, 0.04);
}

.landing-upload-zone .el-icon {
  color: #5d6c64;
  opacity: 0.55;
}

.landing-upload-zone strong {
  font-size: 13px;
  color: #163329;
}

.landing-upload-zone span {
  font-size: 12px;
  color: #6c7a72;
}

.landing-gallery {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
  margin-top: 12px;
}

.landing-gallery-item {
  position: relative;
  border: 1px solid #ddd5c3;
  border-radius: 4px;
  overflow: hidden;
  background: #f4f0e6;
  height: 84px;
}

.landing-gallery-item img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}

.landing-item-overlay {
  position: absolute;
  bottom: 0;
  left: 0;
  right: 0;
  padding: 4px 8px;
  background: linear-gradient(transparent, rgba(14, 28, 22, 0.65));
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.landing-item-name {
  font-size: 11px;
  color: #fff;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 68%;
}

.landing-item-remove {
  width: 18px;
  height: 18px;
  border: none;
  border-radius: 2px;
  background: rgba(255, 255, 255, 0.22);
  color: #fff;
  font-size: 11px;
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  line-height: 1;
}

.landing-item-remove:hover {
  background: rgba(185, 56, 46, 0.8);
}

@media (max-width: 1280px) {
  .stat-row {
    grid-template-columns: 1fr;
  }
  .landing-gallery {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}

@media (max-width: 760px) {
  .assets-hero,
  .hero-actions {
    flex-direction: column;
    align-items: flex-start;
  }

  .landing-gallery {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .settings-grid { grid-template-columns: 1fr; }
  .module-settings-heading { flex-direction: column; gap: 4px; }
}
</style>
