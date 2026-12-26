<template>
  <section class="avatar-admin-layout">
    <header class="panel-card avatar-hero">
      <div>
        <h2>数字人配置</h2>
        <p>{{ licensedBuild ? "只读查看服务端角色和音色；分发版使用独立的原创二维替身。" : "统一维护游客端导览形象与语音表现，让数字人页面既能讲得清楚，也能展示得更有景区气质。" }}</p>
      </div>
      <div class="hero-actions">
        <span v-if="lastUpdatedAt" class="hero-updated">更新于 {{ lastUpdatedAt }}</span>
        <el-button :loading="pageLoading" @click="loadPageData">刷新配置</el-button>
      </div>
    </header>

    <div :class="['stat-grid', { 'licensed-summary': licensedBuild }]" v-loading="pageLoading && !initialized">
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

    <article v-if="licensedBuild" class="panel-card avatar-workbench licensed-preview">
      <div class="licensed-preview-portrait"><AvatarDisplay state="idle" /></div>
      <div>
        <h3>分发版形象预览</h3>
        <p>这里展示的是随分发包提供的原创二维形象。游客端称呼可在「页面与素材」核对，回答语音沿用服务端配置。</p>
        <p>本页可刷新查看配置，角色绑定和音色设置由服务端管理。</p>
      </div>
    </article>

    <article v-else class="panel-card avatar-workbench">
      <div class="section-heading">
        <div>
          <h3>数字人工作台</h3>
          <p>调整游客端当前使用的形象、语音音色和演示状态，保存后可应用到导览页。</p>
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
                <el-select v-if="!licensedBuild" v-model="voiceType" placeholder="选择音色">
                  <el-option label="温柔女声 · 龙婉" value="gentle-female" />
                  <el-option label="知性女声 · 龙小夏" value="calm-female" />
                  <el-option label="沉稳男声 · 龙三叔" value="deep-male" />
                  <el-option label="活泼女声 · 龙安亲" value="lively-female" />
                </el-select>
                <el-button v-if="!licensedBuild" class="voice-preview-btn" :loading="voicePreviewLoading" @click="handleVoicePreview">试听真实音色</el-button>
                <div class="voice-provider-note">
                  {{ licensedBuild ? "分发包不支持服务端角色绑定编辑；游客对话继续使用现有服务配置。" : `实际百炼音色：${selectedVoiceOption.providerVoice} ${selectedVoiceOption.description}` }}
                </div>
              </el-form-item>
              <el-divider v-if="!licensedBuild" content-position="left">
                <span style="font-size:12px;color:#6c757d">以下为本机演示偏好，不影响游客端</span>
              </el-divider>
              <el-form-item v-if="!licensedBuild" label="语速">
                <el-slider v-model="speechRate" :min="80" :max="150" :step="5" show-input />
              </el-form-item>
              <el-form-item v-if="!licensedBuild" label="音量">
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
                <div v-if="previewError && !licensedBuild" class="preview-error-overlay">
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
                />
              </div>
              <div class="preview-controls">
              <div v-if="!licensedBuild" class="preview-control-row">
                  <span>表情</span>
                  <el-button-group>
                    <el-button @click="setPreviewExpression('happy')" :type="previewEmotion === 'happy' ? 'primary' : 'default'">亲切微笑</el-button>
                    <el-button @click="setPreviewExpression('relaxed')" :type="previewEmotion === 'relaxed' ? 'primary' : 'default'">专注聆听</el-button>
                    <el-button @click="setPreviewExpression('apology')" :type="previewEmotion === 'apology' ? 'primary' : 'default'">安抚歉意</el-button>
                  </el-button-group>
                </div>
                <div v-if="!licensedBuild" class="preview-control-row">
                  <span>动作</span>
                  <el-button-group>
                    <el-button @click="playPreviewAction('think')">思考</el-button>
                    <el-button @click="playPreviewAction('narrate_emphasis')">讲解强调</el-button>
                    <el-button @click="playPreviewAction('greet_wave_soft')">轻挥手</el-button>
                    <el-button @click="playPreviewAction('greet_bow')">微鞠躬</el-button>
                    <el-button v-if="selectedPreset === 'monk'" @click="playPreviewAction('ningling_cupped_greeting')">宁灵拱手</el-button>
                    <el-button v-if="selectedPreset === 'monk'" @click="playPreviewAction('ningling_wave_draft')">宁灵问候</el-button>
                    <el-button v-if="selectedPreset === 'hanfu'" @click="playPreviewAction('qinglan_cupped_greeting')">清岚拱手</el-button>
                    <el-button v-if="selectedPreset === 'hanfu'" @click="playPreviewAction('qinglan_salute_greeting')">清岚问候</el-button>
                    <el-button v-if="selectedPreset === 'hanfu'" @click="playPreviewAction('qinglan_bow_farewell')">清岚告别</el-button>
                    <el-button v-if="selectedPreset === 'hanfu'" @click="playPreviewAction('qinglan_exhibit_draft')">清岚单手引景</el-button>
                    <el-button v-if="selectedPreset === 'monk'" @click="playPreviewAction('ningling_farewell_wave_candidate')">告别</el-button>
                    <el-button @click="playPreviewAction('applaud')">热烈鼓掌</el-button>
                    <template v-if="selectedPreset === 'modern' || selectedPreset === 'monk'">
                      <el-button @click="playPreviewAction((selectedPreset === 'modern' ? 'jingxing_' : 'ningling_') + 'exhibit_draft')">单手引景</el-button>
                      <el-button @click="playPreviewAction((selectedPreset === 'modern' ? 'jingxing_' : 'ningling_') + 'remind_draft')">温和提醒</el-button>
                    </template>
                    <template v-if="selectedPreset === 'modern'">
                      <el-button
                        v-for="trial in [
                          ['cupped_greeting', '拱手'],
                          ['wave_draft', '问候'], ['farewell_wave_candidate', '告别']
                        ]"
                        :key="trial[0]"
                        @click="playPreviewAction('jingxing_' + trial[0])"
                      >{{ trial[1] }}</el-button>
                    </template>
                  </el-button-group>
                </div>
                <el-button-group v-if="false">
                  <el-button
                    @click="previewEmotion = 'neutral'; previewSpeaking = false"
                    :type="previewEmotion === 'neutral' && !previewSpeaking ? 'primary' : 'default'"
                  >
                    空闲
                  </el-button>
                  <el-button
                    @click="previewEmotion = 'happy'; previewSpeaking = true; previewReactionToken += 1"
                    :type="previewEmotion === 'happy' ? 'primary' : 'default'"
                  >
                    微笑
                  </el-button>
                  <el-button
                    @click="previewEmotion = 'apology'; previewSpeaking = false; previewReactionToken += 1"
                    :type="previewEmotion === 'apology' ? 'primary' : 'default'"
                  >
                    致歉
                  </el-button>
                </el-button-group>
                <el-button v-if="false" @click="previewSpeaking = !previewSpeaking" :type="previewSpeaking ? 'warning' : 'default'">
                  {{ previewSpeaking ? "停止说话" : "模拟说话" }}
                </el-button>
                <el-button v-if="!licensedBuild" @click="previewSpeaking = !previewSpeaking" :type="previewSpeaking ? 'warning' : 'default'">
                  {{ previewSpeaking ? "停止口型预览" : "预览讲解口型" }}
                </el-button>
              </div>
            </div>
          </div>

          <div class="workbench-actions">
            <template v-if="!licensedBuild">
              <el-button type="primary" size="large" :loading="saving" @click="handleSave">保存数字人配置</el-button>
              <el-button size="large" :disabled="saving" @click="handleReset">恢复默认</el-button>
            </template>
          </div>
        </div>
      </div>
    </article>
  </section>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import { ElMessage } from "element-plus";

