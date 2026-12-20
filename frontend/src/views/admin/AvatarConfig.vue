<template>
  <section class="avatar-admin-layout">
    <header class="panel-card avatar-hero">
      <div>
        <h2>数字人配置</h2>
        <p>统一维护游客端导览形象与语音表现，让数字人页面既能讲得清楚，也能展示得更有景区气质。</p>
      </div>
      <div class="hero-actions">
        <span v-if="lastUpdatedAt" class="hero-updated">更新于 {{ lastUpdatedAt }}</span>
        <el-button :loading="pageLoading" @click="loadPageData">刷新配置</el-button>
      </div>
    </header>

    <div class="stat-grid" v-loading="pageLoading && !initialized">
      <article
        v-for="card in summaryCards"
        :key="card.key"
        class="stat-card"
        :style="{ '--accent': card.accent, '--accent-soft': card.soft }"
      >
        <span class="stat-kicker">{{ card.kicker }}</span>
        <strong class="stat-value">{{ card.value }}</strong>
        <span class="stat-label">{{ card.label }}</span>
        <p class="stat-note">{{ card.note }}</p>
      </article>
    </div>

    <article class="panel-card avatar-workbench">
      <div class="section-heading">
        <div>
          <h3>数字人工作台</h3>
          <p>调整游客端当前使用的形象、语音音色和演示状态，保存后可直接应用到导览页。</p>
        </div>
      </div>

      <div class="workbench-grid">
        <div class="workbench-left">
          <div class="sub-block">
            <div class="block-head">
              <strong>外观形象</strong>
              <small>三套数字人导览气质可切换</small>
            </div>
            <div class="model-grid">
              <button
                v-for="model in modelList"
                :key="model.key"
                type="button"
                :class="['model-card', { active: selectedPreset === model.key }]"
                @click="selectModel(model.key)"
              >
                <div class="model-preview">
                  <div class="model-placeholder" :class="`preview-${model.cssClass || model.key}`">
                    <span class="model-initial">{{ model.label[0] }}</span>
                  </div>
                  <div v-if="selectedPreset === model.key" class="model-check">✓</div>
                </div>
                <div class="model-info">
                  <strong>{{ model.label }}</strong>
                </div>
              </button>
            </div>
          </div>

          <div class="sub-block">
            <div class="block-head">
              <strong>语音音色</strong>
              <small>保存后应用到游客端回答语音</small>
            </div>

            <el-form label-width="84px" class="voice-form">
              <el-form-item label="音色">
                <el-select v-model="voiceType" placeholder="选择音色">
                  <el-option label="温柔女声" value="gentle-female" />
                  <el-option label="知性女声" value="calm-female" />
                  <el-option label="沉稳男声" value="deep-male" />
                  <el-option label="活泼女声" value="lively-female" />
                </el-select>
                <el-button class="voice-preview-btn" :loading="voicePreviewLoading" @click="handleVoicePreview">试听真实音色</el-button>
                <div class="voice-provider-note">
                  <span>{{ selectedVoiceOption.description }}；实际供应商及音色以试听结果为准。</span>
                </div>
                <div
                  v-if="voicePreviewPlaying && voicePreviewResult"
                  class="voice-preview-status"
                  role="status"
                  aria-live="polite"
                >
                  <strong>试听播放中</strong>
                  <span>{{ voicePreviewResult.voiceLabel }} · {{ voicePreviewResult.providerVoice }}</span>
                  <small>仅表示本页试听音频已开始播放，不代表游客端实时状态。</small>
                </div>
              </el-form-item>
              <el-divider content-position="left">
                <span style="font-size:12px;color:#6c757d">以下为本机演示偏好，不影响游客端</span>
              </el-divider>
              <el-form-item label="语速">
                <el-slider v-model="speechRate" :min="80" :max="150" :step="5" show-input />
              </el-form-item>
              <el-form-item label="音量">
                <el-slider v-model="volume" :min="50" :max="100" :step="5" show-input />
              </el-form-item>
            </el-form>
          </div>
        </div>

        <div class="workbench-right">
          <div class="sub-block preview-block">
            <div class="block-head">
              <strong>实时预览</strong>
              <small>用于答辩前快速确认人物状态</small>
            </div>
            <div class="preview-area">
              <div class="preview-canvas-wrapper">
                <div v-if="previewError" class="preview-error-overlay">
                  <span>模型加载失败</span>
                </div>
                <ThreeAvatar
                  v-if="!previewError"
                  :preset="selectedPreset"
                  :emotion="previewEmotion"
                  :is-speaking="previewSpeaking"
                  :reaction-token="previewReactionToken"
                  :action="previewAction"
                  :action-key="previewActionKey"
                  @loaded="handlePreviewLoaded"
                  @error="handlePreviewError"
                  @action-start="handlePreviewActionStart"
                  @action-end="handlePreviewActionEnd"
                  @action-error="handlePreviewActionError"
                />
              </div>
              <div class="preview-status-card" aria-live="polite">
                <div class="preview-status-head">
                  <strong>当前预览状态</strong>
                  <span :class="['preview-status-badge', `is-${previewActionStatus.tone}`]">
                    {{ previewActionStatus.label }}
                  </span>
                </div>
                <dl class="preview-status-grid">
                  <div>
                    <dt>当前动作</dt>
                    <dd>{{ activePreviewAction ? activePreviewAction.label : "未开始播放" }}</dd>
                  </div>
                  <div>
                    <dt>触发原因</dt>
                    <dd>{{ activePreviewAction ? activePreviewAction.trigger : "—" }}</dd>
                  </div>
                  <div>
                    <dt>表情</dt>
                    <dd>{{ previewExpressionLabel }}（模拟预览）</dd>
                  </div>
                  <div>
                    <dt>口型</dt>
                    <dd>{{ previewSpeaking ? "模拟口型预览中（非真实语音同步）" : "未开启（非真实语音同步）" }}</dd>
                  </div>
                </dl>
                <p v-if="previewError" class="preview-status-error" role="alert">
                  模型加载失败，已清除动作与音色试听的旧状态。
                </p>
                <p v-else-if="previewActionError" class="preview-status-error" role="alert">
                  {{ previewActionError }}
                </p>
                <p v-else-if="previewActionTimeoutMessage" class="preview-status-pending" role="status">
                  {{ previewActionTimeoutMessage }}
                </p>
                <p v-else-if="pendingPreviewAction && !activePreviewAction" class="preview-status-pending">
                  已请求「{{ pendingPreviewAction.label }}」，等待动作真正开始播放…
                </p>
                <p class="preview-status-note">
                  以上仅用于本页管理员手动预览，不代表游客端实时状态，也不代表真实语音同步或 TTS 可用性。
                </p>
              </div>
              <div class="preview-controls">
                <div class="preview-control-row">
                  <span>表情</span>
                  <div class="preview-option-group">
                    <el-button @click="setPreviewExpression('happy')" :type="previewEmotion === 'happy' ? 'primary' : 'default'">亲切微笑</el-button>
                    <el-button @click="setPreviewExpression('relaxed')" :type="previewEmotion === 'relaxed' ? 'primary' : 'default'">专注聆听</el-button>
                    <el-button @click="setPreviewExpression('apology')" :type="previewEmotion === 'apology' ? 'primary' : 'default'">安抚歉意</el-button>
                  </div>
                </div>
                <div class="preview-control-row">
                  <span>动作</span>
                  <div class="preview-action-grid">
                    <el-button
                      v-for="action in previewActionOptions"
                      :key="action.key"
                      class="preview-action-btn"
                      :type="activePreviewAction?.name === action.key ? 'primary' : 'default'"
                      @click="playPreviewAction(action.key)"
                    >
                      {{ action.buttonLabel }}
                    </el-button>
                  </div>
                </div>
                <div class="preview-control-row">
                  <span>口型</span>
                  <el-button @click="previewSpeaking = !previewSpeaking" :type="previewSpeaking ? 'warning' : 'default'">
                    {{ previewSpeaking ? "停止口型预览" : "预览讲解口型" }}
                  </el-button>
                </div>
              </div>
            </div>
          </div>

          <div class="workbench-actions">
            <el-button type="primary" size="large" :loading="saving" @click="handleSave">保存数字人配置</el-button>
            <el-button size="large" :disabled="saving" @click="handleReset">恢复默认</el-button>
          </div>
        </div>
      </div>
    </article>
  </section>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { ElMessage } from "element-plus";

