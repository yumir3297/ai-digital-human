<template>
  <dialog ref="dialogRef" class="checkin-modal" aria-labelledby="checkin-title" @cancel.prevent="close" @click="handleBackdrop">
    <div class="checkin-modal-content">
      <button type="button" class="modal-close" aria-label="收起拍照打卡" @click="close">×</button>
      <h3 id="checkin-title">拍照打卡</h3>
      <p class="checkin-intro">生成一张带景区标语的本地打卡海报，可保存或分享。景点标签由你选择，不代表定位验证。</p>
      <div class="checkin-source-actions">
        <button type="button" :disabled="busy || cameraStarting" @click="openFilePicker">选择相册</button>
        <button v-if="cameraSupported" type="button" :disabled="busy || cameraStarting" @click="toggleCamera">{{ cameraActive ? "关闭摄像头" : "打开摄像头" }}</button>
      </div>
      <input ref="fileInputRef" type="file" accept="image/png,image/jpeg,image/webp" hidden @change="handleFileChange" />
      <div v-if="cameraActive" class="checkin-camera">
        <video :ref="bindVideo" playsinline muted autoplay></video>
        <button type="button" :disabled="busy" @click="captureFromCamera">拍照</button>
      </div>
      <p v-if="cameraError || error" class="checkin-error" role="alert">{{ cameraError || error }}</p>
      <template v-if="photoFile">
        <img v-if="photoUrl" class="checkin-photo-preview" :src="photoUrl" alt="待生成打卡海报的照片" />
        <label>打卡景点
          <select v-model="spotName">
            <option v-for="spot in spots" :key="spot.name" :value="spot.name">{{ spot.name }}</option>
          </select>
        </label>
        <label>留一句话（可选）
          <input v-model="note" maxlength="30" placeholder="今天的灵山很特别" />
        </label>
        <button type="button" class="checkin-primary" :disabled="busy" @click="generate">{{ busy ? "正在生成…" : cardFile ? "重新生成海报" : "生成打卡海报" }}</button>
      </template>
      <template v-if="cardUrl">
        <img class="checkin-card-preview" :src="cardUrl" alt="灵山打卡海报预览" />
        <div class="checkin-result-actions">
          <button type="button" :disabled="busy" @click="share">分享</button>
          <button type="button" :disabled="busy" @click="download">保存图片</button>
          <button type="button" :disabled="busy" @click="resetPhoto">重新拍摄</button>
        </div>
        <p v-if="status" class="checkin-status" role="status">{{ status }}</p>
      </template>
    </div>
  </dialog>
</template>

<script setup>
import { onBeforeUnmount, ref, watch } from "vue";
import { useCamera } from "../composables/useCamera";
import { createCheckinCard } from "../utils/checkinCard";
import { downloadFile, shareImageFile } from "../utils/shareFile";

const props = defineProps({
  brandName: { type: String, default: "灵山数字人导游" },
  guideName: { type: String, default: "" },
  spots: { type: Array, default: () => [{ name: "灵山胜境" }] },
});
const dialogRef = ref(null);
const fileInputRef = ref(null);
const photoFile = ref(null);
const photoUrl = ref("");
const cardFile = ref(null);
const cardUrl = ref("");
const spotName = ref("");
const note = ref("");
const busy = ref(false);
const error = ref("");
const status = ref("");
let generation = 0;
const { isSupported: cameraSupported, isActive: cameraActive, isStarting: cameraStarting, error: cameraError, bindVideo, start: startCamera, stop: stopCamera, capture: capturePhoto } = useCamera();

watch([spotName, note], () => {
  generation += 1;
  if (cardUrl.value) URL.revokeObjectURL(cardUrl.value);
  cardUrl.value = "";
  cardFile.value = null;
  status.value = "";
}, { flush: "sync" });

function open() {
  spotName.value = props.spots[0]?.name || "灵山胜境";
  error.value = "";
  status.value = "";
  dialogRef.value?.showModal?.();
}

function close() {
  generation += 1;
  stopCamera();
  revokeUrls();
  photoFile.value = null;
  cardFile.value = null;
  note.value = "";
  status.value = "";
  dialogRef.value?.close?.();
}

function handleBackdrop(event) {
  if (event.target === dialogRef.value) close();
}

function openFilePicker() { fileInputRef.value?.click(); }

async function toggleCamera() {
  error.value = "";
  if (cameraActive.value) return stopCamera();
  await startCamera();
}

async function captureFromCamera() {
  if (!cameraActive.value || busy.value) return;
  const current = generation;
  const file = await capturePhoto();
  if (file && current === generation && dialogRef.value?.open) setPhoto(file);
}

function handleFileChange(event) {
  const file = event.target.files?.[0];
  event.target.value = "";
  if (file && dialogRef.value?.open) setPhoto(file);
}

