<template>
  <div
    class="three-wrapper"
    :data-avatar-preset="props.preset"
    :data-avatar-status="avatarStatus"
    :data-avatar-state="props.avatarState"
    :data-avatar-action="activeActionName"
  >
    <div v-if="loading" class="three-loading" role="status" aria-live="polite">数字人准备中...</div>
    <div v-if="error" class="three-error" role="alert">{{ error }}</div>
    <canvas ref="canvasRef" class="three-canvas" />
  </div>
</template>

<script setup>
import { onBeforeUnmount, onMounted, ref, watch } from "vue";
import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
// meshopt 解码器：压缩后的 VRM（EXT_meshopt_compression）加载必需。
import { MeshoptDecoder } from "three/examples/jsm/libs/meshopt_decoder.module.js";
import { VRMLoaderPlugin, VRMUtils } from "@pixiv/three-vrm";
import { VRMAnimationLoaderPlugin } from "@pixiv/three-vrm-animation";

import {
  buildAvatarByPreset,
  getAvatarModelUrl,
  getAvatarMouthProfile,
} from "./avatar-presets/index.js";
import { getAvatarMotionProfile, getAvatarStateMotion } from "./avatar-motion.js";
import {
  ACTION_BONE_MAP,
  MIXAMO_TO_VRM_BONES,
  getAvatarAction,
  getStateAction,
} from "./avatar-actions.js";
import {
  getAvatarActionExpressionTargets,
  getAvatarExpressionProfile,
  getAvatarExpressionTargets,
} from "./avatar-expression.js";
import { useAudioPlayer } from "../composables/useAudioPlayer";
import { createCourtyard } from "./courtyardScene.js";
import { addCourtyardLights, tuneCourtyardMaterials } from "./courtyardLighting.js";

const props = defineProps({
  preset: { type: String, default: "monk" },
  emotion: { type: String, default: "neutral" },
  isSpeaking: { type: Boolean, default: false },
  visemeTimeline: { type: Array, default: null },
  speechProgress: { type: Number, default: 0 },
  speechElapsedMs: { type: Number, default: 0 },
  speechDurationMs: { type: Number, default: 0 },
  speechSyncActive: { type: Boolean, default: false },
  waving: { type: Boolean, default: false },
  gesture: { type: String, default: "" },
  gestureKey: { type: Number, default: 0 },
  action: { type: String, default: "" },
  actionKey: { type: Number, default: 0 },
  cancelKey: { type: Number, default: 0 },
  deterministic: { type: Boolean, default: false },
  cameraOffsetY: { type: Number, default: 0 },
  avatarState: { type: String, default: "idle" },
  courtyard: { type: Boolean, default: false },
});
const emit = defineEmits(["loaded", "error", "action-start", "action-end", "action-error", "courtyard-error"]);

const audioPlayer = useAudioPlayer();

const canvasRef = ref(null);
const loading = ref(true);
const error = ref("");
const avatarStatus = ref("initializing");
const activeActionName = ref("");

let renderer, scene, camera;
let avatarParts = null;
let particles;
let originalStageGroup;
let courtyardStageGroup;
let disposeCourtyardScene = () => {};
let courtyardStageFailed = false;
let originalSceneFog;
let ownedAvatarDebug = null;
let lookAtTarget;
let animId;
let timer = new THREE.Timer();
let blinkTimer = 0;
let nextBlink = 2;
let blinkPhase = -1;
let avatarLoadToken = 0;
let resizeObserver;
let intersectionObserver;
let idleLoadHandle = null;
let pageVisible = true;
let avatarVisible = true;
let gestureWaveUntil = 0;
let activeAvatarAction = null;
let settleState = null;
let manualPose = null;
let pendingAvatarActionTimer = null;
let pendingAvatarAction = null;
let avatarActionRequestToken = 0;
let queuedExplicitAction = "";
let naturalMotionResumeTime = 0;
const avatarActionCooldowns = new Map();
const avatarActionClipPromises = new Map();
const lastStateAvatarActions = new Map();

const MAX_PIXEL_RATIO = 1.5;

const VRM_EMOTION_EXPRESSIONS = [
  "happy",
  "angry",
  "sad",
  "relaxed",
  "surprised",
  "neutral",
];


function normalizeLoadedAvatar(modelRoot) {
  const initialBox = new THREE.Box3().setFromObject(modelRoot);
  if (initialBox.isEmpty()) return;

  const size = new THREE.Vector3();
  initialBox.getSize(size);
  const safeHeight = Math.max(size.y, 0.001);
  const targetHeight = 3.9;
  const scale = targetHeight / safeHeight;
  modelRoot.scale.setScalar(scale);

  const scaledBox = new THREE.Box3().setFromObject(modelRoot);
  const center = new THREE.Vector3();
  scaledBox.getCenter(center);

  modelRoot.position.x -= center.x;
  modelRoot.position.z -= center.z;
  modelRoot.position.y += -scaledBox.min.y - 1.9;
}

function applyNaturalVrmPose(vrm) {
  const humanoid = vrm.humanoid;
  if (!humanoid) return;

  const leftUpperArm = humanoid.getNormalizedBoneNode("leftUpperArm");
  const rightUpperArm = humanoid.getNormalizedBoneNode("rightUpperArm");
  const leftLowerArm = humanoid.getNormalizedBoneNode("leftLowerArm");
  const rightLowerArm = humanoid.getNormalizedBoneNode("rightLowerArm");

  if (leftUpperArm) leftUpperArm.rotation.z = -1.18;
  if (rightUpperArm) rightUpperArm.rotation.z = 1.18;
  if (leftLowerArm) leftLowerArm.rotation.y = -0.08;
  if (rightLowerArm) rightLowerArm.rotation.y = 0.08;
}

function createVrmAvatarParts(vrm) {
  const group = new THREE.Group();
  const head = vrm.humanoid?.getNormalizedBoneNode("head") || null;

  normalizeLoadedAvatar(vrm.scene);
  applyNaturalVrmPose(vrm);
  group.add(vrm.scene);
  const motionBones = {
    rightUpperArm: vrm.humanoid?.getNormalizedBoneNode("rightUpperArm") || null,
    rightLowerArm: vrm.humanoid?.getNormalizedBoneNode("rightLowerArm") || null,
    rightHand: vrm.humanoid?.getNormalizedBoneNode("rightHand") || null,
  };

  const restPose = {};
  [
    "hips", "spine", "chest", "neck", "head",
    "leftShoulder", "leftUpperArm", "leftLowerArm", "leftHand",
    "rightShoulder", "rightUpperArm", "rightLowerArm", "rightHand",
  ].forEach((name) => {
    const bone = vrm.humanoid?.getNormalizedBoneNode(name);
    if (bone) restPose[name] = bone.rotation.clone();
  });

  if (vrm.lookAt && lookAtTarget) {
    vrm.lookAt.target = lookAtTarget;
  }

  return {
    group,
    head,
    motionBones,
    __avatarKind: "vrm",
    __vrm: vrm,
    __restPose: restPose,
  };
}

function buildFallbackAvatar(preset) {
  const parts = buildAvatarByPreset(preset);
  parts.__avatarKind = "procedural";
  return parts;
}

function setVrmExpression(parts, name, value) {
  parts?.__vrm?.expressionManager?.setValue(name, THREE.MathUtils.clamp(value, 0, 1));
}

function smoothstep(min, max, value) {
  const t = THREE.MathUtils.clamp((value - min) / (max - min || 1), 0, 1);
  return t * t * (3 - 2 * t);
}

const SPRING_MIN_DRAG = 0.28;
const SPRING_MAX_STIFFNESS = 0.7;
const springOriginals = new WeakMap();

function captureSpringDefaults(vrm) {
  const manager = vrm?.springBoneManager;
  if (!manager) return;
  manager.joints.forEach((joint) => {
    if (!joint.settings || springOriginals.has(joint)) return;
    springOriginals.set(joint, {
      dragForce: joint.settings.dragForce,
      stiffness: joint.settings.stiffness,
      gravityPower: joint.settings.gravityPower,
    });
  });
}

function applySpringDrag(vrm, value) {
  vrm?.springBoneManager?.joints.forEach((joint) => {
    if (joint.settings) joint.settings.dragForce = value;
  });
}