import ThreeAvatar from "../../components/ThreeAvatar.vue";
import {
  fetchAvatarConfigs,
  previewAvatarVoice,
  saveAvatarConfig,
  updateAvatarConfig,
} from "../../api/admin";
import {
  DEFAULT_AVATAR_PRESET,
  DEFAULT_AVATAR_VOICE,
  normalizeAvatarPreset,
  normalizeAvatarPresetFromModelPath,
  normalizeAvatarVoiceType,
} from "../../utils/avatarConfig";

const STORAGE_KEY = "a5-avatar-config-v1";
const PREVIEW_ACTION_PENDING_TIMEOUT_MS = 6000;

const modelList = [
  { key: "monk", label: "宁灵", description: "庄重安定 · 国风文化讲解", cssClass: "monk" },
  { key: "hanfu", label: "清岚", description: "雅致温润 · 文化叙事导览", cssClass: "hanfu" },
  { key: "modern", label: "景行", description: "亲切利落 · 现代智能导览", cssClass: "modern" },
];

const voiceOptions = [
  { value: "gentle-female", label: "温柔女声", description: "温暖亲切，适合欢迎与陪伴导览" },
  { value: "calm-female", label: "知性女声", description: "清晰沉静，适合文化知识讲解" },
  { value: "deep-male", label: "沉稳男声", description: "稳重厚实，适合历史文化讲解" },
  { value: "lively-female", label: "活泼女声", description: "明快活泼，适合亲子互动场景" },
];