import ThreeAvatar from "../../components/ThreeAvatar.vue";
import AvatarDisplay from "../../components/AvatarDisplay.vue";
const licensedBuild = import.meta.env.VITE_PUBLIC_BUILD_MODE !== "internal";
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

const modelList = [
  { key: "monk", label: "宁灵", description: "庄重安定 · 国风文化讲解", cssClass: "monk" },
  { key: "hanfu", label: "清岚", description: "雅致温润 · 文化叙事导览", cssClass: "hanfu" },
  { key: "modern", label: "景行", description: "亲切利落 · 现代智能导览", cssClass: "modern" },
];

const voiceOptions = [
  { value: "gentle-female", label: "温柔女声 · 龙婉", providerVoice: "longwan_v3", description: "温暖亲切，适合欢迎与陪伴导览" },
  { value: "calm-female", label: "知性女声 · 龙小夏", providerVoice: "longxiaoxia_v3", description: "清晰沉静，适合文化知识讲解" },
  { value: "deep-male", label: "沉稳男声 · 龙三叔", providerVoice: "longsanshu_v3", description: "稳重厚实，适合历史文化讲解" },
  { value: "lively-female", label: "活泼女声 · 龙安琴", providerVoice: "longanqin_v3", description: "明快活泼，适合亲子互动场景" },
];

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
const hasActiveConfig = ref(false);
const pageLoading = ref(false);
const saving = ref(false);
const lastUpdatedAt = ref("");
const presetToConfigId = ref({});
const previewEmotion = ref("neutral");
const previewSpeaking = ref(false);
const previewReactionToken = ref(0);
const previewAction = ref("");
const previewActionKey = ref(0);
const previewError = ref(false);
const voicePreviewLoading = ref(false);
let previewAudio = null;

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