function tuneSpringBones(vrm) {
  // 该模型的袖子弹簧 dragForce=0、裙摆/袖口=0.05，叠加整体放大会持续抖动。
  vrm?.springBoneManager?.joints.forEach((joint) => {
    const settings = joint.settings;
    if (!settings) return;
    const drag = Number.isFinite(settings.dragForce) ? settings.dragForce : 0.4;
    settings.dragForce = Math.max(drag, SPRING_MIN_DRAG);
    if (Number.isFinite(settings.stiffness)) {
      settings.stiffness = Math.min(settings.stiffness, SPRING_MAX_STIFFNESS);
    }
  });
}

function exposeAvatarDebug(vrm) {
  if (typeof window === "undefined" || !import.meta.env.DEV) return;
  if (ownedAvatarDebug && window.__avatarDebug === ownedAvatarDebug) {
    delete window.__avatarDebug;
  }
  ownedAvatarDebug = {
    vrm,
    get joints() {
      return [...(vrm?.springBoneManager?.joints || [])];
    },
    setSpringDrag(value) {
      applySpringDrag(vrm, value);
    },
    requestAction(name) {
      return requestAvatarAction(name, { explicit: true });
    },
    cancelActions() {
      cancelAvatarActions({ clearQueue: true });
    },
    clearActionCooldowns() {
      avatarActionCooldowns.clear();
    },
    sampleAction(name, progress) {
      const definition = getAvatarAction(name);
      return definition?.keyframes
        ? interpolateActionKeys(definition.keyframes, progress, definition.clampOvershoot)
        : null;
    },
    setTestPose(pose) {
      manualPose = pose;
    },
    clearTestPose() {
      manualPose = null;
    },
    disableSpringBones() {
      vrm?.springBoneManager?.joints.forEach((joint) => {
        if (!joint.settings) return;
        joint.settings.stiffness = 0;
        joint.settings.gravityPower = 0;
        joint.settings.dragForce = 1;
      });
    },
    resetSpringBones() {
      vrm?.springBoneManager?.joints.forEach((joint) => {
        const original = springOriginals.get(joint);
        if (!original || !joint.settings) return;
        Object.assign(joint.settings, original);
      });
      tuneSpringBones(vrm);
    },
  };
  window.__avatarDebug = ownedAvatarDebug;
}

function clearOwnedAvatarDebug(vrm) {
  if (!ownedAvatarDebug || (vrm && ownedAvatarDebug.vrm !== vrm)) return;
  if (typeof window !== "undefined" && window.__avatarDebug === ownedAvatarDebug) {
    delete window.__avatarDebug;
  }
  ownedAvatarDebug = null;
}

function tuneVrmForCourtyard(vrm, enabled) {
  if (!vrm) return;
  // The avatar casts onto the paving; its MToon face keeps its softer shading.
  vrm.scene.traverse((object) => {
    if (!object.isMesh) return;
    object.castShadow = enabled;
  });
  tuneCourtyardMaterials(vrm, enabled);
}

function enhanceVrmMouthMaterial(vrm, preset) {  const profile = getAvatarMouthProfile(preset);
  const tint = new THREE.Color(profile.materialTint);
  const maxAnisotropy = renderer?.capabilities?.getMaxAnisotropy?.() || 1;

  vrm.scene.traverse((node) => {
    if (!node.isMesh) return;
    const materials = Array.isArray(node.material) ? node.material : [node.material];

    materials.filter(Boolean).forEach((material) => {
      if (!/face.?mouth|mouth|lip/i.test(material.name || "")) return;
      if (material.userData.avatarMouthEnhanced) return;

      material.userData.avatarMouthEnhanced = true;
      material.color?.multiply(tint);
      material.shadeColorFactor?.multiplyScalar(profile.shadeStrength);
      material.normalScale?.multiplyScalar(profile.normalStrength);
      material.alphaTest = Math.min(material.alphaTest || 0.5, profile.alphaCutoff);

      [material.map, material.normalMap, material.emissiveMap]
        .filter(Boolean)
        .forEach((texture) => {
          texture.anisotropy = Math.min(8, maxAnisotropy);
          texture.needsUpdate = true;
        });

      material.needsUpdate = true;
    });
  });
}

function applyVrmMouth(parts, open, form, deltaSeconds) {
  const profile = getAvatarMouthProfile(props.preset);
  const sourceOpen = THREE.MathUtils.clamp(
    (open - profile.deadZone) / (1 - profile.deadZone),
    0,
    1,
  );
  const targetOpen = Math.pow(sourceOpen, profile.openCurve) * profile.maxOpen;
  const targetForm = THREE.MathUtils.clamp(form, 0, 1);
  const response = 1 - Math.exp(-profile.response * Math.min(deltaSeconds, 0.1));
  const state = parts.__mouthState || { open: 0, sourceOpen: 0, form: targetForm };

  state.open = THREE.MathUtils.lerp(state.open, targetOpen, response);
  state.sourceOpen = THREE.MathUtils.lerp(state.sourceOpen, sourceOpen, response);
  state.form = THREE.MathUtils.lerp(state.form, targetForm, response);
  parts.__mouthState = state;

  // Separate Chinese vowels by lip roundness, then select a dominant aperture shape.
  const rounded = smoothstep(0.42, 0.62, state.form);
  const wide = 1 - rounded;
  const aa = smoothstep(0.45, 0.72, state.sourceOpen);
  const ee = 1 - smoothstep(0.16, 0.32, state.sourceOpen);
  const ih = Math.max(0, 1 - aa - ee);
  const oh = smoothstep(0.32, 0.62, state.sourceOpen);
  const ou = 1 - oh;
  const scale = profile.expressionScale;

  setVrmExpression(parts, "aa", state.open * wide * aa * scale.aa);
  setVrmExpression(parts, "ih", state.open * wide * ih * scale.ih);
  setVrmExpression(parts, "ee", state.open * wide * ee * scale.ee);
  setVrmExpression(parts, "oh", state.open * rounded * oh * scale.oh);
  setVrmExpression(parts, "ou", state.open * rounded * ou * scale.ou);
}

function setBlinkState(parts, value) {
  setVrmExpression(parts, "blink", value);
}

async function tryUpgradeAvatarToVrm(preset) {
  const currentToken = ++avatarLoadToken;
  const vrmUrl = getAvatarModelUrl(preset);
  if (!vrmUrl) {
    avatarStatus.value = "fallback";
    loading.value = false;
    return false;
  }

  avatarStatus.value = "loading-vrm";
  loading.value = true;
  error.value = "";

  try {
    const loader = new GLTFLoader();
    loader.setMeshoptDecoder(MeshoptDecoder);
    loader.register((parser) => new VRMLoaderPlugin(parser));
    // 中文文件名在部分内嵌浏览器里不会被 GLTFLoader 自动编码，显式编码
    // 后仍保持同一个资源路径，避免宁灵模型只在特定浏览器加载失败。
    const gltf = await loader.loadAsync(encodeURI(vrmUrl));
    if (!scene || currentToken !== avatarLoadToken) {
      disposeObject(gltf.scene);
      return false;
    }
    const vrm = gltf.userData.vrm;
    if (!vrm) {
      disposeObject(gltf.scene);
      throw new Error("文件中没有可用的 VRM 数据");
    }

    VRMUtils.rotateVRM0(vrm);
    VRMUtils.removeUnnecessaryVertices(vrm.scene);
    enhanceVrmMouthMaterial(vrm, preset);
    captureSpringDefaults(vrm);
    tuneSpringBones(vrm);
    exposeAvatarDebug(vrm);

    const vrmParts = createVrmAvatarParts(vrm);
    cacheAvatarDefaults(vrmParts);

    if (avatarParts?.group) {
      scene.remove(avatarParts.group);
      disposeAvatarParts(avatarParts);
    }

    avatarParts = vrmParts;
    if (courtyardStageGroup?.visible) tuneVrmForCourtyard(vrm, true);
    resetNaturalMotion();
    scene.add(avatarParts.group);
    vrm.scene.updateMatrixWorld(true);
    vrm.springBoneManager?.reset();
    updateEmotionExpressions(avatarParts, 1);
    vrm.update(0);
    avatarStatus.value = "vrm";
    loading.value = false;
    const queuedAction = queuedExplicitAction;
    queuedExplicitAction = "";
    if (queuedAction) requestAvatarAction(queuedAction.definition.name, queuedAction);
    else scheduleStateAvatarAction();
    emit("loaded", {
      preset,
      url: vrmUrl,
      kind: "vrm",
      expressions: Object.keys(vrm.expressionManager?.expressionMap || {}),
    });
    return true;
  } catch (loadError) {
    if (currentToken !== avatarLoadToken) return false;
    avatarStatus.value = "fallback";
    loading.value = false;
    // 程序化形象仍然在画布中可用；错误写入控制台供诊断，避免遮挡游客界面。
    error.value = "";
    console.warn(`[avatar] VRM 模型加载失败，已使用备用形象：${vrmUrl}`, loadError);
    emit("error", loadError);
    return false;
  }
}