const previewActionOptions = [
  { key: "two_hand_wave", buttonLabel: "双手欢迎", eventLabel: "双手挥手欢迎" },
  { key: "lean_in", buttonLabel: "侧耳倾听", eventLabel: "侧耳倾听" },
  { key: "think", buttonLabel: "思考", eventLabel: "思考" },
  { key: "speaking_point", buttonLabel: "指引方向", eventLabel: "讲解时指引方向" },
  { key: "praise", buttonLabel: "大拇指称赞", eventLabel: "大拇指称赞" },
  { key: "guide_narrate", buttonLabel: "导览讲解", eventLabel: "导览讲解" },
  { key: "applaud", buttonLabel: "热烈鼓掌", eventLabel: "热烈鼓掌" },
  { key: "vrma_standard_greet", buttonLabel: "VRMA 问候", eventLabel: "标准问候（VRMA）" },
];

const previewActionLabelMap = Object.fromEntries(
  previewActionOptions.map((item) => [item.key, item.eventLabel]),
);

const expressionLabels = {
  neutral: "自然平静",
  happy: "亲切微笑",
  relaxed: "专注聆听",
  apology: "安抚歉意",
};

function loadLocalPrefs() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      return {
        speechRate: typeof parsed.speechRate === "number" ? parsed.speechRate : 100,
        volume: typeof parsed.volume === "number" ? parsed.volume : 80,
      };
    }
  } catch {
    // ignore invalid local cache
  }
  return { speechRate: 100, volume: 80 };
}

const localPrefs = loadLocalPrefs();
const initialized = ref(false);
const pageLoading = ref(false);
const saving = ref(false);
const lastUpdatedAt = ref("");
const presetToConfigId = ref({});
const previewEmotion = ref("neutral");
const previewSpeaking = ref(false);
const previewReactionToken = ref(0);
const previewAction = ref("");
const previewActionKey = ref(0);
const activePreviewAction = ref(null);
const pendingPreviewAction = ref(null);
const previewActionError = ref("");
const previewActionTimeoutMessage = ref("");
const previewError = ref(false);
const voicePreviewLoading = ref(false);
const voicePreviewPlaying = ref(false);
const voicePreviewResult = ref(null);
let previewAudio = null;
let voicePreviewRequestToken = 0;
let pendingPreviewTimer = null;
let previewActionRequestToken = 0;

const selectedPreset = ref(DEFAULT_AVATAR_PRESET);
const voiceType = ref(DEFAULT_AVATAR_VOICE);
const speechRate = ref(localPrefs.speechRate);
const volume = ref(localPrefs.volume);