const summaryCards = computed(() => [
  {
    key: "avatar",
    kicker: "",
    value: licensedBuild && !hasActiveConfig.value ? "未读取到启用角色" : currentAvatarLabel.value,
    label: licensedBuild ? "服务端已保存角色" : "当前数字人形象",
    note: licensedBuild ? "分发版不展示该角色模型，使用原创二维替身。" : "决定游客端的第一人物印象与讲解气质。",
    accent: "#0f766e",
    soft: "#dcf7f1",
  },
  {
    key: "voice",
    kicker: "",
    value: licensedBuild && !hasActiveConfig.value ? "未读取到启用音色" : voiceLabel.value,
    label: licensedBuild ? "服务端已保存音色" : "当前语音音色",
    note: licensedBuild ? "游客对话沿用现有服务配置。" : "会直接影响游客端回答播放时的服务感。",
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

function selectModel(key) {
  if (licensedBuild) return;
  if (licensedBuild) return;
  selectedPreset.value = key;
  previewError.value = false;
}

function handlePreviewError(err) {
  previewError.value = true;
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
  previewAction.value = action;
  previewActionKey.value += 1;
}

async function handleVoicePreview() {
  if (voicePreviewLoading.value) return;
  voicePreviewLoading.value = true;
  previewAudio?.pause();
  previewAudio = null;
  try {
    const result = await previewAvatarVoice(
      voiceType.value,
      "您好，欢迎来到本景区，我将为您提供智慧导览服务。",
    );
    previewAudio = new Audio(`data:${result.audio_mime_type || "audio/mpeg"};base64,${result.base64_audio}`);
    await previewAudio.play();
    ElMessage.success(`正在播放真实音色：${result.provider_voice}`);
  } catch (error) {
    ElMessage.error(error?.response?.data?.detail || error?.message || "音色试听失败，请检查 TTS 服务配置");
  } finally {
    voicePreviewLoading.value = false;
  }
}

async function loadAvatarConfigs() {
  const configs = await fetchAvatarConfigs();
  hasActiveConfig.value = configs.some((cfg) => cfg.is_active);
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
  if (licensedBuild) return;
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
  if (licensedBuild) return;
  selectedPreset.value = DEFAULT_AVATAR_PRESET;
  voiceType.value = DEFAULT_AVATAR_VOICE;
  speechRate.value = 100;
  volume.value = 80;
  localStorage.setItem(STORAGE_KEY, JSON.stringify({ speechRate: 100, volume: 80 }));
  ElMessage.info("已恢复默认配置");
}

onMounted(() => {
  loadPageData();
});

onBeforeUnmount(() => {
  previewAudio?.pause();
  previewAudio = null;
});
</script>

<style scoped>
.licensed-preview {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 24px;
}

.licensed-preview h3 {
  margin: 0 0 8px;
  color: #163329;
  font-family: "Folio XiaoWei", "Songti SC", "STSong", serif;
  font-weight: 400;
}

.licensed-preview p {
  margin: 0 0 8px;
  color: #4f6158;
  line-height: 1.6;
}

.licensed-preview p:last-child {
  margin-bottom: 0;
}

.licensed-preview-portrait {
  display: grid;
  place-items: center;
  width: 156px;
  min-height: 128px;
  border: 1px solid #ddd5c3;
  border-radius: 4px;
  background: #f4f0e6;
}

.avatar-admin-layout {
  display: grid;
  gap: 16px;
}

.avatar-hero {
  position: relative;
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 16px;
  overflow: hidden;
  padding: 24px;
  background: linear-gradient(145deg, #132a22 0%, #1c3d31 58%, #254f40 100%);
  border: 1px solid #2b5546;
  border-top: 2px solid #cfa562;
  border-radius: 4px;
  color: #f8f4ea;
}

.avatar-hero > * {
  position: relative;
  z-index: 1;
}

.avatar-hero h2 {
  margin: 8px 0;
  font-family: "Folio XiaoWei", "Songti SC", "STSong", serif;
  font-size: clamp(22px, 3vw, 28px);
  font-weight: 400;
  line-height: 1.2;
  letter-spacing: 0.06em;
}

.avatar-hero p {
  max-width: 760px;
  margin: 0;
  color: rgba(248, 244, 234, 0.76);
  line-height: 1.6;
}

.hero-actions {
  display: flex;
  align-items: center;
  gap: 12px;
}

.hero-updated {
  color: rgba(248, 244, 234, 0.72);
  font-size: 12px;
}

.stat-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}

.stat-card {
  display: grid;
  gap: 8px;
  padding: 16px;
  border: 1px solid #ddd5c3;
  border-radius: 4px;
  background: #fcfaf4;
  box-shadow: none;
}

.stat-value {
  color: #163329;
  font-size: clamp(24px, 3vw, 32px);
  line-height: 1.15;
  font-variant-numeric: tabular-nums;
}

.stat-label {
  color: #3d4f46;
  font-size: 13px;
  font-weight: 600;
}

.stat-note {
  margin: 0;
  color: #5d6c64;
  font-size: 12px;
  line-height: 1.55;
}

.avatar-workbench {
  padding: 24px;
}

.section-heading,
.block-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.section-heading h3 {
  margin: 4px 0 8px;
  color: #163329;
  font-family: "Folio XiaoWei", "Songti SC", "STSong", serif;
  font-size: 18px;
  font-weight: 400;
}

.section-heading p,
.block-head small {
  margin: 0;
  color: #5d6c64;
  font-size: 12px;
  line-height: 1.5;
}

.workbench-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(320px, 0.9fr);
  gap: 16px;
  margin-top: 16px;
}

.workbench-left,
.workbench-right {
  display: grid;
  gap: 16px;
}

.sub-block {
  padding: 16px;
  border: 1px solid #ddd5c3;
  border-radius: 4px;
  background: #f4f0e6;
}

.block-head strong {
  color: #163329;
  font-size: 15px;
}

.model-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 16px;
  margin-top: 16px;
}

.model-card {
  display: grid;
  gap: 8px;
  padding: 16px;
  border: 1px solid #ddd5c3;
  border-radius: 4px;
  background: #fcfaf4;
  cursor: pointer;
  transition: border-color 160ms ease, transform 160ms ease, background 160ms ease;
}

.model-card:hover {
  transform: translateY(-2px);
  border-color: #b58d4d;
}

.model-card.active {
  border-color: #163329;
  background: #eff5f1;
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
  border-radius: 4px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 28px;
  font-weight: 700;
  color: #fff;
}

.preview-monk { background: linear-gradient(135deg, #8b4513, #a06a2c); }
.preview-hanfu { background: linear-gradient(135deg, #5d8a75, #2f5446); }
.preview-modern { background: linear-gradient(135deg, #1b382f, #356958); }

.model-check {
  position: absolute;
  top: -4px;
  right: -4px;
  width: 22px;
  height: 22px;
  border-radius: 4px;
  background: #163329;
  color: #f8f4ea;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 12px;
}

.model-info {
  text-align: center;
}

.model-info strong {
  display: block;
  color: #163329;
  font-size: 14px;
}

.model-info small {
  display: block;
  margin-top: 4px;
  color: #5d6c64;
  font-size: 12px;
  line-height: 1.5;
}

.voice-form {
  margin-top: 16px;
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
  gap: 4px 12px;
  color: #5d6c64;
  font-size: 12px;
  line-height: 1.5;
}

.voice-provider-note code {
  color: #163329;
  font-weight: 700;
}

.preview-block {
  height: 100%;
}

.preview-area {
  display: grid;
  gap: 16px;
  margin-top: 16px;
}

.preview-canvas-wrapper {
  position: relative;
  width: 100%;
  height: 520px;
  border: 1px solid #ddd5c3;
  border-radius: 4px;
  overflow: hidden;
  background: #f9f6ef;
}

.preview-error-overlay {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  background: rgba(252, 250, 244, 0.92);
  color: #9b3325;
  font-size: 14px;
  font-weight: 600;
  z-index: 2;
}

.preview-controls {
  display: grid;
  gap: 12px;
}

.preview-control-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.preview-control-row > span {
  width: 40px;
  color: #5d6c64;
  font-size: 12px;
  font-weight: 600;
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
}
</style>