function cancelScheduledVrmUpgrade() {
  if (idleLoadHandle === null) return;
  if ("cancelIdleCallback" in window) {
    window.cancelIdleCallback(idleLoadHandle);
  } else {
    window.clearTimeout(idleLoadHandle);
  }
  idleLoadHandle = null;
}

function scheduleVrmUpgrade(preset) {
  cancelScheduledVrmUpgrade();
  // 首屏必须立即尝试真实 VRM；空闲回调在部分内嵌浏览器里可能长期不执行，
  // 导致游客一直看到程序化降级形象。
  void tryUpgradeAvatarToVrm(preset);
}

function disposeObject(root) {
  if (root) VRMUtils.deepDispose(root);
}

function disposeAvatarParts(parts) {
  disposeObject(parts?.group);
}

function cachePartTransform(part) {
  if (!part) return;
  if (!part.userData.basePosition) part.userData.basePosition = part.position.clone();
  if (!part.userData.baseRotation) part.userData.baseRotation = part.rotation.clone();
  if (!part.userData.baseScale) part.userData.baseScale = part.scale.clone();
}

function cacheAvatarDefaults(parts) {
  if (!parts) return;
  [
    parts.head,
    parts.mouth,
    parts.leftEye,
    parts.rightEye,
    parts.leftPupil,
    parts.rightPupil,
    parts.leftBrow,
    parts.rightBrow,
    ...Object.values(parts.motionBones || {}),
  ].forEach(cachePartTransform);
}

function interpolateActionKeys(keyframes, progress, clampOvershoot = false) {
  if (!keyframes?.length) return {};
  if (progress <= keyframes[0].t) return { ...keyframes[0] };

  // 按通道收集关键帧，使用 Catmull-Rom / Hermite 插值。
  // 逐段 ease-in-out 会让速度在每个关键帧归零，动作看起来一顿一顿；
  // Catmull-Rom 保持速度连续，才能做出“甩出去再收回来”的流畅感。
  const channels = new Map();
  keyframes.forEach((frame) => {
    Object.entries(frame).forEach(([key, value]) => {
      if (key === "t" || typeof value !== "number") return;
      if (!channels.has(key)) channels.set(key, []);
      channels.get(key).push({ t: frame.t, v: value });
    });
  });

  const result = {};
  channels.forEach((points, key) => {
    if (points.length === 1) {
      result[key] = points[0].v;
      return;
    }
    let right = 0;
    while (right < points.length && points[right].t <= progress) right += 1;
    if (right === 0) {
      result[key] = points[0].v;
      return;
    }
    if (right >= points.length) {
      result[key] = points[points.length - 1].v;
      return;
    }

    const p1 = points[right - 1];
    const p2 = points[right];
    const p0 = points[right - 2] || p1;
    const p3 = points[right + 1] || p2;
    const dt = Math.max(p2.t - p1.t, 1e-6);
    const local = THREE.MathUtils.clamp((progress - p1.t) / dt, 0, 1);
    const m1 = ((p2.v - p0.v) / Math.max(p2.t - p0.t, 1e-6)) * dt;
    const m2 = ((p3.v - p1.v) / Math.max(p3.t - p1.t, 1e-6)) * dt;
    const t2 = local * local;
    const t3 = t2 * local;
    result[key] =
      (2 * t3 - 3 * t2 + 1) * p1.v +
      (t3 - 2 * t2 + local) * m1 +
      (-2 * t3 + 3 * t2) * p2.v +
      (t3 - t2) * m2;
    if (clampOvershoot) {
      const low = Math.min(p1.v, p2.v);
      const high = Math.max(p1.v, p2.v);
      result[key] = Math.min(high, Math.max(low, result[key]));
    }
  });
  return result;
}

function normalizeMixamoBoneName(trackName) {
  const objectName = String(trackName || "")
    .replace(/^.*\[/, "")
    .replace(/\].*$/, "")
    .split(/[|:/]/)
    .pop();
  return objectName?.replace(/^mixamorig/i, "") || "";
}

function getActionBone(parts, name) {
  return parts?.__vrm?.humanoid?.getNormalizedBoneNode(name) || null;
}

// Mixamo 走普通 GLTFLoader；.vrma 需注册官方 VRMAnimationLoaderPlugin 解析 VRMC_vrm_animation 扩展。
function createMotionLoader(kind) {
  const loader = new GLTFLoader();
  loader.setMeshoptDecoder(MeshoptDecoder);
  if (kind === "vrma") {
    loader.register((parser) => new VRMAnimationLoaderPlugin(parser));
  }
  return loader;
}

async function loadAvatarActionClip(definition) {
  if (avatarActionClipPromises.has(definition.name)) {
    return avatarActionClipPromises.get(definition.name);
  }

  const promise = createMotionLoader(definition.kind)
    .loadAsync(encodeURI(`/motions/${definition.file}`))
    .then((gltf) => {
      if (definition.kind === "vrma") {
        const vrma = gltf.userData.vrmAnimations?.[0];
        if (!vrma) throw new Error(`动作文件没有 VRM 动画：${definition.file}`);
        disposeObject(gltf.scene);
        return vrma;
      }
      const clip = gltf.animations?.[0];
      if (!clip) throw new Error(`动作文件没有动画轨道：${definition.file}`);
      disposeObject(gltf.scene);
      return clip;
    })
    .catch((loadError) => {
      avatarActionClipPromises.delete(definition.name);
      throw loadError;
    });

  avatarActionClipPromises.set(definition.name, promise);
  return promise;
}

function createMixamoSamples(parts, clip) {
  const samples = [];
  clip.tracks.forEach((track) => {
    const trackParts = track.name.split(".");
    const property = trackParts.pop();
    const mixamoName = normalizeMixamoBoneName(trackParts.join("."));
    const vrmName = MIXAMO_TO_VRM_BONES[mixamoName];
    const bone = vrmName ? getActionBone(parts, vrmName) : null;
    if (!bone) return;

    if (property === "quaternion") {
      samples.push({ bone, times: track.times, values: track.values });
      return;
    }
    if (property !== "rotation") return;

    const quaternionValues = new Float32Array(track.times.length * 4);
    const euler = new THREE.Euler();
    const quaternion = new THREE.Quaternion();
    for (let index = 0; index < track.times.length; index += 1) {
      const values = [
        track.values[index * 3],
        track.values[index * 3 + 1],
        track.values[index * 3 + 2],
      ];
      const usesDegrees = values.some((value) => Math.abs(value) > Math.PI * 2);
      euler.set(...values.map((value) => usesDegrees ? THREE.MathUtils.degToRad(value) : value));
      quaternion.setFromEuler(euler);
      quaternion.toArray(quaternionValues, index * 4);
    }
    samples.push({ bone, times: track.times, values: quaternionValues });
  });
  return samples;
}

// .vrma：官方加载器已把轨道按 VRM 骨骼名整理成 Map，直接采样后与 Mixamo 共用回放管线。
// 与官方 createVRMAnimationHumanoidTracks 保持一致：VRM 0.x 归一化 T-pose 与 1.0 存在朝向差异，
// 需对四元数扁平数组的偶数位（x/z 分量）取反，等价于绕 Y 轴旋转 180°。
function createVrmaSamples(parts, vrma) {
  const isVrm0 = parts?.__vrm?.meta?.metaVersion === "0";
  const samples = [];
  vrma.humanoidTracks?.rotation?.forEach((track, boneName) => {
    const bone = getActionBone(parts, boneName);
    if (!bone) return;
    const values = isVrm0
      ? track.values.map((value, index) => (index % 2 === 0 ? -value : value))
      : track.values;
    samples.push({ bone, times: track.times, values });
  });
  return samples;
}