const currentAvatarLabel = computed(() => {
  return modelList.find((item) => item.key === selectedPreset.value)?.label || "未选择";
});

const voiceLabel = computed(() => {
  return {
    "gentle-female": "温柔女声",
    "calm-female": "知性女声",
    "deep-male": "沉稳男声",
    "lively-female": "活泼女声",
  }[voiceType.value] || "默认音色";
});

const selectedVoiceOption = computed(() =>
  voiceOptions.find((item) => item.value === voiceType.value) || voiceOptions[0],
);

const previewExpressionLabel = computed(() => {
  return expressionLabels[previewEmotion.value] || previewEmotion.value || expressionLabels.neutral;
});

const previewActionStatus = computed(() => {
  if (previewError.value) return { key: "model-error", label: "模型加载失败", tone: "danger" };
  if (activePreviewAction.value) return { key: "playing", label: "动作播放中", tone: "active" };
  if (previewActionError.value) return { key: "error", label: "动作预览失败", tone: "danger" };
  if (pendingPreviewAction.value) return { key: "pending", label: "等待动作开始", tone: "pending" };
  if (previewActionTimeoutMessage.value) return { key: "timeout", label: "动作未开始", tone: "pending" };
  return { key: "idle", label: "待机中", tone: "idle" };
});

const summaryCards = computed(() => [
  {
    key: "avatar",
    kicker: "",
    value: currentAvatarLabel.value,
    label: "当前数字人形象",
    note: "决定游客端的第一人物印象与讲解气质。",
    accent: "#0f766e",
    soft: "#dcf7f1",
  },
  {
    key: "voice",
    kicker: "",
    value: voiceLabel.value,
    label: "当前语音音色",
    note: "会直接影响游客端回答播放时的服务感。",
    accent: "#b8894f",
    soft: "#f8ecd8",
  },
]);