function setPhoto(file) {
  error.value = "";
  status.value = "";
  if (!["image/jpeg", "image/png", "image/webp"].includes(file.type)) return (error.value = "请选择 JPEG、PNG 或 WebP 图片。");
  if (file.size > 5 * 1024 * 1024) return (error.value = "图片不能超过 5MB。");
  generation += 1;
  stopCamera();
  revokeUrls();
  cardFile.value = null;
  photoFile.value = file;
  photoUrl.value = URL.createObjectURL(file);
}

async function generate() {
  if (!photoFile.value || busy.value) return;
  busy.value = true;
  const current = generation;
  error.value = "";
  status.value = "";
  try {
    const file = await createCheckinCard(photoFile.value, { spotName: spotName.value, note: note.value, brandName: props.brandName, guideName: props.guideName });
    if (current !== generation || !dialogRef.value?.open) return;
    if (cardUrl.value) URL.revokeObjectURL(cardUrl.value);
    cardFile.value = file;
    cardUrl.value = URL.createObjectURL(file);
  } catch (caught) {
    if (current === generation) error.value = caught?.message || "海报生成失败，请重试。";
  } finally {
    busy.value = false;
  }
}

async function share() {
  if (!cardFile.value) return;
  const current = generation;
  const file = cardFile.value;
  const result = await shareImageFile(file, { title: `${spotName.value}打卡`, text: `分享一张照片，景点标签：${spotName.value}（由用户选择）。` });
  if (current !== generation || !dialogRef.value?.open || cardFile.value !== file) return;
  status.value = result.method === "cancelled" ? "已取消分享，海报仍保留在当前页面。" : result.ok ? (result.method === "download" ? "当前浏览器不支持图片分享，已尝试下载海报。" : "已完成系统分享操作；是否送达取决于所选应用。") : "分享暂不可用，可以点击“保存图片”。";
}

function download() {
  const result = downloadFile(cardFile.value, `${spotName.value || "灵山"}-打卡.jpg`);
  status.value = result.ok ? "已发起下载；如未保存，请长按海报图片。" : "当前浏览器无法直接保存，请长按海报图片保存。";
}

function resetPhoto() {
  generation += 1;
  revokeUrls();
  photoFile.value = null;
  cardFile.value = null;
  if (fileInputRef.value) fileInputRef.value.value = "";
  status.value = "";
}

function revokeUrls() {
  if (photoUrl.value) URL.revokeObjectURL(photoUrl.value);
  if (cardUrl.value) URL.revokeObjectURL(cardUrl.value);
  photoUrl.value = "";
  cardUrl.value = "";
}

defineExpose({ open, close });
onBeforeUnmount(() => { generation += 1; stopCamera(); revokeUrls(); });
</script>

<style scoped>
.checkin-modal { width:min(560px,calc(100vw - 32px)); max-height:calc(100dvh - 48px); padding:0; border:1px solid #ffffff24; border-radius:18px; color:var(--guide-ink); background:#0d1a14f7; box-shadow:0 24px 64px #00000073; overflow-y:auto; }
.checkin-modal-content { position:relative; padding:24px; }
.checkin-modal h3 { margin:0 0 8px; font-size:20px; }
.checkin-intro { margin:0 0 16px; color:var(--guide-muted); font-size:13px; line-height:1.7; }
.modal-close { position:absolute; right:12px; top:12px; width:44px; height:44px; border:0; border-radius:50%; background:none; color:var(--guide-muted); font-size:26px; }
.checkin-source-actions,.checkin-result-actions { display:flex; flex-wrap:wrap; gap:8px; }
.checkin-modal button { min-height:40px; padding:8px 14px; border:1px solid var(--guide-line); border-radius:9px; background:#ffffff0f; color:var(--guide-ink); font-size:13px; }
.checkin-modal button:hover { background:#ffffff1c; }
.checkin-primary { width:100%; margin-top:12px; background:#2d6a4f !important; }
.checkin-camera { display:grid; gap:8px; justify-items:center; margin-top:12px; }
.checkin-camera video { width:100%; max-width:360px; border-radius:10px; background:#000; }
.checkin-photo-preview,.checkin-card-preview { display:block; width:100%; max-height:330px; object-fit:contain; margin:14px 0; border-radius:10px; background:#07120d; }
.checkin-card-preview { max-height:460px; }
.checkin-modal label { display:grid; gap:5px; margin-top:12px; font-size:13px; }
.checkin-modal select,.checkin-modal input { min-height:40px; box-sizing:border-box; padding:7px 9px; border:1px solid var(--guide-line); border-radius:8px; background:#ffffff0f; color:var(--guide-ink); }
.checkin-error { color:#ffb3a4; font-size:13px; }
.checkin-status { color:#b8d4bd; font-size:13px; }
</style>