function restoreAvatarActionPose(action = activeAvatarAction) {
  if (!action) return;
  action.restBones.forEach((rest, bone) => bone.quaternion.copy(rest.quaternion));
  if (action.parts?.group) action.parts.group.rotation.y = action.groupRotationY;
}

// 动作结束后不要瞬间回正，用 260ms 插值回 rest pose，避免“啪”一下的跳变。
function beginActionSettle(action) {
  if (!action) return;
  const items = [];
  action.restBones.forEach((rest, bone) => {
    items.push({
      bone,
      from: bone.quaternion.clone(),
      to: rest.quaternion.clone(),
    });
  });
  settleState = items.length
    ? { items, startedAt: performance.now(), durationMs: 260 }
    : null;
}

function updateActionSettle(nowMs) {
  if (!settleState) return false;
  const progress = THREE.MathUtils.clamp(
    (nowMs - settleState.startedAt) / settleState.durationMs,
    0,
    1,
  );
  const eased = 1 - Math.pow(1 - progress, 3);
  settleState.items.forEach(({ bone, from, to }) => {
    bone.quaternion.slerpQuaternions(from, to, eased);
  });
  if (progress >= 1) settleState = null;
  return true;
}

function stopAvatarAction(reason = "completed") {
  const action = activeAvatarAction;
  if (!action) return;
  const blendBack = reason === "completed" || reason === "interrupted" || reason === "state-changed";
  if (blendBack) {
    beginActionSettle(action);
    if (action.parts?.group) action.parts.group.rotation.y = action.groupRotationY;
  } else {
    restoreAvatarActionPose(action);
  }
  activeAvatarAction = null;
  activeActionName.value = "";
  naturalMotionResumeTime = performance.now() + 350;
  emit("action-end", { action: action.definition.name, reason, requestId: action.requestId });
  // 高优先级动作可能覆盖了状态动作；自然结束后按最新状态重新评估一次。
  if (reason === "completed") scheduleStateAvatarAction();
}

function clearPendingAvatarAction() {
  avatarActionRequestToken += 1;
  if (pendingAvatarActionTimer !== null) {
    window.clearTimeout(pendingAvatarActionTimer);
    pendingAvatarActionTimer = null;
  }
  pendingAvatarAction = null;
}

function finishActionSettle() {
  settleState?.items.forEach(({ bone, to }) => bone.quaternion.copy(to));
  settleState = null;
}

function cancelAvatarActions({ clearQueue = true } = {}) {
  clearPendingAvatarAction();
  finishActionSettle();
  stopAvatarAction("cancelled");
  if (clearQueue) queuedExplicitAction = "";
}

function startAvatarAction({ definition, stateKey, requestId }, clip) {
  const parts = avatarParts;
  if (parts?.__avatarKind !== "vrm" || !parts.__vrm?.humanoid) return false;

  let samples = [];
  const actionBones = new Set();
  if (definition.kind === "mixamo" || definition.kind === "vrma") {
    samples = definition.kind === "vrma"
      ? createVrmaSamples(parts, clip)
      : createMixamoSamples(parts, clip);
    samples.forEach((sample) => actionBones.add(sample.bone));
    if (!samples.length) throw new Error(`动作没有匹配当前 VRM 的骨骼：${definition.file}`);
  } else {
    definition.keyframes.forEach((frame) => {
      Object.keys(frame).forEach((key) => {
        const boneName = ACTION_BONE_MAP[key];
        if (!boneName || boneName === "__group_y") return;
        const bone = getActionBone(parts, boneName);
        if (bone) actionBones.add(bone);
      });
    });
  }

  if (activeAvatarAction) stopAvatarAction("interrupted");
  // 抢占时先恢复旧动作的骨骼，避免把过渡中的姿势保存为新动作的起始姿势。
  finishActionSettle();
  const restBones = new Map();
  actionBones.forEach((bone) => {
    restBones.set(bone, {
      quaternion: bone.quaternion.clone(),
      euler: bone.rotation.clone(),
    });
  });

  const clipDurationMs = clip ? clip.duration * 1000 : definition.durationMs;
  const requestedDurationMs = definition.durationMs || clipDurationMs;
  const durationMs = definition.maxDurationMs
    ? Math.min(requestedDurationMs, definition.maxDurationMs)
    : requestedDurationMs;
  activeAvatarAction = {
    definition,
    parts,
    samples,
    restBones,
    groupRotationY: parts.group.rotation.y,
    startedAt: performance.now(),
    durationMs: Math.max(durationMs, 500),
    clipDurationSeconds: clip?.duration || 0,
    stateKey,
    requestId,
  };
  activeActionName.value = definition.name;
  avatarActionCooldowns.set(definition.name, performance.now());
  emit("action-start", { action: definition.name, label: definition.label, requestId });
  return true;
}

function getAvatarActionBlend(action, elapsedMs) {
  const remainingMs = action.durationMs - elapsedMs;
  const blendIn = action.definition.blendInMs || 200;
  const blendOut = action.definition.blendOutMs || 300;
  const inWeight = smoothstep(0, blendIn, elapsedMs);
  const outWeight = smoothstep(0, blendOut, remainingMs);
  return Math.min(inWeight, outWeight);
}

function applyKeyframeAvatarAction(action, elapsedMs, blend) {
  const progress = THREE.MathUtils.clamp(elapsedMs / action.durationMs, 0, 1);
  const values = interpolateActionKeys(action.definition.keyframes, progress, action.definition.clampOvershoot);
  const rotations = new Map();

  Object.entries(values).forEach(([key, value]) => {
    const boneName = ACTION_BONE_MAP[key];
    if (!boneName) return;
    if (boneName === "__group_y") {
      action.parts.group.rotation.y = THREE.MathUtils.lerp(action.groupRotationY, value, blend);
      return;
    }
    const axis = key.split("_")[1];
    const bone = getActionBone(action.parts, boneName);
    const rest = action.restBones.get(bone);
    if (!bone || !rest || !axis) return;
    if (!rotations.has(bone)) rotations.set(bone, rest.euler.clone());
    rotations.get(bone)[axis] = value;
  });

  const targetQuaternion = new THREE.Quaternion();
  rotations.forEach((targetEuler, bone) => {
    const rest = action.restBones.get(bone);
    targetQuaternion.setFromEuler(targetEuler);
    bone.quaternion.slerpQuaternions(rest.quaternion, targetQuaternion, blend);
  });
}

function findTrackFrame(times, timeSeconds) {
  let low = 0;
  let high = times.length - 1;
  while (low < high) {
    const middle = (low + high + 1) >>> 1;
    if (times[middle] <= timeSeconds) low = middle;
    else high = middle - 1;
  }
  return low;
}

function applyMixamoAvatarAction(action, elapsedMs, blend) {
  // 将源动画完整重映射到配置时长：短动作可放慢，过长动作可压缩但不会被截断。
  const timeSeconds = THREE.MathUtils.clamp(
    (elapsedMs / action.durationMs) * action.clipDurationSeconds,
    0,
    action.clipDurationSeconds,
  );
  const fromQuaternion = new THREE.Quaternion();
  const toQuaternion = new THREE.Quaternion();
  const targetQuaternion = new THREE.Quaternion();

  action.samples.forEach((sample) => {
    const frame = findTrackFrame(sample.times, timeSeconds);
    const nextFrame = Math.min(frame + 1, sample.times.length - 1);
    fromQuaternion.fromArray(sample.values, frame * 4).normalize();
    toQuaternion.fromArray(sample.values, nextFrame * 4).normalize();
    const segmentDuration = sample.times[nextFrame] - sample.times[frame];
    const local = frame === nextFrame
      ? 0
      : THREE.MathUtils.clamp((timeSeconds - sample.times[frame]) / (segmentDuration || 1), 0, 1);
    targetQuaternion.slerpQuaternions(fromQuaternion, toQuaternion, local);
    sample.bone.quaternion.slerpQuaternions(
      action.restBones.get(sample.bone).quaternion,
      targetQuaternion,
      blend,
    );
  });
}

function updateActiveAvatarAction(nowMs) {
  const action = activeAvatarAction;
  if (!action) return false;
  if (action.parts !== avatarParts) {
    stopAvatarAction("avatar-changed");
    return false;
  }

  const elapsedMs = nowMs - action.startedAt;
  if (elapsedMs >= action.durationMs) {
    stopAvatarAction("completed");
    return false;
  }

  const blend = getAvatarActionBlend(action, elapsedMs);
  if (action.definition.kind === "mixamo" || action.definition.kind === "vrma") {
    // .vrma 与 Mixamo 采样结构完全一致（bone/times/values），共用同一条回放管线。
    applyMixamoAvatarAction(action, elapsedMs, blend);
  } else {
    applyKeyframeAvatarAction(action, elapsedMs, blend);
  }
  return true;
}