function formatNow() {
  return new Intl.DateTimeFormat("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date());
}

function clearPendingPreviewTimer() {
  if (pendingPreviewTimer === null) return;
  clearTimeout(pendingPreviewTimer);
  pendingPreviewTimer = null;
}

function resetActionPreviewState() {
  clearPendingPreviewTimer();
  previewActionRequestToken += 1;
  previewAction.value = "";
  activePreviewAction.value = null;
  pendingPreviewAction.value = null;
  previewActionError.value = "";
  previewActionTimeoutMessage.value = "";
}

function stopVoicePreview() {
  voicePreviewRequestToken += 1;
  voicePreviewLoading.value = false;
  voicePreviewPlaying.value = false;
  voicePreviewResult.value = null;
  if (!previewAudio) return;
  const audio = previewAudio;
  previewAudio = null;
  audio.onended = null;
  audio.onerror = null;
  audio.pause();
}

function selectModel(key) {
  selectedPreset.value = key;
  previewError.value = false;
}

function handlePreviewError(err) {
  previewError.value = true;
  previewSpeaking.value = false;
  resetActionPreviewState();
  stopVoicePreview();
  ElMessage.error(`数字人模型加载失败：${err?.message || "网络异常"}`);
}

function handlePreviewLoaded() {
  previewError.value = false;
}

function setPreviewExpression(emotion) {
  previewEmotion.value = emotion;
  previewSpeaking.value = false;
  previewReactionToken.value += 1;
}

function playPreviewAction(action) {
  if (previewError.value) {
    ElMessage.warning("数字人模型加载失败，当前无法预览动作");
    return;
  }
  const option = previewActionOptions.find((item) => item.key === action);
  clearPendingPreviewTimer();
  previewActionRequestToken += 1;
  const requestToken = previewActionRequestToken;
  const pending = {
    name: action,
    label: option?.eventLabel || previewActionLabelMap[action] || action,
    token: requestToken,
  };
  previewActionError.value = "";
  previewActionTimeoutMessage.value = "";
  pendingPreviewAction.value = pending;
  previewAction.value = action;
  previewActionKey.value += 1;
  pendingPreviewTimer = setTimeout(() => {
    pendingPreviewTimer = null;
    if (pendingPreviewAction.value?.token !== requestToken) return;
    pendingPreviewAction.value = null;
    if (previewAction.value === pending.name) previewAction.value = "";
    previewActionTimeoutMessage.value = `「${pending.label}」未开始，可能受冷却或优先级限制`;
    ElMessage.warning(previewActionTimeoutMessage.value);
  }, PREVIEW_ACTION_PENDING_TIMEOUT_MS);
}

function handlePreviewActionStart(payload = {}) {
  const pending = pendingPreviewAction.value;
  const existing = activePreviewAction.value;
  const actionName = payload.action || pending?.name || previewAction.value;
  if (!actionName) return;
  // 已有更新的请求在等待时，忽略不匹配的旧 action-start 事件。
  if (pending && actionName !== pending.name) return;
  const label = payload.label
    || previewActionLabelMap[actionName]
    || (pending?.name === actionName ? pending.label : "")
    || (existing?.name === actionName ? existing.label : "")
    || actionName;
  clearPendingPreviewTimer();
  activePreviewAction.value = {
    name: actionName,
    label,
    trigger: "管理员手动预览",
  };
  pendingPreviewAction.value = null;
  previewActionError.value = "";
  previewActionTimeoutMessage.value = "";
}

function handlePreviewActionEnd(payload = {}) {
  if (!activePreviewAction.value) return;
  if (!payload.action || activePreviewAction.value.name === payload.action) {
    activePreviewAction.value = null;
  }
}

function handlePreviewActionError(payload = {}) {
  const pending = pendingPreviewAction.value;
  const active = activePreviewAction.value;
  const failedActionName = payload.action || pending?.name || previewAction.value;
  if (!failedActionName) return;
  const matchesPending = Boolean(pending && pending.name === failedActionName);
  const matchesActive = Boolean(active && active.name === failedActionName);
  if (pending || active) {
    // 旧动作的迟到错误事件与当前请求/播放无关，直接忽略。
    if (!matchesPending && !matchesActive) return;
  } else if (previewAction.value !== failedActionName) {
    return;
  }
  const label = previewActionLabelMap[failedActionName]
    || (pending?.name === failedActionName ? pending.label : "")
    || (active?.name === failedActionName ? active.label : "")
    || failedActionName;
  const detail = payload.error?.message
    || (typeof payload.error === "string" ? payload.error : "");
  if (matchesPending) {
    clearPendingPreviewTimer();
    pendingPreviewAction.value = null;
  }
  // 只有失败的正是当前播放动作时才清除 activePreviewAction。
  if (matchesActive) {
    activePreviewAction.value = null;
  }
  if (previewAction.value === failedActionName) previewAction.value = "";
  previewActionTimeoutMessage.value = "";
  previewActionError.value = `「${label}」预览失败${detail ? `：${detail}` : "，请检查动作文件或稍后重试"}`;
  ElMessage.error(previewActionError.value);
}

async function handleVoicePreview() {
  if (voicePreviewLoading.value) return;
  stopVoicePreview();
  const requestToken = voicePreviewRequestToken;
  const requestedVoiceLabel = voiceLabel.value;
  voicePreviewLoading.value = true;
  try {
    const result = await previewAvatarVoice(
      voiceType.value,
      "您好，欢迎来到本景区，我将为您提供智慧导览服务。",
    );
    if (requestToken !== voicePreviewRequestToken) return;
    const audio = new Audio(`data:${result.audio_mime_type || "audio/mpeg"};base64,${result.base64_audio}`);
    previewAudio = audio;
    audio.onended = () => {
      if (previewAudio !== audio) return;
      previewAudio = null;
      voicePreviewPlaying.value = false;
      voicePreviewResult.value = null;
    };
    audio.onerror = () => {
      if (previewAudio !== audio) return;
      previewAudio = null;
      voicePreviewPlaying.value = false;
      voicePreviewResult.value = null;
      ElMessage.error("音色试听播放失败，请检查浏览器音频输出");
    };
    await audio.play();
    if (requestToken !== voicePreviewRequestToken || previewAudio !== audio) {
      audio.pause();
      return;
    }
    voicePreviewPlaying.value = true;
    voicePreviewResult.value = {
      voiceLabel: requestedVoiceLabel,
      providerVoice: result.provider_voice || "音色未返回",
    };
    ElMessage.success(`正在播放真实音色：${result.provider_voice}`);
  } catch (error) {
    if (requestToken !== voicePreviewRequestToken) return;
    if (previewAudio) {
      const failedAudio = previewAudio;
      previewAudio = null;
      failedAudio.onended = null;
      failedAudio.onerror = null;
      failedAudio.pause();
    }
    voicePreviewPlaying.value = false;
    voicePreviewResult.value = null;
    ElMessage.error(error?.response?.data?.detail || error?.message || "音色试听失败，请检查 TTS 服务配置");
  } finally {
    if (requestToken === voicePreviewRequestToken) {
      voicePreviewLoading.value = false;
    }
  }
}

async function loadAvatarConfigs() {
  const configs = await fetchAvatarConfigs();
  presetToConfigId.value = {};
  configs.forEach((cfg) => {
    const preset = normalizeAvatarPresetFromModelPath(cfg.model_path);
    presetToConfigId.value[preset] = cfg.id;
    if (cfg.is_active) {
      selectedPreset.value = preset;
      voiceType.value = normalizeAvatarVoiceType(cfg.voice_type, DEFAULT_AVATAR_VOICE);
    }
  });
}

async function loadPageData() {
  pageLoading.value = true;
  try {
    await loadAvatarConfigs();
    initialized.value = true;
    lastUpdatedAt.value = formatNow();
  } catch (error) {
    ElMessage.error(`配置读取失败：${error?.response?.data?.detail || error.message || "请检查后端服务"}`);
  } finally {
    pageLoading.value = false;
  }
}

async function handleSave() {
  if (saving.value) return;
  saving.value = true;

  const targetConfigId = presetToConfigId.value[selectedPreset.value];
  if (!targetConfigId) {
    saving.value = false;
    ElMessage.warning("当前选中的形象在后端无对应配置记录");
    return;
  }

  try {
    await saveAvatarConfig(targetConfigId);
  } catch (error) {
    saving.value = false;
    ElMessage.error(`形象激活失败：${error?.response?.data?.detail || error.message || "请检查后端服务"}`);
    return;
  }

  try {
    const updated = await updateAvatarConfig(targetConfigId, voiceType.value);
    voiceType.value = normalizeAvatarVoiceType(updated.voice_type, DEFAULT_AVATAR_VOICE);
  } catch (error) {
    saving.value = false;
    ElMessage.warning(`形象已激活，但音色保存失败：${error?.response?.data?.detail || error.message}`);
    return;
  }

  localStorage.setItem(STORAGE_KEY, JSON.stringify({
    speechRate: speechRate.value,
    volume: volume.value,
  }));

  saving.value = false;
  lastUpdatedAt.value = formatNow();
  ElMessage.success("数字人配置已保存并同步到游客端");
}

function handleReset() {
  selectedPreset.value = DEFAULT_AVATAR_PRESET;
  voiceType.value = DEFAULT_AVATAR_VOICE;
  speechRate.value = 100;
  volume.value = 80;
  previewError.value = false;
  previewSpeaking.value = false;
  resetActionPreviewState();
  stopVoicePreview();
  localStorage.setItem(STORAGE_KEY, JSON.stringify({ speechRate: 100, volume: 80 }));
  ElMessage.info("已恢复默认配置");
}

watch(selectedPreset, () => {
  previewError.value = false;
  previewSpeaking.value = false;
  resetActionPreviewState();
  stopVoicePreview();
});

onMounted(() => {
  loadPageData();
});

onBeforeUnmount(() => {
  resetActionPreviewState();
  stopVoicePreview();
});
</script>

<style scoped>
.avatar-admin-layout {
  display: grid;
  gap: 12px;
}

.avatar-hero {
  position: relative;
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 12px;
  overflow: hidden;
  padding: 20px 24px;
  background: linear-gradient(155deg, #241d16 0%, #2e2620 50%, #3a3028 100%);
  border: 1px solid #342d26;
  color: #fff7eb;
}

.avatar-hero > * {
  position: relative;
  z-index: 1;
}

.avatar-hero h2 {
  margin: 8px 0 6px;
  font-size: clamp(22px, 3vw, 30px);
  font-weight: 600;
}

.avatar-hero p {
  max-width: 760px;
  margin: 0;
  color: rgba(255, 247, 235, 0.56);
  line-height: 1.68;
}

.hero-actions {
  display: flex;
  align-items: center;
  gap: 12px;
}

.hero-updated {
  color: rgba(255, 255, 255, 0.72);
  font-size: 12px;
}

.stat-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}

.stat-card {
  display: grid;
  gap: 8px;
  padding: 12px 14px;
  border: 1px solid #d4c8b8;
  border-radius: 0;
  background: #fffaf2;
  box-shadow: none;
}

.stat-value {
  color: #0f172a;
  font-size: clamp(28px, 3.6vw, 36px);
  line-height: 1.1;
}

.stat-label {
  color: #475569;
  font-size: 13px;
}

.stat-note {
  margin: 0;
  color: #64748b;
  font-size: 12px;
  line-height: 1.62;
}

.avatar-workbench {
  padding: 22px;
}

.section-heading,
.block-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 8px;
}