async function executeAvatarActionRequest(request) {
  if (request.token !== avatarActionRequestToken) return;
  pendingAvatarActionTimer = null;
  if (request.expectedState && resolveMotionState() !== request.expectedState) {
    pendingAvatarAction = null;
    return;
  }
  if (avatarParts?.__avatarKind !== "vrm") {
    if (request.explicit) queuedExplicitAction = request;
    pendingAvatarAction = null;
    return;
  }

  const lastStartedAt = avatarActionCooldowns.get(request.definition.name);
  if (lastStartedAt !== undefined && performance.now() - lastStartedAt < request.definition.cooldownMs) {
    pendingAvatarAction = null;
    return;
  }
  if (activeAvatarAction && request.definition.priority <= activeAvatarAction.definition.priority) {
    pendingAvatarAction = null;
    return;
  }

  try {
    const clip = request.definition.kind === "mixamo" || request.definition.kind === "vrma"
      ? await loadAvatarActionClip(request.definition)
      : null;
    if (request.token !== avatarActionRequestToken) return;
    if (request.expectedState && resolveMotionState() !== request.expectedState) return;
    if (activeAvatarAction && request.definition.priority <= activeAvatarAction.definition.priority) return;
    const started = startAvatarAction(request, clip);
    if (started && request.stateKey) {
      lastStateAvatarActions.set(request.stateKey, request.definition.name);
    }
  } catch (actionError) {
    if (request.token !== avatarActionRequestToken) return;
    console.warn(`[avatar-action] ${request.definition.name} 加载或播放失败`, actionError);
    emit("action-error", { action: request.definition.name, error: actionError, requestId: request.requestId });
  } finally {
    if (pendingAvatarAction?.token === request.token) pendingAvatarAction = null;
  }
}

const PRESET_APPLAUD_ACTIONS = {
  hanfu: "applaud_hanfu",
  modern: "applaud_modern",
  monk: "applaud_monk",
};

function resolveAvatarActionName(name) {
  if (name === "applaud") {
    return PRESET_APPLAUD_ACTIONS[props.preset] || PRESET_APPLAUD_ACTIONS.hanfu;
  }
  if (props.preset === "hanfu" && name === "open_thinking") return "think";
  if (props.preset === "hanfu" && name === "open_lookaround") return "look_around";
  return name;
}

function requestAvatarAction(name, options = {}) {
  const resolvedName = resolveAvatarActionName(name);
  const definition = getAvatarAction(resolvedName) || getAvatarAction(name);
  if (!definition) {
    console.warn(`[avatar-action] 未注册的动作：${resolvedName}`);
    return false;
  }

  const explicit = Boolean(options.explicit);
  if (!explicit && pendingAvatarAction?.explicit) return false;
  if (activeAvatarAction && definition.priority <= activeAvatarAction.definition.priority) return false;
  clearPendingAvatarAction();
  const request = {
    definition,
    explicit,
    requestId: options.requestId,
    expectedState: options.expectedState || "",
    stateKey: options.stateKey || "",
    token: avatarActionRequestToken,
  };
  pendingAvatarAction = request;
  const delayMs = Math.max(options.delayMs || 0, 0);
  if (delayMs > 0) {
    pendingAvatarActionTimer = window.setTimeout(() => {
      void executeAvatarActionRequest(request);
    }, delayMs);
  } else {
    void executeAvatarActionRequest(request);
  }
  return true;
}

function scheduleStateAvatarAction(state = resolveMotionState()) {
  if (activeAvatarAction?.stateKey && activeAvatarAction.stateKey !== state) {
    stopAvatarAction("state-changed");
  }
  if (pendingAvatarAction?.explicit) return;
  const trigger = getStateAction(state);
  if (!trigger) {
    if (pendingAvatarAction && !pendingAvatarAction.explicit) clearPendingAvatarAction();
    return;
  }
  const action = selectStateAvatarAction(state, trigger);
  if (!action) return;
  requestAvatarAction(action, {
    delayMs: trigger.delayMs,
    expectedState: state,
    stateKey: state,
  });
}

function selectStateAvatarAction(state, trigger) {
  if (trigger.action) return trigger.action;
  if (!Array.isArray(trigger.actions) || !trigger.actions.length) return "";

  const now = performance.now();
  const lastAction = lastStateAvatarActions.get(state);
  let candidates = trigger.actions.filter((candidate) => {
    const definition = getAvatarAction(candidate.action);
    if (!definition) return false;
    const lastStartedAt = avatarActionCooldowns.get(definition.name);
    return lastStartedAt === undefined || now - lastStartedAt >= definition.cooldownMs;
  });
  if (!candidates.length) return "";
  if (props.deterministic || candidates.length === 1) return candidates[0].action;

  // 观察动作表现较强，不允许连续两次出现；普通思考动作可以连续，才能维持 70/30 权重。
  if (lastAction === "think_observe") {
    const alternatives = candidates.filter((candidate) => candidate.action !== lastAction);
    if (alternatives.length) candidates = alternatives;
  }

  const totalWeight = candidates.reduce((total, candidate) => total + Math.max(candidate.weight || 0, 0), 0);
  if (totalWeight <= 0) return candidates[0].action;
  let cursor = Math.random() * totalWeight;
  for (const candidate of candidates) {
    cursor -= Math.max(candidate.weight || 0, 0);
    if (cursor <= 0) return candidate.action;
  }
  return candidates[candidates.length - 1].action;
}

function buildScene() {
  scene = new THREE.Scene();
  scene.background = null;
  originalSceneFog = new THREE.FogExp2(0x0f172a, 0.00015);
  scene.fog = originalSceneFog;

  originalStageGroup = new THREE.Group();
  originalStageGroup.name = "original-stage";
  scene.add(originalStageGroup);
  // Keep the original stage effects isolated so switching stages does not
  // remount the avatar or interrupt its animation state.
  originalStageGroup.add(new THREE.AmbientLight(0x404060, 0.6));
  const key = new THREE.DirectionalLight(0xffeedd, 2.0);
  key.position.set(3, 2, 5);
  originalStageGroup.add(key);
  const fill = new THREE.DirectionalLight(0x8899cc, 0.7);
  fill.position.set(-2, 0.5, 2);
  originalStageGroup.add(fill);
  const rim = new THREE.PointLight(0xff9966, 1.5, 8);
  rim.position.set(0, 2.5, -2);
  originalStageGroup.add(rim);

  lookAtTarget = new THREE.Object3D();
  lookAtTarget.position.set(0, 0.9, 5.5);
  scene.add(lookAtTarget);

  // Build avatar by preset
  avatarParts = buildFallbackAvatar(props.preset);
  cacheAvatarDefaults(avatarParts);
  resetNaturalMotion();
  scene.add(avatarParts.group);
  scheduleVrmUpgrade(props.preset);

  // Particles
  const particleCount = 100;
  const particleGeo = new THREE.BufferGeometry();
  const positions = new Float32Array(particleCount * 3);
  const colors = new Float32Array(particleCount * 3);
  for (let i = 0; i < particleCount; i++) {
    positions[i * 3] = (Math.random() - 0.5) * 5;
    positions[i * 3 + 1] = Math.random() * 4 - 0.5;
    positions[i * 3 + 2] = (Math.random() - 0.5) * 4;
    colors[i * 3] = 0.2 + Math.random() * 0.3;
    colors[i * 3 + 1] = 0.4 + Math.random() * 0.4;
    colors[i * 3 + 2] = 0.5 + Math.random() * 0.5;
  }
  particleGeo.setAttribute("position", new THREE.BufferAttribute(positions, 3));
  particleGeo.setAttribute("color", new THREE.BufferAttribute(colors, 3));
  const particleMat = new THREE.PointsMaterial({
    size: 0.025,
    vertexColors: true,
    transparent: true,
    opacity: 0.6,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
  });
  particles = new THREE.Points(particleGeo, particleMat);
  originalStageGroup.add(particles);
}

function ensureCourtyardStage() {
  if (courtyardStageGroup) return true;
  if (!scene || courtyardStageFailed) return false;
  let group;
  try {
    group = new THREE.Group();
    group.name = "courtyard-stage";
    const courtyard = createCourtyard(group);
    const disposeLights = addCourtyardLights(group);
    scene.add(group);
    courtyardStageGroup = group;
    disposeCourtyardScene = () => {
      disposeLights();
      courtyard.dispose();
      group.removeFromParent();
      group.clear();
    };
    return true;
  } catch (courtyardError) {
    courtyardStageFailed = true;
    try {
      if (group) VRMUtils.deepDispose(group);
    } catch {}
    emit("courtyard-error", courtyardError);
    return false;
  }
}

function blendTimelineWithAudio(timelineOpen, form, audioEnergy, analysisActive) {
  if (!analysisActive) return { open: timelineOpen, form };
  if (audioEnergy <= 0.012) return { open: 0, form };

  return {
    open: THREE.MathUtils.clamp(audioEnergy * 0.72 + timelineOpen * 0.28, 0, 1),
    form,
  };
}

function getMouthState() {
  const audioEnergy = THREE.MathUtils.clamp(audioPlayer.mouthEnergy?.value || 0, 0, 1);
  const analysisActive = Boolean(audioPlayer.mouthAnalysisActive?.value);

  if (!props.isSpeaking || !props.speechSyncActive || !props.visemeTimeline?.length) {
    if (!props.isSpeaking) return { open: 0, form: 0 };
    if (analysisActive) {
      return {
        open: audioEnergy,
        form: 0.12 + (Math.sin(performance.now() * 0.007) + 1) * 0.18,
      };
    }

    const previewPulse = props.isSpeaking
      ? 0.18 + (Math.sin(performance.now() * 0.013) + 1) * 0.16
      : 0;
    return {
      open: previewPulse,
      form: props.isSpeaking ? (Math.sin(performance.now() * 0.007) + 1) * 0.25 : 0,
    };
  }

  const timeline = props.visemeTimeline;
  const totalDuration = timeline[timeline.length - 1].end;
  const playbackDuration = props.speechDurationMs > 0
    ? props.speechDurationMs
    : totalDuration;
  const playbackElapsed = props.speechElapsedMs > 0
    ? props.speechElapsedMs
    : props.speechProgress * playbackDuration;
  const elapsedMs = THREE.MathUtils.clamp(
    (playbackElapsed / playbackDuration) * totalDuration,
    0,
    totalDuration,
  );

  let lo = 0;
  let hi = timeline.length - 1;
  while (lo < hi) {
    const mid = (lo + hi + 1) >>> 1;
    if (timeline[mid].start <= elapsedMs) lo = mid;
    else hi = mid - 1;
  }

  const frame = timeline[lo];
  const next = timeline[lo + 1];
  if (elapsedMs >= frame.start && elapsedMs <= frame.end) {
    const t = (elapsedMs - frame.start) / (frame.end - frame.start || 1);
    const eased = t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
    const open = (frame.value || 0) + ((next?.value || frame.value || 0) - (frame.value || 0)) * eased;
    const form = (frame.form || 0) + ((next?.form || frame.form || 0) - (frame.form || 0)) * eased;
    return blendTimelineWithAudio(open, form, audioEnergy, analysisActive);
  }

  return blendTimelineWithAudio(
    frame.value || 0,
    frame.form || 0,
    audioEnergy,
    analysisActive,
  );
}

function resolveExpressionState() {
  const explicitEmotions = ["happy", "apology", "angry", "sad", "relaxed", "surprised"];
  if (explicitEmotions.includes(props.emotion)) return props.emotion;
  return resolveMotionState();
}

function getCompatibleVrmExpressionWeight(parts, name, value) {
  const expression = parts.__vrm?.expressionManager?.getExpression?.(name);
  if (!expression || value <= 0) return value;

  // A body gesture must not freeze natural blinking or block live lip-sync.
  if (expression.overrideBlink === "block") return 0;
  let safeValue = expression.overrideBlink === "blend" ? Math.min(value, 0.55) : value;
  if (props.isSpeaking && expression.overrideMouth === "block") return 0;
  if (props.isSpeaking && expression.overrideMouth === "blend") {
    safeValue = Math.min(safeValue, 0.32);
  }
  return safeValue;
}

function updateEmotionExpressions(parts, deltaSeconds) {
  if (!parts) return;
  cacheAvatarDefaults(parts);

  const expressionState = resolveExpressionState();
  const targets = getAvatarExpressionTargets(expressionState);
  const profile = getAvatarExpressionProfile(props.preset);
  const speakingScale = props.isSpeaking ? profile.speakingScale : 1;
  const actionElapsedMs = activeAvatarAction
    ? performance.now() - activeAvatarAction.startedAt
    : 0;
  const actionProgress = activeAvatarAction
    ? THREE.MathUtils.clamp(actionElapsedMs / activeAvatarAction.durationMs, 0, 1)
    : 0;
  const actionTargets = activeAvatarAction
    ? getAvatarActionExpressionTargets(activeAvatarAction.definition.name, actionProgress)
    : null;
  const actionInfluence = actionTargets?.influence || 0;
  const response = actionTargets ? profile.actionResponse : profile.transitionSpeed;
  const state = parts.__expressionState || Object.fromEntries(
    VRM_EMOTION_EXPRESSIONS.map((name) => [name, 0]),
  );

  VRM_EMOTION_EXPRESSIONS.forEach((name) => {
    const stateTarget = (targets[name] || 0) * profile.expressionScale * speakingScale;
    const actionTarget = (actionTargets?.[name] || 0) * profile.actionScale;
    const target = THREE.MathUtils.lerp(stateTarget, actionTarget, actionInfluence);
    state[name] = dampValue(state[name] || 0, target, response, deltaSeconds);
    if (parts.__avatarKind === "vrm") {
      setVrmExpression(parts, name, getCompatibleVrmExpressionWeight(parts, name, state[name]));
    }
  });
  parts.__expressionState = state;

  const head = parts.head;
  const headBase = head?.userData.baseRotation;
  if (head && headBase && !activeAvatarAction?.restBones?.has(head) && !settleState && !manualPose) {
    // Facial selections must not move the skeleton or excite spring bones.
    // Head posture belongs to the explicit body state, not props.emotion.
    const bodyTargets = getAvatarExpressionTargets(resolveMotionState());
    const targetPitch = headBase.x + (bodyTargets.headPitch || 0) * profile.expressionScale;
    head.rotation.x = dampValue(head.rotation.x, targetPitch, profile.headResponse, deltaSeconds);
  }

  if (parts.__avatarKind === "vrm") return;

  const happy = THREE.MathUtils.clamp(state.happy / 0.52, 0, 1);
  const sad = THREE.MathUtils.clamp((state.sad + state.angry * 0.35) / 0.42, 0, 1);
  const surprised = THREE.MathUtils.clamp(state.surprised / 0.48, 0, 1);
  const { mouth, leftPupil, rightPupil, leftBrow, rightBrow } = parts;
  const mouthBase = mouth?.userData.basePosition;
  const leftPupilBase = leftPupil?.userData.baseScale;
  const rightPupilBase = rightPupil?.userData.baseScale;
  const leftBrowBase = leftBrow?.userData.basePosition;
  const rightBrowBase = rightBrow?.userData.basePosition;
  const leftBrowRotation = leftBrow?.userData.baseRotation;
  const rightBrowRotation = rightBrow?.userData.baseRotation;

  if (mouth && mouthBase) mouth.position.y = mouthBase.y + happy * 0.025 - sad * 0.018;
  if (leftPupil && leftPupilBase) {
    leftPupil.scale.y = leftPupilBase.y * (1 - happy * 0.08 + surprised * 0.08);
  }
  if (rightPupil && rightPupilBase) {
    rightPupil.scale.y = rightPupilBase.y * (1 - happy * 0.08 + surprised * 0.08);
  }

  const browLift = happy * 0.018 - sad * 0.02 + surprised * 0.026;
  if (leftBrow && leftBrowBase && leftBrowRotation) {
    leftBrow.position.y = leftBrowBase.y + browLift;
    leftBrow.rotation.z = leftBrowRotation.z - happy * 0.12 + sad * 0.12;
  }
  if (rightBrow && rightBrowBase && rightBrowRotation) {
    rightBrow.position.y = rightBrowBase.y + browLift;
    rightBrow.rotation.z = rightBrowRotation.z + happy * 0.12 - sad * 0.12;
  }
}