.section-heading h3 {
  margin: 5px 0 4px;
  color: #0f172a;
  font-size: 17px;
}

.section-heading p,
.block-head small {
  margin: 0;
  color: #64748b;
  font-size: 12px;
  line-height: 1.58;
}

.workbench-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(320px, 0.9fr);
  gap: 8px;
  margin-top: 18px;
}

.workbench-left,
.workbench-right {
  display: grid;
  gap: 8px;
}

.sub-block {
  padding: 16px;
  border: 1px solid #d4c8b8;
  border-radius: 0;
  background: #f0e9dc;
}

.block-head strong {
  color: #20352a;
  font-size: 15px;
}

.model-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
  margin-top: 14px;
}

.model-card {
  display: grid;
  gap: 10px;
  padding: 15px;
  border: 1px solid #d4c8b8;
  border-radius: 0;
  background: rgba(255, 255, 255, 0.92);
  cursor: pointer;
  transition: border-color 160ms ease, transform 160ms ease;
}

.model-card:hover {
  transform: translateY(-2px);
  border-color: rgba(15, 118, 110, 0.28);
}

.model-card.active {
  border-color: #0f766e;
  background: #f0fdfa;
}

.model-preview {
  position: relative;
  width: 72px;
  height: 72px;
  margin: 0 auto;
}