function dampValue(current, target, response, deltaSeconds) {
  const amount = 1 - Math.exp(-response * Math.min(deltaSeconds, 0.1));
  return THREE.MathUtils.lerp(current, target, amount);
}

function resolveMotionState() {
  const supportedStates = ["idle", "listening", "thinking", "speaking", "happy", "apology", "guide"];
  if (props.isSpeaking) {
    if (["happy", "apology", "guide"].includes(props.avatarState)) return props.avatarState;
    return "speaking";
  }
  if (props.avatarState !== "idle" && supportedStates.includes(props.avatarState)) return props.avatarState;
  // Body reactions are selected through avatarState; emotion is face-only.
  return "idle";
}

function resetNaturalMotion() {
  blinkTimer = 0;
  nextBlink = 2 + Math.random() * 2;
  blinkPhase = -1;
}

function updateNaturalBodyMotion(parts, time, deltaSeconds, mouthOpen) {
  const state = resolveMotionState();
  const target = getAvatarStateMotion(state);
  const profile = getAvatarMotionProfile(props.preset);
  const blend = parts.__motionBlend || { ...target };

  Object.entries(target).forEach(([key, value]) => {
    blend[key] = dampValue(blend[key] ?? value, value, profile.transitionSpeed, deltaSeconds);
  });
  parts.__motionBlend = blend;

  const scale = profile.motionScale;
  const speakingNod = (state === "speaking" || state === "happy")
    ? Math.sin(time * 2.15) * blend.nod * (0.35 + mouthOpen * 0.65)
    : Math.sin(time * 0.82) * blend.nod;
  const postureRoll = state === "thinking" ? 0.032 : state === "apology" ? -0.012 : 0;

  parts.group.rotation.x = (
    Math.sin(time * blend.bodySpeed * 1.07) * blend.pitch + speakingNod
  ) * scale;
  const drift =
    Math.sin(time * 0.23 + 1.7) * 0.35 +
    Math.sin(time * 0.11 + 0.4) * 0.2;
  parts.group.rotation.y = (
    Math.sin(time * blend.bodySpeed * 0.83) * blend.yaw + drift * blend.yaw * 0.45
  ) * scale;
  parts.group.rotation.z = (
    postureRoll + Math.sin(time * blend.bodySpeed * 0.71) * blend.roll
  ) * scale;
  parts.group.position.y = Math.sin(time * blend.breathSpeed) * blend.breath * scale;

  if (lookAtTarget) {
    lookAtTarget.position.x = blend.gazeOffsetX
      + Math.sin(time * blend.gazeSpeed) * blend.gazeX * scale;
    lookAtTarget.position.y = 0.92 + blend.gazeOffsetY
      + Math.sin(time * blend.gazeSpeed * 0.73) * blend.gazeY * scale;
  }

  if (parts.__avatarKind !== "vrm") {
    const pupilOffset = Math.sin(time * blend.gazeSpeed) * 0.012 * scale;
    const leftBase = parts.leftPupil?.userData.basePosition;
    const rightBase = parts.rightPupil?.userData.basePosition;
    if (parts.leftPupil && leftBase) parts.leftPupil.position.z = leftBase.z + pupilOffset;
    if (parts.rightPupil && rightBase) parts.rightPupil.position.z = rightBase.z + pupilOffset;
  }
}

// 动作播放期间保留轻微呼吸，避免整个人像“冻住”一样僵硬。
function updateActionBreathing(parts, time) {
  const profile = getAvatarMotionProfile(props.preset);
  parts.group.position.y = Math.sin(time * 1.08) * 0.0045 * profile.motionScale;
}

// DEV ONLY：把一组固定姿态直接套到骨骼上，用于动作设计和穿模检查。
function applyManualPose(pose) {
  const parts = avatarParts;
  const humanoid = parts?.__vrm?.humanoid;
  if (!humanoid || !parts.__restPose) return;
  Object.entries(parts.__restPose).forEach(([name, rotation]) => {
    const bone = humanoid.getNormalizedBoneNode(name);
    if (bone) bone.rotation.copy(rotation);
  });
  Object.entries(pose || {}).forEach(([name, rotation]) => {
    if (name.startsWith("__") || !Array.isArray(rotation)) return;
    const bone = humanoid.getNormalizedBoneNode(name);
    if (bone) bone.rotation.set(rotation[0] || 0, rotation[1] || 0, rotation[2] || 0);
  });
  if (parts.group && Number.isFinite(pose?.__groupY)) {
    parts.group.rotation.y = pose.__groupY;
  }
}

function dampBoneRotation(bone, target, response, deltaSeconds) {
  if (!bone || !target) return;
  bone.rotation.x = dampValue(bone.rotation.x, target.x, response, deltaSeconds);
  bone.rotation.y = dampValue(bone.rotation.y, target.y, response, deltaSeconds);
  bone.rotation.z = dampValue(bone.rotation.z, target.z, response, deltaSeconds);
}

function updateVrmArmMotion(parts, time, deltaSeconds) {
  if (parts.__avatarKind !== "vrm") return;
  const profile = getAvatarMotionProfile(props.preset);
  const bones = parts.motionBones || {};
  const upperBase = bones.rightUpperArm?.userData.baseRotation;
  const lowerBase = bones.rightLowerArm?.userData.baseRotation;
  const handBase = bones.rightHand?.userData.baseRotation;
  if (!upperBase || !lowerBase || !handBase) return;

  const waving = props.waving || (props.gesture === "wave" && time < gestureWaveUntil);
  const waveAngle = Math.sin(time * profile.waveSpeed) * 0.55 * profile.gestureScale;
  const upperTarget = waving
    ? { x: -1.55, y: 0, z: 0.08 }
    : upperBase;
  const lowerTarget = waving
    ? { x: 1.55, y: 0, z: waveAngle }
    : lowerBase;
  const handTarget = waving
    ? { x: handBase.x, y: 0, z: waveAngle * 0.7 }
    : handBase;

  dampBoneRotation(bones.rightUpperArm, upperTarget, profile.armResponse, deltaSeconds);
  dampBoneRotation(bones.rightLowerArm, lowerTarget, profile.armResponse, deltaSeconds);
  dampBoneRotation(bones.rightHand, handTarget, profile.armResponse, deltaSeconds);
}

function updateNaturalBlink(parts, deltaSeconds) {
  const motion = getAvatarStateMotion(resolveMotionState());
  blinkTimer += deltaSeconds;

  if (blinkPhase < 0 && blinkTimer >= nextBlink) blinkPhase = 0;

  let blinkValue = 0;
  if (blinkPhase >= 0) {
    blinkPhase += deltaSeconds / Math.max(motion.blinkDuration, 0.08);
    if (blinkPhase < 0.38) {
      blinkValue = smoothstep(0, 0.38, blinkPhase);
    } else if (blinkPhase < 1) {
      blinkValue = 1 - smoothstep(0.38, 1, blinkPhase);
    } else {
      blinkPhase = -1;
      blinkTimer = 0;
      nextBlink = motion.blinkMin + Math.random() * (motion.blinkMax - motion.blinkMin);
    }
  }

  if (parts.__avatarKind === "vrm") {
    setBlinkState(parts, blinkValue);
    return;
  }

  const eyeScale = Math.max(1 - blinkValue * 0.95, 0.05);
  const leftBase = parts.leftEye?.userData.baseScale;
  const rightBase = parts.rightEye?.userData.baseScale;
  if (parts.leftEye && leftBase) parts.leftEye.scale.y = leftBase.y * eyeScale;
  if (parts.rightEye && rightBase) parts.rightEye.scale.y = rightBase.y * eyeScale;
}

function shouldAnimate() {
  return pageVisible && avatarVisible && Boolean(renderer && scene && camera);
}

function stopAnimation() {
  if (animId) cancelAnimationFrame(animId);
  animId = undefined;
}

function startAnimation() {
  if (animId || !shouldAnimate()) return;
  timer = new THREE.Timer();
  animate();
}

function handleVisibilityChange() {
  pageVisible = !document.hidden;
  if (pageVisible) startAnimation();
  else stopAnimation();
}