.model-placeholder {
  width: 100%;
  height: 100%;
  border-radius: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 28px;
  font-weight: 700;
  color: #fff;
}

.preview-monk { background: linear-gradient(135deg, #8b4513, #a06a2c); }
.preview-hanfu { background: linear-gradient(135deg, #7daa92, #4f6b63); }
.preview-modern { background: linear-gradient(135deg, #243447, #2f7f79); }

.model-check {
  position: absolute;
  top: -4px;
  right: -4px;
  width: 22px;
  height: 22px;
  border-radius: 50%;
  background: #0f766e;
  color: #fff;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 13px;
}

.model-info {
  text-align: center;
}

.model-info strong {
  display: block;
  font-size: 14px;
}

.model-info small {
  display: block;
  margin-top: 4px;
  color: #6c757d;
  font-size: 12px;
  line-height: 1.5;
}

.voice-form {
  margin-top: 14px;
}

.voice-form :deep(.el-form-item:first-child .el-form-item__content) {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 8px;
}

.voice-provider-note {
  grid-column: 1 / -1;
  display: flex;
  flex-wrap: wrap;
  gap: 6px 10px;
  color: #64748b;
  font-size: 12px;
  line-height: 1.5;
}

.voice-provider-note code {
  color: #0f766e;
  font-weight: 700;
}

.voice-preview-status {
  grid-column: 1 / -1;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 8px;
  padding: 8px 10px;
  border: 1px solid #a7d8cb;
  background: #eefaf5;
  color: #1f4d42;
  font-size: 12px;
  line-height: 1.5;
}

.voice-preview-status strong {
  color: #0f766e;
  font-size: 12px;
}

.voice-preview-status small {
  flex-basis: 100%;
  color: #5b726b;
  font-size: 11px;
  line-height: 1.5;
}

.preview-block {
  height: 100%;
}

.preview-area {
  display: grid;
  gap: 14px;
  margin-top: 14px;
}

.preview-canvas-wrapper {
  position: relative;
  width: 100%;
  height: 520px;
  border: 1px solid #d4c8b8;
  border-radius: 0;
  overflow: hidden;
  background: #f8f9fa;
}

.preview-error-overlay {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  background: rgba(255, 255, 255, 0.9);
  color: #dc2626;
  font-size: 14px;
  font-weight: 600;
  z-index: 2;
}

.preview-status-card {
  display: grid;
  gap: 10px;
  padding: 12px;
  border: 1px solid #d4c8b8;
  background: #fffaf2;
}

.preview-status-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
}

.preview-status-head strong {
  color: #20352a;
  font-size: 13px;
}

.preview-status-badge {
  display: inline-flex;
  align-items: center;
  padding: 3px 9px;
  border: 1px solid #cbd5e1;
  background: #f8fafc;
  color: #475569;
  font-size: 12px;
  font-weight: 600;
  line-height: 1.4;
}

.preview-status-badge.is-active {
  border-color: #0f766e;
  background: #e6f6f2;
  color: #0f766e;
}

.preview-status-badge.is-pending {
  border-color: #c99b52;
  background: #fdf3e1;
  color: #8a5a16;
}

.preview-status-badge.is-danger {
  border-color: #e5a3a3;
  background: #fef2f2;
  color: #b91c1c;
}

.preview-status-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px 12px;
  margin: 0;
}

.preview-status-grid > div {
  display: grid;
  gap: 2px;
  min-width: 0;
}

.preview-status-grid dt {
  color: #8290a0;
  font-size: 11px;
  font-weight: 600;
}

.preview-status-grid dd {
  margin: 0;
  color: #273449;
  font-size: 12px;
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.preview-status-error,
.preview-status-pending,
.preview-status-note {
  margin: 0;
  font-size: 11px;
  line-height: 1.55;
}

.preview-status-error {
  color: #b91c1c;
}

.preview-status-pending {
  color: #8a5a16;
}

.preview-status-note {
  color: #6b7788;
}

.preview-controls {
  display: grid;
  gap: 12px;
}

.preview-control-row {
  display: flex;
  align-items: flex-start;
  flex-wrap: wrap;
  gap: 10px;
}

.preview-control-row > span {
  width: 38px;
  padding-top: 7px;
  color: #64748b;
  font-size: 12px;
  font-weight: 700;
}

.preview-option-group,
.preview-action-grid {
  display: flex;
  flex: 1 1 240px;
  flex-wrap: wrap;
  gap: 8px;
  min-width: 0;
}

.preview-option-group :deep(.el-button + .el-button),
.preview-action-grid :deep(.el-button + .el-button) {
  margin-left: 0;
}

.workbench-actions {
  display: flex;
  gap: 12px;
}

@media (max-width: 1280px) {
  .workbench-grid {
    grid-template-columns: 1fr;
  }

  .stat-grid {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 760px) {
  .avatar-hero,
  .hero-actions,
  .workbench-actions {
    flex-direction: column;
    align-items: flex-start;
  }

  .model-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .avatar-workbench {
    padding: 14px;
  }

  .sub-block {
    padding: 12px;
  }

  .preview-canvas-wrapper {
    height: 400px;
  }

  .preview-status-grid {
    grid-template-columns: 1fr;
  }

  .preview-control-row > span {
    width: 100%;
    padding-top: 0;
  }

  .preview-option-group,
  .preview-action-grid {
    flex-basis: 100%;
  }

  .voice-form :deep(.el-form-item:first-child .el-form-item__content) {
    grid-template-columns: 1fr;
  }

  .voice-preview-btn {
    width: 100%;
    margin-left: 0;
  }

  .workbench-actions :deep(.el-button + .el-button) {
    margin-left: 0;
  }
}

@media (max-width: 480px) {
  .preview-canvas-wrapper {
    height: 340px;
  }

  .preview-action-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .preview-action-btn {
    width: 100%;
  }
}
</style>