function animate() {
  if (!shouldAnimate()) {
    animId = undefined;
    return;
  }
  animId = requestAnimationFrame(animate);

  timer.update();
  const dt = Math.min(timer.getDelta(), 0.1);
  const t = performance.now() * 0.001;

  if (!avatarParts) return;

  // Mouth animation
  const mouthState = getMouthState();
  const mouthOpen = THREE.MathUtils.clamp(mouthState.open || 0, 0, 1);
  const mouthForm = THREE.MathUtils.clamp(mouthState.form || 0, 0, 1);
  if (avatarParts.__avatarKind === "vrm") {
    applyVrmMouth(avatarParts, mouthOpen, mouthForm, dt);
  } else {
    avatarParts.mouth.scale.y = 1 + mouthOpen * 0.72;
    avatarParts.mouth.scale.x = 1 + mouthOpen * 0.1 + mouthForm * 0.16;
    avatarParts.mouth.scale.z = 1 + mouthForm * 0.05;
  }

  const nowMs = performance.now();
  const actionPlaying = updateActiveAvatarAction(nowMs);
  updateActionSettle(nowMs);
  if (manualPose) {
    applyManualPose(manualPose);
  } else if (!actionPlaying && nowMs >= naturalMotionResumeTime) {
    updateNaturalBodyMotion(avatarParts, t, dt, mouthOpen);
    updateVrmArmMotion(avatarParts, t, dt);
  } else if (actionPlaying) {
    updateActionBreathing(avatarParts, t);
  }
  updateNaturalBlink(avatarParts, dt);

  // Particles
  if (particles && originalStageGroup?.visible) {
    const pos = particles.geometry.attributes.position.array;
    for (let i = 0; i < pos.length / 3; i++) {
      pos[i * 3 + 1] += (Math.sin(t * 2 + i) * 0.002) * dt * 10;
      if (pos[i * 3 + 1] > 3) pos[i * 3 + 1] = -1;
    }
    particles.geometry.attributes.position.needsUpdate = true;
    particles.rotation.y += dt * 0.03;
  }

  updateEmotionExpressions(avatarParts, dt);
  // Spring bone 物理步长上限，防止低帧率时过冲抖动
  avatarParts.__vrm?.update(Math.min(dt, 0.033));
  renderer.render(scene, camera);
}

function resizeRenderer() {
  const wrapper = canvasRef.value?.parentElement;
  if (!renderer || !camera || !wrapper) return;
  const width = Math.max(wrapper.clientWidth, 1);
  const height = Math.max(wrapper.clientHeight, 1);
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, getMaxPixelRatio()));
  renderer.setSize(width, height, false);
  if (courtyardStageGroup?.visible) {
    // Keep an eye-level portrait perspective, with more room for hands on narrow screens.
    const distance = THREE.MathUtils.clamp(4.65 / (width / height), 5, 6.05);
    camera.position.set(0, 1.52 + props.cameraOffsetY, distance);
    camera.lookAt(0, 1.13 + props.cameraOffsetY, 0);
  }
  camera.aspect = width / height;
  camera.updateProjectionMatrix();
}

function getMaxPixelRatio() {
  return courtyardStageGroup?.visible && window.innerWidth <= 767 ? 1.25 : MAX_PIXEL_RATIO;
}

function applyStageMode() {
  if (!camera || !renderer) return;
  const courtyard = props.courtyard;
  if (courtyard && !ensureCourtyardStage()) return;
  if (avatarParts?.__vrm) tuneVrmForCourtyard(avatarParts.__vrm, courtyard);
  if (originalStageGroup) originalStageGroup.visible = !courtyard;
  if (courtyardStageGroup) courtyardStageGroup.visible = courtyard;
  if (scene) scene.fog = courtyard ? null : originalSceneFog;

  renderer.toneMapping = courtyard ? THREE.NeutralToneMapping : THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = courtyard ? 1 : 1.05;
  camera.fov = 28;
  if (courtyard) {
    camera.near = 0.1;
    camera.far = 80;
  } else {
    camera.near = 0.8;
    camera.far = 20;
    camera.position.set(0, 1.0 + props.cameraOffsetY, 4.8);
    camera.lookAt(0, 1.0 + props.cameraOffsetY, 0);
  }
  camera.updateProjectionMatrix();
  resizeRenderer();
}

onMounted(() => {
  try {
    const width = canvasRef.value?.parentElement?.clientWidth || 480;
    const height = canvasRef.value?.parentElement?.clientHeight || 720;

    renderer = new THREE.WebGLRenderer({
      canvas: canvasRef.value,
      alpha: true,
      antialias: true,
    });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, getMaxPixelRatio()));
    renderer.setSize(width, height, false);
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.shadowMap.enabled = true;

    camera = new THREE.PerspectiveCamera(28, width / height, 0.8, 20);
    camera.position.set(0, 1.0 + props.cameraOffsetY, 4.8);
    camera.lookAt(0, 1.0 + props.cameraOffsetY, 0);
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.05;

    buildScene();
    applyStageMode();
    pageVisible = !document.hidden;
    document.addEventListener("visibilitychange", handleVisibilityChange);
    if ("IntersectionObserver" in window) {
      intersectionObserver = new IntersectionObserver(([entry]) => {
        avatarVisible = entry.isIntersecting;
        if (avatarVisible) startAnimation();
        else stopAnimation();
      }, { threshold: 0.01 });
      intersectionObserver.observe(canvasRef.value.parentElement);
    }
    startAnimation();
    resizeObserver = new ResizeObserver(resizeRenderer);
    resizeObserver.observe(canvasRef.value.parentElement);
  } catch (err) {
    avatarStatus.value = "error";
    error.value = "无法初始化 3D 场景";
    loading.value = false;
    emit("error", err);
  }
});

onBeforeUnmount(() => {
  avatarLoadToken += 1;
  cancelAvatarActions();
  cancelScheduledVrmUpgrade();
  stopAnimation();
  document.removeEventListener("visibilitychange", handleVisibilityChange);
  resizeObserver?.disconnect();
  intersectionObserver?.disconnect();
  disposeAvatarParts(avatarParts);
  particles?.geometry?.dispose();
  particles?.material?.dispose();
  disposeCourtyardScene();
  courtyardStageGroup = undefined;
  clearOwnedAvatarDebug();
  renderer?.dispose();
});

watch(() => props.courtyard, applyStageMode);

watch(() => props.preset, () => {
  avatarLoadToken += 1;
  cancelAvatarActions();
  cancelScheduledVrmUpgrade();
  if (scene && avatarParts) {
    clearOwnedAvatarDebug(avatarParts.__vrm);
    scene.remove(avatarParts.group);
    disposeAvatarParts(avatarParts);
    avatarParts = buildFallbackAvatar(props.preset);
    cacheAvatarDefaults(avatarParts);
    resetNaturalMotion();
    scene.add(avatarParts.group);
    error.value = "";
    avatarStatus.value = "fallback";
    scheduleVrmUpgrade(props.preset);
  }
});

watch(() => props.gestureKey, () => {
  if (props.gesture === "wave") gestureWaveUntil = performance.now() * 0.001 + 2.2;
});

// 父组件可能在同一批更新中取消上一轮并请求下一轮的同名动作。
watch(
  [() => props.cancelKey, () => props.action, () => props.actionKey, () => props.avatarState, () => props.isSpeaking],
  ([cancelKey, action, key, state, speaking], [oldCancel, oldAction, oldKey, oldState, oldSpeaking]) => {
    if (cancelKey !== oldCancel) {
      cancelAvatarActions();
      avatarActionCooldowns.clear();
    }
    if (action && (action !== oldAction || key !== oldKey)) {
      requestAvatarAction(action, { explicit: true, requestId: key });
    }
    if (state !== oldState || speaking !== oldSpeaking) scheduleStateAvatarAction();
  },
);
</script>

<style>
.three-wrapper {
  position: relative;
  width: 100%;
  height: 100%;
  overflow: hidden;
  background: transparent;
}
.three-canvas {
  display: block;
  width: 100% !important;
  height: 100% !important;
}
.three-loading, .three-error {
  position: absolute;
  top: 50%;
  left: 50%;
  transform: translate(-50%, -50%);
  padding: 10px 18px;
  border-radius: 8px;
  background: rgba(15, 23, 42, 0.85);
  color: #94a3b8;
  font-size: 13px;
  z-index: 10;
}
.three-error { color: #fca5a5; }
</style>
